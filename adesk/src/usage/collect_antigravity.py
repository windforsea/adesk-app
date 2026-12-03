from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import List, Optional, Tuple

from adesk.src.cli_runner.cli_paths import AGY_BACKGROUND_UPDATER, cli_environment, find_cli_executable
from adesk.src.executor.model_availability import parse_agy_models
from .common import utc_now
from .models import UsageWindow
from .parse_antigravity import parse_antigravity_usage_payload
from .process_cleanup import PipeReader, finalize_collection, drain_stderr, read_stdout
from adesk.src.cli_runner import winjob


class AntigravityCollectorMixin:
    async def _collect_antigravity_usage(
        self,
        antigravity_executable: Optional[str] = None,
        timeout: float = 30.0,
        models_only: bool = False,
    ) -> Tuple[str, List[UsageWindow], Optional[str], Optional[str]]:
        if self._cleanup_pending("ANTIGRAVITY"):
            return "error", [], "ANTIGRAVITY_CLEANUP_TIMEOUT", None
        if self._lingering_limit_exceeded("ANTIGRAVITY"):
            return "error", [], self._format_lingering_error("ANTIGRAVITY", "ANTIGRAVITY_ZOMBIE_LIMIT_EXCEEDED"), None

        executable = (
            antigravity_executable
            or find_cli_executable("agy")
        )
        if not executable or not os.path.isfile(executable):
            return "unavailable", [], "ANTIGRAVITY_NOT_INSTALLED", None

        if sys.platform != "win32":
            return "unavailable", [], "WINDOWS_JOB_REQUIRED", None

        reader_cwd = self._reader_cwd()
        log_file = Path(reader_cwd) / "agy_usage.log"
        command = [executable, "-p", "/usage", "--output-format", "json", "--log-file", str(log_file)]
        if models_only:
            command = [executable, "models"]
        env = cli_environment("Antigravity", dict(os.environ, PYTHONUTF8="1", PYTHONUNBUFFERED="1"), background=True)

        job = None
        proc = None
        stdout_reader = None
        stderr_reader = None
        stderr_task = None
        stdout_task = None

        async def _do_exec() -> Tuple[str, List[UsageWindow], Optional[str], Optional[str]]:
            nonlocal job, proc, stdout_reader, stderr_reader, stderr_task, stdout_task
            try:
                if not models_only:
                    log_file.unlink(missing_ok=True)
                job = winjob.WindowsJob()
                proc = job.launch(
                    command,
                    cwd=reader_cwd,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
                job.kill_matching(AGY_BACKGROUND_UPDATER)
            except Exception:
                return "error", [], "ANTIGRAVITY_JOB_LAUNCH_FAILED", None

            self._set_active("ANTIGRAVITY", job, proc)

            stdout_reader = PipeReader(proc.stdout)
            stderr_reader = PipeReader(proc.stderr)
            stdout_reader.start()
            stderr_reader.start()

            stderr_task = asyncio.create_task(drain_stderr(proc, stderr_reader))
            stdout_task = asyncio.create_task(read_stdout(
                job, proc, stdout_reader, self._recover_buffered_output, models_only=models_only,
            ))
            self._set_active_reads("ANTIGRAVITY", job, (stdout_task, stderr_task, stdout_reader, stderr_reader))

            recovered_from_buffer = False
            try:
                out_str = await asyncio.wait_for(stdout_task, timeout=timeout)
            except (asyncio.TimeoutError, TimeoutError):
                out_str = self._recover_buffered_output(job, proc, stdout_reader, models_only=models_only)
                if out_str is None:
                    return "error", [], "ANTIGRAVITY_TIMEOUT", None
                recovered_from_buffer = True
            except ValueError as ve:
                if str(ve) == "OUTPUT_LIMIT_EXCEEDED":
                    return "error", [], "ANTIGRAVITY_OUTPUT_LIMIT_EXCEEDED", None
                return "error", [], "ANTIGRAVITY_READ_FAILED", None

            if not recovered_from_buffer:
                try:
                    await asyncio.to_thread(proc.wait, timeout=1.0)
                except Exception:
                    pass

                if proc.returncode != 0 and not (proc.returncode is None and self._is_zero_exit_requested(job, proc)):
                    return "error", [], f"ANTIGRAVITY_EXIT_{proc.returncode}", None

            if models_only:
                return "fresh", parse_agy_models(out_str), None, None

            try:
                payload = json.loads(out_str)
            except Exception:
                return "error", [], "ANTIGRAVITY_INVALID_JSON", None

            obs_at = utc_now()
            status, windows, err = parse_antigravity_usage_payload(payload, obs_at)
            if err:
                return "error", [], err, None

            return status, windows, None, None

        try:
            result = await _do_exec()
        except (asyncio.TimeoutError, TimeoutError):
            result = "error", [], "ANTIGRAVITY_TIMEOUT", None
        except Exception:
            result = "error", [], "ANTIGRAVITY_PROCESS_ERROR", None
        finally:
            cleanup_error = await self._cleanup_usage_process(
                "ANTIGRAVITY", job, proc, (stdout_reader, stderr_reader, stdout_task, stderr_task))

        return finalize_collection(
            "ANTIGRAVITY", result, cleanup_error, self._format_lingering_error, self.get_lingering_processes,
        )

