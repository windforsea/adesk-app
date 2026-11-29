from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from typing import List, Optional, Tuple

from adesk.src.cli_runner.cli_paths import find_cli_executable
from ..cli_runner import claude_api_billing
from .common import utc_now
from .models import UsageWindow
import zoneinfo
from .parse_claude import parse_claude_usage_text
from .process_cleanup import PipeReader
from adesk.src.cli_runner import winjob


def _get_executable_signature(executable: str) -> str:
    try:
        st = os.stat(executable)
        return f"{os.path.abspath(executable)}:{st.st_mtime_ns}:{st.st_size}"
    except Exception:
        return os.path.abspath(executable)


class ClaudeCollectorMixin:
    async def _collect_claude_usage(
        self,
        claude_executable: Optional[str] = None,
        timeout: float = 30.0,
    ) -> Tuple[str, List[UsageWindow], Optional[str], Optional[str]]:
        if self._cleanup_pending("CLAUDE"):
            return "error", [], "CLAUDE_CLEANUP_TIMEOUT", None
        if self._lingering_limit_exceeded("CLAUDE"):
            return "error", [], self._format_lingering_error("CLAUDE", "CLAUDE_ZOMBIE_LIMIT_EXCEEDED"), None

        executable = claude_executable or find_cli_executable("claude")
        if not executable or not os.path.isfile(executable):
            return "unavailable", [], "CLAUDE_NOT_INSTALLED", None

        sig = _get_executable_signature(executable)
        if sig in self._disabled_claude_signatures:
            return "unavailable", [], "CLAUDE_READER_DISABLED", None

        if sys.platform != "win32":
            return "unavailable", [], "WINDOWS_JOB_REQUIRED", None

        try:
            zoneinfo.ZoneInfo("UTC")
        except zoneinfo.ZoneInfoNotFoundError:
            return "error", [], "CLAUDE_TZDATA_MISSING", None

        command = [
            executable,
            "-p",
            "/usage",
            "--output-format", "json",
            "--no-session-persistence",
            "--setting-sources", "project,local",
            "--settings", '{"disableAllHooks":true}',
            "--strict-mcp-config",
            "--mcp-config", '{"mcpServers":{}}',
        ]
        env = claude_api_billing.reader_env(dict(os.environ, PYTHONUTF8="1", PYTHONUNBUFFERED="1"))

        job = None
        proc = None
        stdout_reader = None
        stderr_reader = None
        stderr_task = None
        stdout_task = None
        cleanup_error: Optional[str] = None

        async def _do_exec() -> Tuple[str, List[UsageWindow], Optional[str], Optional[str]]:
            nonlocal job, proc, stdout_reader, stderr_reader, stderr_task, stdout_task
            try:
                job = winjob.WindowsJob()
                proc = job.launch(
                    command,
                    cwd=self._reader_cwd(),
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
            except Exception:
                return "error", [], "CLAUDE_JOB_LAUNCH_FAILED", None

            self._set_active("CLAUDE", job, proc)

            stdout_reader = PipeReader(proc.stdout)
            stderr_reader = PipeReader(proc.stderr)
            stdout_reader.start()
            stderr_reader.start()

            async def _drain_stderr():
                try:
                    while proc.poll() is None:
                        line = await stderr_reader.readline()
                        if not line:
                            break
                except Exception:
                    pass

            stderr_task = asyncio.create_task(_drain_stderr())

            async def _read_stdout() -> str:
                chunks = []
                total_bytes = 0
                while True:
                    chunk = await stdout_reader.read(8192)
                    if not chunk:
                        break
                    chunks.append(chunk)
                    total_bytes += len(chunk)
                    if total_bytes > 1048576:
                        raise ValueError("OUTPUT_LIMIT_EXCEEDED")
                    recovered = self._recover_buffered_output(job, proc, stdout_reader)
                    if recovered is not None and job is not None and hasattr(job, "evidence"):
                        try:
                            if job.evidence().get("root_ended") is False:
                                return recovered
                        except Exception:
                            pass
                return b"".join(chunks).decode("utf-8", errors="replace")

            stdout_task = asyncio.create_task(_read_stdout())
            self._set_active_reads("CLAUDE", job, (stdout_task, stderr_task, stdout_reader, stderr_reader))

            recovered_from_buffer = False
            try:
                out_str = await asyncio.wait_for(stdout_task, timeout=timeout)
            except (asyncio.TimeoutError, TimeoutError):
                out_str = self._recover_buffered_output(job, proc, stdout_reader)
                if out_str is None:
                    return "error", [], "CLAUDE_TIMEOUT", None
                recovered_from_buffer = True
            except ValueError as ve:
                if str(ve) == "OUTPUT_LIMIT_EXCEEDED":
                    return "error", [], "CLAUDE_OUTPUT_LIMIT_EXCEEDED", None
                return "error", [], "CLAUDE_READ_FAILED", None

            if not recovered_from_buffer:
                try:
                    await asyncio.to_thread(proc.wait, timeout=1.0)
                except Exception:
                    pass

                if proc.returncode != 0 and not (proc.returncode is None and self._is_zero_exit_requested(job, proc)):
                    return "error", [], f"CLAUDE_EXIT_{proc.returncode}", None

            try:
                payload = json.loads(out_str)
            except Exception:
                return "error", [], "CLAUDE_INVALID_JSON", None

            if not isinstance(payload, dict):
                return "error", [], "CLAUDE_INVALID_JSON", None

            if payload.get("is_error") is not False:
                return "error", [], "CLAUDE_ERROR_RESPONSE", None

            num_turns = payload.get("num_turns")
            if type(num_turns) is not int or num_turns != 0:
                self._disabled_claude_signatures.add(sig)
                return "error", [], "CLAUDE_NONZERO_TURNS_DISABLED", None

            result_str = payload.get("result")
            if not isinstance(result_str, str):
                return "error", [], "CLAUDE_INVALID_RESULT", None

            obs_at = utc_now()
            windows = parse_claude_usage_text(result_str, obs_at)
            return "fresh", windows, None, None

        provisional_status = "error"
        provisional_windows: List[UsageWindow] = []
        provisional_error: Optional[str] = None
        provisional_scope: Optional[str] = None

        try:
            provisional_status, provisional_windows, provisional_error, provisional_scope = await _do_exec()
        except (asyncio.TimeoutError, TimeoutError):
            provisional_status, provisional_windows, provisional_error, provisional_scope = "error", [], "CLAUDE_TIMEOUT", None
        except Exception:
            provisional_status, provisional_windows, provisional_error, provisional_scope = "error", [], "CLAUDE_PROCESS_ERROR", None
        finally:
            cleanup_error = await self._cleanup_usage_process(
                "CLAUDE", job, proc, (stdout_reader, stderr_reader, stdout_task, stderr_task))

        if provisional_status == "fresh":
            if cleanup_error and cleanup_error != "CLAUDE_EXIT_INCOMPLETE":
                return "error", [], self._format_lingering_error("CLAUDE", cleanup_error), None
            return "fresh", provisional_windows, None, provisional_scope
        else:
            err = (cleanup_error if cleanup_error == "CLAUDE_CLEANUP_TIMEOUT"
                   else provisional_error or cleanup_error or "CLAUDE_PROCESS_ERROR")
            if cleanup_error == "CLAUDE_EXIT_INCOMPLETE" or self.get_lingering_processes("CLAUDE"):
                err = self._format_lingering_error("CLAUDE", err)
            return "error", [], err, None

