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
from .process_cleanup import PipeReader, finalize_collection, drain_stderr, read_stdout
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

            stderr_task = asyncio.create_task(drain_stderr(proc, stderr_reader))
            stdout_task = asyncio.create_task(read_stdout(
                job, proc, stdout_reader, self._recover_buffered_output,
            ))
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

        try:
            result = await _do_exec()
        except (asyncio.TimeoutError, TimeoutError):
            result = "error", [], "CLAUDE_TIMEOUT", None
        except Exception:
            result = "error", [], "CLAUDE_PROCESS_ERROR", None
        finally:
            cleanup_error = await self._cleanup_usage_process(
                "CLAUDE", job, proc, (stdout_reader, stderr_reader, stdout_task, stderr_task))

        return finalize_collection(
            "CLAUDE", result, cleanup_error, self._format_lingering_error, self.get_lingering_processes,
        )

