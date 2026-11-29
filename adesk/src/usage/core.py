# -*- coding: utf-8 -*-
from __future__ import annotations

from ..storage.store_settings import UI_LANGUAGES
from ..texts import server_text
import asyncio
from concurrent.futures import wait
from datetime import datetime, timezone
import json
import tempfile
from typing import Any, Dict, List, Optional, Tuple

import psutil

from .models import UsageWindow
from . import process_cleanup
from ..cli_runner.process import same_process_start
from ..executor.model_availability import AvailabilityCache, parse_agy_models

MAX_LINGERING_PROCESSES = 5


class UsageCore:

    def __init__(self, availability_path=None):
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
        pid = entry.get("pid")
        if not entry.get("tracked_by_pid") or not isinstance(pid, int):
            return False
        try:
            if not psutil.pid_exists(pid):
                return False
            created_at = entry.get("created_at")
            if isinstance(created_at, (int, float)):
                p = psutil.Process(pid)
                if not same_process_start(p.create_time(), created_at):
                    return False
            return True
        except Exception:
            return False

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
        tracked_by_pid = False
        if isinstance(pid, int):
            try:
                if psutil.pid_exists(pid):
                    p = psutil.Process(pid)
                    p_ctime = p.create_time()
                    if created_at is None or (isinstance(created_at, (int, float)) and same_process_start(p_ctime, created_at)):
                        if created_at is None:
                            created_at = p_ctime
                        tracked_by_pid = True
            except Exception:
                pass
        if pid is None:
            pid = id(proc if proc is not None else job)
        if created_at is None:
            created_at = datetime.now(timezone.utc).isoformat()
        for existing in alive:
            if (job is not None and existing.get("job") is job) or (
                existing.get("pid") == pid and existing.get("created_at") == created_at
            ):
                return existing
        entry = {
            "pid": pid,
            "created_at": created_at,
            "tracked_by_pid": tracked_by_pid,
            "job": job,
            "proc": proc,
        }
        alive.append(entry)
        self._lingering_processes[key] = alive
        return entry

    def _format_lingering_error(self, provider: str, base_error: Optional[str] = None) -> str:
        key = self._provider_key(provider)
        count = len(self._prune_lingering_processes(key))
        code = base_error or f"{key}_EXIT_INCOMPLETE"
        if count <= 0 or any(server_text({"ui_language": language}, "usage_lingering_recovery") in code
                              for language in UI_LANGUAGES):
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
        if reader is None or not getattr(reader, "buffer", None):
            return None
        raw = bytes(reader.buffer)
        if not raw or len(raw) > 1048576:
            return None
        if not self._is_zero_exit_requested(job, proc):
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
            self._reader_workspace = tempfile.TemporaryDirectory(prefix="adesk-usage-", ignore_cleanup_errors=True)
        return self._reader_workspace.name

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
