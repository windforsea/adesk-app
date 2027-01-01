# -*- coding: utf-8 -*-
from __future__ import annotations

from ..storage import ui_locale
from ..texts import server_text
import asyncio
from concurrent.futures import wait
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from typing import Any, Dict, List, Optional, Tuple

import psutil

from .common import to_iso_utc, utc_now
from .models import UsageWindow
from . import process_cleanup
from ..cli_runner import process_scope
from ..cli_runner.process import process_start_id, same_process_identity
from ..executor.model_availability import AvailabilityCache, parse_agy_models

MAX_LINGERING_PROCESSES = 5
READER_PREFIX = "adesk-usage-"
LEGACY_READER_AGE_SECONDS = 86400


def _reader_owner(name):
    owner, separator, _ = name[len(READER_PREFIX):].partition("-")
    return int(owner) if separator and owner.isdigit() else None


def _remove_stale_reader_workspaces(root):
    now = time.time()
    for folder in root.glob(READER_PREFIX + "*"):
        owner = _reader_owner(folder.name)
        try:
            if not folder.is_dir():
                continue
            if owner is None and now - folder.stat().st_mtime < LEGACY_READER_AGE_SECONDS:
                continue
            if owner is not None and psutil.pid_exists(owner):
                continue
        except OSError:
            continue
        shutil.rmtree(folder, ignore_errors=True)


def _probe_lingering_pid(pid, created_at, *, start_id=None, capture_start=False):
    if not isinstance(pid, int):
        return False, created_at, start_id
    try:
        if not psutil.pid_exists(pid):
            return False, created_at, start_id
        if start_id:
            actual_start_id = process_start_id(pid)
            return same_process_identity(None, created_at,
                                         actual_start_id=actual_start_id,
                                         expected_start_id=start_id), created_at, start_id
        if isinstance(created_at, (int, float)):
            return same_process_identity(psutil.Process(pid).create_time(), created_at), created_at, start_id
        if not capture_start:
            return True, created_at, start_id
        if created_at is None:
            return True, psutil.Process(pid).create_time(), process_start_id(pid)
    except Exception:
        pass
    return False, created_at, start_id


class UsageCore:

    def __init__(self, availability_path=None, *, on_slow_collection=None):
        self._on_slow_collection = on_slow_collection
        self.availability_cache = AvailabilityCache(availability_path) if availability_path is not None else None
        self.model_availability_check = True
        self._last_snapshot_at: Optional[datetime] = None
        self._last_successful: Dict[str, Tuple[List[UsageWindow], datetime, Optional[str]]] = {}
        self._last_collected_at: Dict[str, datetime] = {}
        self._disabled_claude_signatures: set[str] = set()
        self._lock = asyncio.Lock()
        self._active: Dict[str, Tuple[Any, Any, tuple]] = {}
        self._process_cleanups = {}
        self._lingering_processes: Dict[str, List[dict]] = {
            "ANTIGRAVITY": [],
            "CLAUDE": [],
            "CODEX": [],
        }
        self._in_flight_collect: Optional[asyncio.Future] = None
        self._reader_workspace = None
        self._reader_cleanup_safe = True

    def _provider_key(self, provider: str) -> str:
        return str(provider or "").upper()

    def _is_lingering_alive(self, entry: dict) -> bool:
        job = entry.get("job")
        if job is not None and hasattr(job, "evidence") and (not getattr(job, "closed", False) or not hasattr(job, "kernel")):
            try:
                ev = job.evidence()
                if isinstance(ev, dict):
                    return ev.get("root_ended") is not True
            except Exception:
                pass
        proc = entry.get("proc")
        if proc is not None and getattr(proc, "ended", False) is True:
            return False
        alive_fn = entry.get("is_alive")
        if callable(alive_fn):
            try:
                return bool(alive_fn())
            except Exception:
                return False
        if not entry.get("tracked_by_pid"):
            return False
        alive, _, _ = _probe_lingering_pid(entry.get("pid"), entry.get("created_at"), start_id=entry.get("start_id"))
        return alive

    def _prune_lingering_processes(self, provider: str) -> List[dict]:
        key = self._provider_key(provider)
        items = self._lingering_processes.get(key, [])
        alive = [entry for entry in items if self._is_lingering_alive(entry)]
        self._lingering_processes[key] = alive
        return alive

    def get_lingering_processes(self, provider: str) -> List[dict]:
        return [
            {"pid": entry.get("pid"), "created_at": entry.get("created_at")}
            for entry in self._prune_lingering_processes(provider)
        ]

    def _lingering_limit_exceeded(self, provider: str) -> bool:
        return len(self._prune_lingering_processes(provider)) >= MAX_LINGERING_PROCESSES

    def _record_lingering_process(self, provider: str, job: Any, proc: Any, evidence: Optional[dict] = None) -> dict:
        key = self._provider_key(provider)
        alive = self._prune_lingering_processes(key)
        ev = evidence if isinstance(evidence, dict) else {}
        pid = ev.get("root_pid") if "root_pid" in ev else ev.get("pid", getattr(proc, "pid", None))
        created_at = (
            ev.get("root_created_at")
            if "root_created_at" in ev
            else ev.get("created_at", ev.get("create_time", getattr(proc, "create_time", None)))
        )
        start_id = ev.get("root_start_id") if "root_start_id" in ev else ev.get("start_id")
        tracked_by_pid, created_at, start_id = _probe_lingering_pid(
            pid, created_at, start_id=start_id, capture_start=True)
        if pid is None:
            pid = id(proc if proc is not None else job)
        if created_at is None:
            created_at = to_iso_utc(utc_now())
        for existing in alive:
            if (job is not None and existing.get("job") is job) or (
                existing.get("pid") == pid and existing.get("created_at") == created_at
                and existing.get("start_id") == start_id
            ):
                return existing
        entry = {
            "pid": pid,
            "created_at": created_at,
            "tracked_by_pid": tracked_by_pid,
            "job": job,
            "proc": proc,
        }
        if start_id:
            entry["start_id"] = start_id
        alive.append(entry)
        self._lingering_processes[key] = alive
        return entry

    def _format_lingering_error(self, provider: str, base_error: Optional[str] = None) -> str:
        key = self._provider_key(provider)
        count = len(self._prune_lingering_processes(key))
        code = base_error or f"{key}_EXIT_INCOMPLETE"
        if count <= 0 or any(server_text({"ui_language": language}, "usage_lingering_recovery") in code
                              for language in ui_locale.UI_LANGUAGES):
            return code
        return server_text(None, "usage_lingering_error", code=code, count=count,
                           recovery=server_text(None, "usage_lingering_recovery"))

    def _is_zero_exit_requested(self, job: Any, proc: Any) -> bool:
        if job is None or not hasattr(job, "evidence"):
            return False
        try:
            ev = job.evidence()
        except Exception:
            return False
        if not isinstance(ev, dict) or ev.get("exit_requested") is not True:
            return False
        rc = None
        if proc is not None:
            try:
                rc = proc.poll() if hasattr(proc, "poll") else getattr(proc, "returncode", None)
            except Exception:
                rc = getattr(proc, "returncode", None)
            if rc is None:
                rc = getattr(proc, "returncode", None)
        if rc is None and "exit_code" in ev:
            rc = ev.get("exit_code")
        return rc in (0, None)

    def _recover_buffered_output(self, job: Any, proc: Any, reader: Any, *, models_only: bool = False) -> Optional[str]:
        buffer = getattr(reader, "buffer", None)
        if not buffer or len(buffer) > 1048576:
            return None
        if not self._is_zero_exit_requested(job, proc):
            return None
        raw = bytes(buffer)
        if len(raw) > 1048576:
            return None
        text = raw.decode("utf-8", errors="replace")
        if models_only:
            return text if parse_agy_models(text) else None
        try:
            parsed = json.loads(text)
        except Exception:
            return None
        return text if isinstance(parsed, dict) else None

    def _reader_cwd(self) -> str:
        if self._reader_workspace is None:
            _remove_stale_reader_workspaces(Path(tempfile.gettempdir()))
            self._reader_workspace = tempfile.TemporaryDirectory(
                prefix=f"{READER_PREFIX}{os.getpid()}-", ignore_cleanup_errors=True)
        return self._reader_workspace.name

    def _prepare_usage_collection(
        self,
        provider: str,
        executable: Optional[str],
        find_executable,
        *,
        check_executable=None,
    ):
        if self._cleanup_pending(provider):
            return None, ("error", [], f"{provider}_CLEANUP_TIMEOUT", None)
        if self._lingering_limit_exceeded(provider):
            return None, (
                "error",
                [],
                self._format_lingering_error(provider, f"{provider}_ZOMBIE_LIMIT_EXCEEDED"),
                None,
            )
        resolved = executable or find_executable()
        if not resolved or not os.path.isfile(resolved):
            return None, ("unavailable", [], f"{provider}_NOT_INSTALLED", None)
        if check_executable is not None:
            blocked = check_executable(resolved)
            if blocked is not None:
                return None, blocked
        return resolved, None

    async def _run_usage_command(
        self, provider, command, env, timeout, *, get_cwd, parse_output,
        models_only=False, stdin_data=None,
    ):
        job = None
        proc = None
        stdout_reader = None
        stderr_reader = None
        stderr_task = None
        stdout_task = None

        async def run() -> Tuple[str, List[UsageWindow], Optional[str], Optional[str]]:
            nonlocal job, proc, stdout_reader, stderr_reader, stderr_task, stdout_task
            try:
                job = process_scope.new_scope()
                proc = job.launch(
                    command,
                    cwd=get_cwd(),
                    env=env,
                    stdin=subprocess.DEVNULL if stdin_data is None else subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
            except Exception:
                return "error", [], f"{provider}_JOB_LAUNCH_FAILED", None

            self._set_active(provider, job, proc)

            stdout_reader = process_cleanup.PipeReader(proc.stdout)
            stderr_reader = process_cleanup.PipeReader(proc.stderr)
            stdout_reader.start()
            stderr_reader.start()

            stderr_task = asyncio.create_task(process_cleanup.drain_stderr(proc, stderr_reader))
            stdout_task = asyncio.create_task(process_cleanup.read_stdout(
                job, proc, stdout_reader, self._recover_buffered_output, models_only=models_only,
            ))
            self._set_active_reads(provider, job, (stdout_task, stderr_task, stdout_reader, stderr_reader))
            if stdin_data is not None:
                proc.stdin.write(stdin_data)
                proc.stdin.close()

            recovered_from_buffer = False
            try:
                out_str = await asyncio.wait_for(stdout_task, timeout=timeout)
            except (asyncio.TimeoutError, TimeoutError):
                out_str = self._recover_buffered_output(job, proc, stdout_reader, models_only=models_only)
                if out_str is None:
                    return "error", [], f"{provider}_TIMEOUT", None
                recovered_from_buffer = True
            except ValueError as ve:
                if str(ve) == "OUTPUT_LIMIT_EXCEEDED":
                    return "error", [], f"{provider}_OUTPUT_LIMIT_EXCEEDED", None
                return "error", [], f"{provider}_READ_FAILED", None

            if not recovered_from_buffer:
                try:
                    await asyncio.to_thread(proc.wait, timeout=1.0)
                except Exception:
                    pass

                if proc.returncode != 0 and not (proc.returncode is None and self._is_zero_exit_requested(job, proc)):
                    return "error", [], f"{provider}_EXIT_{proc.returncode}", None

            return parse_output(out_str)

        try:
            result = await run()
        except (asyncio.TimeoutError, TimeoutError):
            result = "error", [], f"{provider}_TIMEOUT", None
        except Exception:
            result = "error", [], f"{provider}_PROCESS_ERROR", None
        finally:
            cleanup_error = await self._cleanup_usage_process(
                provider, job, proc, (stdout_reader, stderr_reader, stdout_task, stderr_task))

        return process_cleanup.finalize_collection(
            provider, result, cleanup_error, self._format_lingering_error, self.get_lingering_processes,
        )

    def resume_after_shutdown(self):
        self._closed = False

    async def shutdown(self) -> None:
        self._closed = True
        collection = self._in_flight_collect
        if collection is not None and not collection.done():
            collection.cancel()
        self._in_flight_collect = None
        self._start_active_cleanup()
        pending = [asyncio.wrap_future(cleanup.future) for cleanup in self._process_cleanups.values()]
        if collection is not None:
            pending.append(collection)
        if pending:
            done, unfinished = await asyncio.wait(pending, timeout=process_cleanup.CLEANUP_TIMEOUT_SECONDS)
            if unfinished:
                self._reader_cleanup_safe = False
            for task in done:
                if not task.cancelled():
                    task.exception()
        self._finish_reader_cleanup()

    def close(self) -> None:
        self._closed = True
        if self._in_flight_collect and not self._in_flight_collect.done():
            loop = self._in_flight_collect.get_loop()
            if loop.is_running():
                loop.call_soon_threadsafe(self._in_flight_collect.cancel)
            else:
                self._in_flight_collect.cancel()
            self._reader_cleanup_safe = False
            self._in_flight_collect = None
        self._start_active_cleanup()
        pending = [cleanup.future for cleanup in self._process_cleanups.values() if not cleanup.future.done()]
        if pending:
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                wait(pending, timeout=process_cleanup.CLEANUP_TIMEOUT_SECONDS)
        self._finish_reader_cleanup()

    def _cleanup_pending(self, provider):
        cleanup = self._process_cleanups.get(provider)
        if cleanup is None:
            return False
        if not cleanup.future.done():
            return True
        del self._process_cleanups[provider]
        return False

    def _start_process_cleanup(self, provider, job, proc, readers):
        cleanup = self._process_cleanups.get(provider)
        if cleanup is None or cleanup.job is not job or cleanup.proc is not proc:
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                loop = next((task.get_loop() for task in readers if task is not None and hasattr(task, "get_loop")), None)
            cleanup = process_cleanup.ProcessCleanup(provider, job, proc, readers, loop)
            self._process_cleanups[provider] = cleanup
            cleanup.start()
        active = self._active.get(provider)
        if active is not None and active[0] is job and active[1] is proc:
            del self._active[provider]
        return cleanup

    def _set_active(self, provider, job, proc, read_tasks=()):
        self._active[provider] = (job, proc, read_tasks)

    def _set_active_reads(self, provider, job, read_tasks):
        active = self._active.get(provider)
        if active is not None and active[0] is job:
            self._active[provider] = (job, active[1], read_tasks)

    async def _cleanup_usage_process(self, provider, job, proc, readers):
        cleanup = self._start_process_cleanup(provider, job, proc, readers)
        try:
            error, confirmed = await cleanup.wait()
        except asyncio.TimeoutError:
            self._reader_cleanup_safe = False
            return f"{provider}_CLEANUP_TIMEOUT"
        except asyncio.CancelledError:
            if not cleanup.future.done() or cleanup.future.result() != (None, True):
                self._reader_cleanup_safe = False
            raise
        if cleanup.exit_incomplete or error == f"{provider}_EXIT_INCOMPLETE":
            self._record_lingering_process(provider, job, proc, cleanup.evidence)
            self._reader_cleanup_safe = False
        elif not confirmed or error == f"{provider}_READER_CANCEL_FAILED":
            self._reader_cleanup_safe = False
        return error

    def _start_active_cleanup(self):
        for provider, (job, proc, read_tasks) in list(self._active.items()):
            self._start_process_cleanup(provider, job, proc, read_tasks)

    def _finish_reader_cleanup(self):
        for cleanup in self._process_cleanups.values():
            if not cleanup.future.done() or not cleanup.future.result()[1]:
                self._reader_cleanup_safe = False
        if any(self._prune_lingering_processes(p) for p in tuple(self._lingering_processes.keys())):
            self._reader_cleanup_safe = False
        if self._reader_workspace is not None and self._reader_cleanup_safe and not self._active:
            self._reader_workspace.cleanup()
            self._reader_workspace = None
