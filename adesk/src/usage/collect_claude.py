from __future__ import annotations

import json
import os
from typing import List, Optional, Tuple

from adesk.src.cli_runner.cli_paths import cli_environment, find_cli_executable
from ..cli_runner import claude_api_billing
from ..executor.model_availability import parse_claude_model_list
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


_ISOLATION_ARGS = (
    "--no-session-persistence",
    "--setting-sources", "project,local",
    "--settings", '{"disableAllHooks":true}',
    "--strict-mcp-config",
    "--mcp-config", '{"mcpServers":{}}',
)
_MODELS_REQUEST = {"type": "control_request", "request_id": "models", "request": {"subtype": "initialize"}}


def _reader_environment():
    env = cli_environment("Claude", dict(os.environ, PYTHONUTF8="1", PYTHONUNBUFFERED="1"))
    return claude_api_billing.reader_env(env)


def _parse_models_output(out_str):
    rows = None
    for line in out_str.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("type") in ("assistant", "result"):
            return "fresh", None, None, None
        response = event.get("response")
        if (event.get("type") == "control_response" and isinstance(response, dict)
                and response.get("request_id") == "models" and isinstance(response.get("response"), dict)):
            rows = response["response"].get("models")
    return "fresh", parse_claude_model_list(rows), None, None


class ClaudeCollectorMixin:
    async def _collect_claude_usage(
        self,
        claude_executable: Optional[str] = None,
        timeout: float = 30.0,
    ) -> Tuple[str, List[UsageWindow], Optional[str], Optional[str]]:
        sig = None

        def check_claude_executable(path: str):
            nonlocal sig
            sig = _get_executable_signature(path)
            if sig in self._disabled_claude_signatures:
                return "unavailable", [], "CLAUDE_READER_DISABLED", None
            return None

        executable, blocked = self._prepare_usage_collection(
            "CLAUDE",
            claude_executable,
            lambda: find_cli_executable("claude"),
            check_executable=check_claude_executable,
        )
        if blocked is not None:
            return blocked

        try:
            zoneinfo.ZoneInfo("UTC")
        except zoneinfo.ZoneInfoNotFoundError:
            return "error", [], "CLAUDE_TZDATA_MISSING", None

        command = [
            executable,
            "-p",
            "/usage",
            "--output-format", "json",
            *_ISOLATION_ARGS,
        ]
        env = _reader_environment()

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

    async def _collect_claude_models(self, claude_executable: Optional[str] = None, timeout: float = 15.0):
        executable, blocked = self._prepare_usage_collection(
            "CLAUDE", claude_executable, lambda: find_cli_executable("claude"))
        if blocked is not None:
            return blocked
        command = [
            executable,
            "-p",
            "--input-format", "stream-json",
            "--output-format", "stream-json",
            "--verbose",
            *_ISOLATION_ARGS,
        ]
        return await self._run_usage_command(
            "CLAUDE", command, _reader_environment(), timeout,
            get_cwd=self._reader_cwd, parse_output=_parse_models_output,
            stdin_data=(json.dumps(_MODELS_REQUEST) + "\n").encode("utf-8"),
        )
