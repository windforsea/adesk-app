from __future__ import annotations

import json
import os
import sys
from typing import List, Optional, Tuple

from adesk.src.cli_runner.cli_paths import find_cli_executable
from ..cli_runner import claude_api_billing
from .common import utc_now
from .models import UsageWindow
import zoneinfo
from .parse_claude import parse_claude_usage_text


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

        def parse_output(out_str):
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

        return await self._run_usage_command(
            "CLAUDE", command, env, timeout,
            get_cwd=self._reader_cwd, parse_output=parse_output,
        )
