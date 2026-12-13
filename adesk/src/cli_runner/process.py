# -*- coding: utf-8 -*-
from __future__ import annotations

from ..texts import server_text
import asyncio
import math
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Dict

import psutil

PIPE_CLOSE_WAIT_SECONDS = .2
READER_GRACE_SECONDS = 30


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


def populate_process_owner(pid, owner, record, on_error=None):
    try:
        proc = psutil.Process(pid)
        owner["created_at"] = record["created_at"] = proc.create_time()
        owner["executable"] = record["executable"] = proc.exe()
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
    for proc in targets:
        try:
            proc.kill()
        except (psutil.Error, OSError):
            pass
    alive = targets
    try:
        _, alive = psutil.wait_procs(targets, timeout=5)
        for proc in alive:
            try:
                proc.kill()
            except (psutil.Error, OSError):
                pass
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
    for proc in psutil.process_iter(["ppid", "create_time"]):
        started = proc.info.get("create_time")
        if proc.info.get("ppid") == pid and started is not None and started >= float(created_at) - 0.2:
            found.append(proc.pid)
    return found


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
                if record["owner"].get("cleanup_status") == "reaped":
                    return
                job = record["job"]
                owner = record["owner"]
                record["cleanup_pending"] = True
                try:
                    if owner.get("scope_id") != job.scope_id:
                        raise RuntimeError(server_text(None, "cli_job_scope_mismatch"))
                    job.terminate()
                    deadline = time.monotonic() + 5
                    while time.monotonic() < deadline:
                        scope = job.evidence()
                        if scope["root_ended"] and scope["active_processes"] == 0:
                            owner.update(cleanup_status="reaped", scope_evidence=scope)
                            clear_cleanup_error(owner)
                            self._active_processes.pop(request_id, None)
                            job.close()
                            return
                        await asyncio.sleep(.02)
                    raise RuntimeError(server_text(None, "cli_job_scope_unconfirmed"))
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

        try:
            proc = psutil.Process(int(pid))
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
        except (psutil.AccessDenied, OSError) as err:
            raise RuntimeError(server_text(None, "cli_owner_psutil_failed", pid=pid, detail=err)) from err

        children = list(record.get("children", []))
        if proc is not None:
            try:
                actual_created_at = proc.create_time()
            except Exception as err:
                raise RuntimeError(server_text(None, "cli_created_at_check_failed", pid=pid, detail=err)) from err
            if not same_process_start(actual_created_at, created_at):
                raise RuntimeError(
                    server_text(None, "cli_created_at_differs", pid=pid, expected=created_at, actual=actual_created_at)
                )
            try:
                current_exe = proc.exe()
            except Exception as err:
                raise RuntimeError(server_text(None, "cli_exe_check_failed", pid=pid, detail=err)) from err
            if not current_exe:
                raise RuntimeError(server_text(None, "cli_exe_missing", pid=pid))
            if Path(current_exe).resolve() != Path(expected_exe).resolve():
                raise RuntimeError(
                    server_text(None, "cli_exe_differs", pid=pid, expected=expected_exe, actual=current_exe)
                )
            try:
                discovered = proc.children(recursive=True)
            except Exception as err:
                raise RuntimeError(server_text(None, "cli_children_failed", pid=pid, detail=err)) from err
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

        for child in reversed(children):
            try:
                child.kill()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

        if proc is not None:
            try:
                proc.kill()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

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
