# -*- coding: utf-8 -*-
from __future__ import annotations

from ..texts import server_text
from . import winjob
import asyncio
from collections import Counter
import math
import os
import subprocess
import threading
import time
import weakref
from pathlib import Path
from typing import Any, Dict

import psutil

PIPE_CLOSE_WAIT_SECONDS = .2
READER_GRACE_SECONDS = 30
TAIL_BYTES = 65536
LISTED_PROCESSES = 5
OUTPUT_WAIT_SECONDS = .25
CLEANUP_POLL_SECONDS = .02
FALLBACK_POLL_SECONDS = .02
WAIT_COUNTS = Counter()
_exit_watches = weakref.WeakKeyDictionary()
_exit_watches_lock = threading.Lock()


def count_wait(cli, purpose):
    WAIT_COUNTS[(cli, purpose)] += 1


async def cleanup_pause(cli, seconds=CLEANUP_POLL_SECONDS):
    count_wait(cli, "cleanup")
    await asyncio.sleep(seconds)


async def wait_scope_reaped(job, cli, *, clock, error_key="cli_job_scope_unconfirmed", final_check=True):
    deadline = clock() + 5
    while final_check or clock() < deadline:
        scope = job.evidence()
        if scope["root_ended"] and scope["active_processes"] == 0:
            return scope
        if final_check and clock() >= deadline:
            break
        await cleanup_pause(cli)
    message = server_text(None, error_key)
    remaining = winjob.scope_processes(job)
    if remaining:
        message = server_text(None, "cli_scope_remaining", message=message, processes=format_processes(remaining))
    raise RuntimeError(message)


def format_processes(entries):
    text = ", ".join(f"{entry['name']}({entry['pid']})" for entry in entries[:LISTED_PROCESSES])
    if len(entries) > LISTED_PROCESSES:
        text = server_text(None, "cli_processes_more", processes=text, count=len(entries) - LISTED_PROCESSES)
    return text


def orphan_continued_warning(scope):
    denied = scope.get("denied_processes")
    if denied:
        return server_text(None, "cli_escape_denied_continued", processes=format_processes(denied))
    return server_text(None, "cli_orphan_reclaimed_continued")


def _resolve_exit(future):
    if not future.done():
        future.set_result(None)


class _ExitWatch:
    def __init__(self, popen):
        self.lock = threading.Lock()
        self.ended = False
        self.waiters = []
        threading.Thread(target=self._wait, args=(popen,), name="process-exit-wait", daemon=True).start()

    def _wait(self, popen):
        try:
            popen.wait()
        except Exception:
            while True:
                try:
                    if popen.poll() is not None:
                        break
                except Exception:
                    break
                time.sleep(OUTPUT_WAIT_SECONDS)
        with self.lock:
            self.ended = True
            waiters, self.waiters = self.waiters, []
        for loop, future in waiters:
            try:
                loop.call_soon_threadsafe(_resolve_exit, future)
            except RuntimeError:
                pass

    def future(self):
        loop = asyncio.get_running_loop()
        future = loop.create_future()
        with self.lock:
            if not self.ended:
                self.waiters = [item for item in self.waiters if not item[1].done()]
                self.waiters.append((loop, future))
                return future
        future.set_result(None)
        return future


def exit_future(popen):
    with _exit_watches_lock:
        watch = _exit_watches.get(popen)
        if watch is None:
            watch = _exit_watches[popen] = _ExitWatch(popen)
    return watch.future()


def _native(process):
    raw = getattr(process, "raw", process)
    return raw if isinstance(raw, subprocess.Popen) else None


async def wait_exit(process, cli):
    raw = _native(process)
    if raw is not None:
        while raw.poll() is None:
            count_wait(cli, "output")
            await exit_future(raw)
        return raw.returncode
    if isinstance(process, asyncio.subprocess.Process):
        return await process.wait()
    while getattr(process, "returncode", 0) is None:
        count_wait(cli, "output")
        await asyncio.sleep(FALLBACK_POLL_SECONDS)
    return getattr(process, "returncode", 0)


async def wait_change(cli, process, changed, timeout):
    count_wait(cli, "output")
    raw = _native(process)
    if raw is not None:
        waits = [exit_future(raw)]
    elif isinstance(process, asyncio.subprocess.Process):
        waits = [asyncio.ensure_future(process.wait())]
    else:
        await asyncio.sleep(min(max(0.0, timeout), FALLBACK_POLL_SECONDS))
        return
    if changed is not None:
        waits.append(asyncio.ensure_future(changed.wait()))
    try:
        await asyncio.wait(waits, timeout=max(0.0, timeout), return_when=asyncio.FIRST_COMPLETED)
    finally:
        for waiter in waits:
            if not waiter.done():
                waiter.cancel()
        await asyncio.gather(*waits, return_exceptions=True)
        if changed is not None:
            changed.clear()


def keep_tail(buffer, limit=TAIL_BYTES, *, final=False):
    if not final and len(buffer) <= 2 * limit:
        return
    start = len(buffer) - limit
    if start <= 0:
        return
    while start < len(buffer) and buffer[start] & 0xC0 == 0x80:
        start += 1
    del buffer[:start]


def start_pipe_reader(read, size, loop):
    queue: asyncio.Queue = asyncio.Queue()
    stop = threading.Event()

    def read_loop():
        while not stop.is_set():
            try:
                chunk = read(size)
            except BaseException as err:
                try:
                    loop.call_soon_threadsafe(queue.put_nowait, (None, err))
                except RuntimeError:
                    pass
                return
            try:
                loop.call_soon_threadsafe(queue.put_nowait, (chunk, None))
            except RuntimeError:
                return
            if not chunk:
                return

    threading.Thread(target=read_loop, name="task-output-reader", daemon=True).start()
    return queue, stop


def _close_pipe(pipe):
    try:
        pipe.close()
    except (OSError, ValueError):
        pass


def close_pipes(pipes):
    threads = [threading.Thread(target=_close_pipe, args=(pipe,), name="pipe-close", daemon=True)
               for pipe in pipes if pipe is not None]
    for thread in threads:
        thread.start()
    deadline = time.monotonic() + PIPE_CLOSE_WAIT_SECONDS
    for thread in threads:
        thread.join(max(0.0, deadline - time.monotonic()))


def same_process_start(actual, expected):
    return abs(actual - float(expected)) <= 0.2


def process_created_at(pid):
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return None
    try:
        return psutil.Process(pid).create_time()
    except (psutil.Error, OSError, ValueError):
        return None


def process_alive(pid, expected_created_at=None):
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return False
    actual = process_created_at(pid)
    if actual is None:
        return False
    return same_process_start(actual, expected_created_at) if expected_created_at is not None else True


def _owner_executable(proc, record):
    try:
        return proc.exe()
    except psutil.ZombieProcess:
        return record["job"].identity["executable"]


def populate_process_owner(pid, owner, record, on_error=None):
    try:
        proc = psutil.Process(pid)
        owner["created_at"] = record["created_at"] = proc.create_time()
        owner["executable"] = record["executable"] = _owner_executable(proc, record)
        if not owner["executable"]:
            raise RuntimeError(server_text(None, "cli_process_exe_empty", pid=pid))
    except Exception as err:
        owner["cleanup_status"] = "unresolved"
        owner["cleanup_error"] = str(err)
        if on_error is not None:
            on_error(owner)
        raise RuntimeError(server_text(None, "cli_process_owner_failed", pid=pid, detail=err)) from err
    owner["cleanup_status"] = "running"
    record["cleanup_pending"] = False


def scope_reaped(scope):
    return isinstance(scope, dict) and scope.get("root_ended") is True and scope.get("active_processes") == 0


def _kill_processes(targets):
    for proc in targets:
        try:
            proc.kill()
        except (psutil.Error, OSError):
            pass


def kill_verified_tree(pid, expected_created_at):
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return {"ok": False, "error": server_text(None, "cli_pid_invalid")}
    if isinstance(expected_created_at, bool) or not isinstance(expected_created_at, (int, float)):
        return {"ok": False, "error": server_text(None, "cli_created_at_missing")}
    try:
        parent = psutil.Process(pid)
        actual_created_at = parent.create_time()
    except (psutil.Error, OSError):
        return {"ok": False, "error": server_text(None, "cli_process_not_found", pid=pid)}
    if not same_process_start(actual_created_at, expected_created_at):
        return {"ok": False, "error": server_text(None, "cli_created_at_mismatch")}
    try:
        children = parent.children(recursive=True)
    except (psutil.Error, OSError):
        children = []
    current_created_at = process_created_at(pid)
    if current_created_at is None or not same_process_start(current_created_at, expected_created_at):
        return {"ok": False, "error": server_text(None, "cli_created_at_mismatch")}
    targets = [*children, parent]
    _kill_processes(targets)
    alive = targets
    try:
        _, alive = psutil.wait_procs(targets, timeout=5)
        _kill_processes(alive)
        if alive:
            _, alive = psutil.wait_procs(alive, timeout=2)
    except (psutil.Error, OSError):
        alive = [proc for proc in alive if _still_running(proc)]
    if alive:
        return {"ok": False, "error": server_text(None, "cli_kill_alive", pids=[proc.pid for proc in alive])}
    return {"ok": True}


def _still_running(proc):
    try:
        return proc.is_running()
    except (psutil.Error, OSError):
        return True


def process_exit_reason(owner):
    pid = owner.get("pid")
    if type(pid) is not int or pid <= 0:
        return None
    try:
        proc = psutil.Process(pid)
        actual = proc.create_time()
    except psutil.ZombieProcess:
        return None
    except psutil.NoSuchProcess:
        return server_text(None, "cli_recovery_pid_missing")
    except (psutil.Error, OSError):
        return None
    expected = owner.get("created_at")
    if not isinstance(expected, (int, float)) or isinstance(expected, bool):
        return None
    if not math.isfinite(actual) or not math.isfinite(expected):
        return None
    if not same_process_start(actual, expected):
        return server_text(None, "cli_recovery_start_mismatch")
    return None


def orphan_children(pid, created_at):
    found = []
    for child in sorted(child for child, parent in winjob.parent_pids().items() if parent == pid):
        try:
            started = psutil.Process(child).create_time()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        if started >= float(created_at) - 0.2:
            found.append(child)
    return found


def _verified_owner(pid, created_at, expected_exe):
    try:
        proc = psutil.Process(int(pid))
    except (psutil.AccessDenied, OSError) as err:
        raise RuntimeError(server_text(None, "cli_owner_psutil_failed", pid=pid, detail=err)) from err
    actual_created_at = _owner_detail(proc.create_time, "cli_created_at_check_failed", pid)
    if not same_process_start(actual_created_at, created_at):
        raise RuntimeError(
            server_text(None, "cli_created_at_differs", pid=pid, expected=created_at, actual=actual_created_at)
        )
    current_exe = _owner_detail(proc.exe, "cli_exe_check_failed", pid)
    if not current_exe:
        raise RuntimeError(server_text(None, "cli_exe_missing", pid=pid))
    if Path(current_exe).resolve() != Path(expected_exe).resolve():
        raise RuntimeError(server_text(None, "cli_exe_differs", pid=pid, expected=expected_exe, actual=current_exe))
    return proc, _owner_detail(lambda: proc.children(recursive=True), "cli_children_failed", pid)


def _owner_detail(read, error_key, pid):
    try:
        return read()
    except psutil.NoSuchProcess:
        raise
    except Exception as err:
        raise RuntimeError(server_text(None, error_key, pid=pid, detail=err)) from err


def validate_windows_command(command: list[str]) -> None:
    command_units = len(subprocess.list2cmdline(command).encode("utf-16-le")) // 2 + 1
    if command_units > 32767:
        raise ValueError(server_text(None, "cli_command_too_long", units=command_units))


def mark_cleanup_failed(owner, err):
    message = str(err)
    if owner.get("cleanup_error") not in (None, message) and "first_cleanup_error" not in owner:
        owner["first_cleanup_error"] = owner["cleanup_error"]
    owner.update(cleanup_status="unresolved", cleanup_error=message)


def clear_cleanup_error(owner):
    owner.pop("cleanup_error", None)
    owner.pop("first_cleanup_error", None)


def never_started(job):
    if job is None:
        return True
    return not job.assigned and (job.process is None or job.process.poll() is not None)


def mark_never_started(owner):
    owner.update(cleanup_status="reaped", cleanup_reason=server_text(None, "cli_never_started"),
                 scope_evidence=dict(active_processes=0, root_ended=True, assigned_before_resume=True))
    clear_cleanup_error(owner)


def _path_key(path):
    return os.path.normcase(str(Path(path).resolve())) if path else None


class ProcessMixin:
    def _assert_project_reclaimed(self, project_root):
        key = _path_key(project_root)
        for record in self._active_processes.values():
            if record.get("cleanup_pending") and _path_key(record.get("project_root")) in (None, key):
                raise RuntimeError(server_text(None, "cli_project_reclaim_pending"))

    async def cancel(self, request_id: str) -> None:
        record = self._active_processes.get(request_id)
        if not record:
            return

        if record.get("job"):
            async with record["cancel_lock"]:
                if self._active_processes.get(request_id) is not record or record["owner"].get("cleanup_status") == "reaped":
                    return
                job = record["job"]
                owner = record["owner"]
                record["cleanup_pending"] = True
                try:
                    if owner.get("scope_id") != job.scope_id:
                        raise RuntimeError(server_text(None, "cli_job_scope_mismatch"))
                    scope = job.final_evidence if job.closed else None
                    if not scope_reaped(scope):
                        job.terminate()
                        scope = await wait_scope_reaped(job, "runner", clock=time.monotonic, final_check=False)
                    owner.update(cleanup_status="reaped", scope_evidence=scope)
                    clear_cleanup_error(owner)
                    self._active_processes.pop(request_id, None)
                    job.close()
                    return
                except BaseException as err:
                    mark_cleanup_failed(owner, err)
                    raise

        record["cleanup_pending"] = True
        owner = record.get("owner", {})
        try:
            await self._cancel_verified(request_id, record)
        except BaseException as err:
            mark_cleanup_failed(owner, err)
            raise
        owner["cleanup_status"] = "reaped"
        clear_cleanup_error(owner)

    async def _cancel_verified(self, request_id: str, record: Dict[str, Any]) -> None:

        pid = record.get("pid")
        created_at = record.get("created_at")
        expected_exe = record.get("executable")
        process = record.get("process")

        if pid is None or created_at is None or expected_exe is None:
            raise RuntimeError(
                server_text(None, "cli_owner_fields_missing", pid=pid, created_at=created_at, executable=expected_exe,
                            request_id=request_id)
            )

        children = list(record.get("children", []))
        try:
            proc, discovered = _verified_owner(pid, created_at, expected_exe)
        except psutil.NoSuchProcess:
            if not record.get("children_verified"):
                try:
                    orphans = orphan_children(int(pid), created_at)
                except (psutil.Error, OSError) as err:
                    raise RuntimeError(server_text(None, "cli_orphan_check_failed", request_id=request_id, detail=err)) from err
                if orphans:
                    raise RuntimeError(
                        server_text(None, "cli_orphan_children", pids=orphans, request_id=request_id)
                    )
            proc = None
        else:
            children = list({(child.pid, child.create_time()): child for child in children + discovered}.values())

        child_owners = []
        previous_owners = {item["pid"]: item for item in record.get("owner", {}).get("children", [])}
        for child in children:
            try:
                if not child.is_running():
                    continue
                child_owner = {
                    "pid": child.pid, "created_at": child.create_time(), "executable": child.exe(),
                }
                if not child_owner["executable"]:
                    raise RuntimeError(server_text(None, "cli_child_exe_empty"))
                previous = previous_owners.get(child.pid)
                if previous and previous != child_owner:
                    raise RuntimeError(server_text(None, "cli_child_owner_mismatch"))
                child_owners.append(child_owner)
            except psutil.NoSuchProcess:
                continue
            except Exception as err:
                raise RuntimeError(server_text(None, "cli_child_owner_failed", pid=child.pid, detail=err)) from err
        record["children"] = children
        record["children_verified"] = True
        record.get("owner", {})["children"] = child_owners

        _kill_processes([*reversed(children), *([proc] if proc is not None else [])])

        if process and process.returncode is None:
            try:
                process.kill()
            except Exception:
                pass
            try:
                await asyncio.wait_for(process.wait(), timeout=5.0)
            except asyncio.TimeoutError as err:
                raise RuntimeError(server_text(None, "cli_reclaim_parent_timeout", request_id=request_id)) from err

        gone, alive = psutil.wait_procs(children + ([proc] if proc is not None else []), timeout=5.0)

        if alive:
            alive_pids = [p.pid for p in alive]
            raise RuntimeError(server_text(None, "cli_reclaim_alive", pids=alive_pids, request_id=request_id))

        self._active_processes.pop(request_id, None)
