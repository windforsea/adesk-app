from __future__ import annotations

import json
import os
import sys
import uuid
from pathlib import Path
from typing import List, Optional, Tuple

from adesk.src.cli_runner.cli_paths import AGY_BACKGROUND_UPDATER, cli_environment, find_cli_executable
from adesk.src.executor.model_availability import parse_agy_models
from .common import utc_now
from .models import UsageWindow
from .parse_antigravity import parse_antigravity_usage_payload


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
        command = [executable, "models"]
        if not models_only:
            log_file = _fresh_usage_log(Path(reader_cwd))
            command = [executable, "-p", "/usage", "--output-format", "json", "--log-file", str(log_file)]
        env = cli_environment("Antigravity", dict(os.environ, PYTHONUTF8="1", PYTHONUNBUFFERED="1"), background=True)

        def parse_output(out_str):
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

        def stop_background_updater(job):
            job.kill_matching(AGY_BACKGROUND_UPDATER)

        return await self._run_usage_command(
            "ANTIGRAVITY", command, env, timeout,
            get_cwd=lambda: reader_cwd, parse_output=parse_output, models_only=models_only,
            after_launch=stop_background_updater,
        )


def _fresh_usage_log(folder: Path) -> Path:
    for old in folder.glob("agy_usage*.log"):
        try:
            old.unlink()
        except OSError:
            pass
    return folder / f"agy_usage-{uuid.uuid4().hex[:8]}.log"
