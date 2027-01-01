from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import List, Optional, Tuple

from adesk.src.cli_runner import grok_sessions
from adesk.src.cli_runner.acp_client import initialize_params, request_line
from adesk.src.cli_runner.cli_paths import cli_environment
from adesk.src.cli_runner.capabilities import find_grok_executable
from adesk.src.cli_runner.grok_acp import grok_command
from adesk.src.executor.model_availability import parse_grok_model_list
from .common import RING_DURATION_INNER, parse_timestamp, utc_now
from .models import UsageWindow

_SESSION_REQUEST_ID = 2


def parse_grok_usage(payload, observed_at):
    if not isinstance(payload, dict) or payload.get("period") != "weekly" or payload.get("partialFailure"):
        return []
    used = payload.get("usedPercent")
    resets_at = parse_timestamp(payload.get("resetsAt"))
    if type(used) not in (int, float) or not 0 <= used < float("inf") or resets_at is None:
        return []
    return [UsageWindow(
        "grok_weekly", RING_DURATION_INNER, used_percent=used, remaining_percent=max(0, 100 - used),
        resets_at=resets_at, observed_at=observed_at, source_path="grok usage --json")]


def _parse_usage_output(output):
    try:
        payload = json.loads(output)
    except ValueError:
        return "error", [], "GROK_INVALID_JSON", None
    windows = parse_grok_usage(payload, utc_now())
    plan = payload.get("plan") if isinstance(payload, dict) else None
    return "fresh", windows, None, plan if isinstance(plan, str) else None


def _parse_session_output(output):
    for line in output.splitlines():
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if isinstance(message, dict) and message.get("id") == _SESSION_REQUEST_ID:
            result = message.get("result")
            if not isinstance(result, dict):
                return "error", None, "GROK_MODELS_FAILED", None
            session_id = result.get("sessionId")
            return "fresh", (session_id, parse_grok_model_list(result.get("models"))), None, None
    return "error", None, "GROK_MODELS_FAILED", None


def _session_request(cwd):
    requests = (
        (1, "initialize", initialize_params()),
        (_SESSION_REQUEST_ID, "session/new", dict(cwd=cwd, mcpServers=[])),
    )
    return b"".join(request_line(method, params, key) for key, method, params in requests)


class GrokCollectorMixin:
    async def _run_grok(self, executable, arguments, parse_output, timeout, stdin_data=None):
        executable, blocked = self._prepare_usage_collection("GROK", executable, find_grok_executable)
        if blocked is not None:
            return blocked
        return await self._run_usage_command(
            "GROK", grok_command(executable) if arguments is None else [executable, *arguments], cli_environment("Grok", dict(os.environ)), timeout,
            get_cwd=self._reader_cwd, parse_output=parse_output, stdin_data=stdin_data,
        )

    async def _collect_grok_usage(
        self, executable: Optional[str] = None, timeout: float = 20.0,
    ) -> Tuple[str, List[UsageWindow], Optional[str], Optional[str]]:
        status, windows, error, scope = await self._run_grok(
            executable, ["usage", "--json"], _parse_usage_output, timeout)
        if status == "fresh" and not windows:
            status = "unavailable"
        return status, windows, error, scope

    async def _collect_grok_models(self, executable: Optional[str] = None, timeout: float = 20.0):
        status, parsed, error, _ = await self._run_grok(
            executable, None, _parse_session_output, timeout,
            stdin_data=_session_request(self._reader_cwd()))
        if status != "fresh":
            return status, None, error
        session_id, models = parsed
        if isinstance(session_id, str) and session_id and not session_id.startswith("-"):
            warning = await asyncio.to_thread(grok_sessions.delete_grok_session, session_id, timeout=10.0)
            if warning:
                logging.getLogger(__name__).warning("%s", warning)
        return status, models, None
