from __future__ import annotations

import asyncio
import json
import os
import subprocess
import time
from typing import List, Optional, Tuple

from .common import utc_now
from .models import UsageWindow
from adesk.src.cli_runner import find_codex_executable
from adesk.src.cli_runner.cli_paths import codex_app_server_command
from adesk.src.executor.model_availability import parse_codex_model_list
from .parse_codex import parse_codex_rate_limits_payload, parse_codex_reset_credits
from .process_cleanup import PipeReader, finalize_collection
from adesk.src.cli_runner import process_scope


class _CodexSession:
    def __init__(self):
        self.job = None
        self.proc = None
        self.stdout_reader = None
        self.stderr_reader = None
        self.stderr_task = None
        self.active_read_task = None
        self.total_bytes_read = 0


async def _drain_stderr(session):
    try:
        while session.proc.poll() is None:
            line = await session.stderr_reader.readline()
            if not line:
                break
    except Exception:
        pass


async def _readline_bounded(session) -> str:
    line_bytes = await session.stdout_reader.readline(65536)
    if not line_bytes:
        return ""
    return line_bytes.decode("utf-8", errors="replace").strip()


async def _read_one_line(collector, session, remaining_time):
    session.active_read_task = asyncio.create_task(_readline_bounded(session))
    collector._set_active_reads(
        "CODEX", session.job,
        (session.active_read_task, session.stderr_task, session.stdout_reader, session.stderr_reader),
    )
    return await asyncio.wait_for(session.active_read_task, timeout=remaining_time)


def _start_session(collector, session, executable):
    command = [*codex_app_server_command(executable), "--disable", "hooks", "--disable", "apps", "--disable", "shell_tool"]
    env = dict(os.environ, PYTHONUTF8="1", PYTHONUNBUFFERED="1")

    try:
        session.job = process_scope.new_scope()
        session.proc = session.job.launch(
            command,
            cwd=os.getcwd(),
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except Exception:
        return False

    collector._set_active("CODEX", session.job, session.proc)

    session.stdout_reader = PipeReader(session.proc.stdout)
    session.stderr_reader = PipeReader(session.proc.stderr)
    session.stdout_reader.start()
    session.stderr_reader.start()

    session.stderr_task = asyncio.create_task(_drain_stderr(session))
    return True


def _send_rpc(session, method, params, request_id=None):
    message = {"jsonrpc": "2.0"}
    if request_id is not None:
        message["id"] = request_id
    message.update(method=method, params=params)
    stdin = session.proc.stdin
    stdin.write((json.dumps(message) + "\n").encode("utf-8"))
    stdin.flush()


CODEX_MAX_OUTPUT_BYTES = 1048576


async def _read_next_rpc_message(collector, session, deadline, *, min_timeout):
    while time.monotonic() < deadline:
        remaining_time = max(min_timeout, deadline - time.monotonic())
        line = await _read_one_line(collector, session, remaining_time)
        if not line:
            return None, None
        session.total_bytes_read += len(line.encode("utf-8"))
        if session.total_bytes_read > CODEX_MAX_OUTPUT_BYTES:
            return None, "CODEX_OUTPUT_LIMIT_EXCEEDED"
        try:
            response = json.loads(line)
        except Exception:
            continue
        if isinstance(response, dict):
            return response, None
    return None, None


async def _read_required_response(collector, session, deadline, request_id):
    while True:
        response, error = await _read_next_rpc_message(collector, session, deadline, min_timeout=0.1)
        if error:
            return None, error
        if response is None:
            return None, None
        if response.get("id") == request_id:
            if request_id == 1 and "error" not in response and "result" not in response:
                continue
            return response, None


async def _read_rate_limits(collector, session, deadline):
    assert session.proc.stdin is not None
    _send_rpc(session, "initialize", {"clientInfo": {"name": "adesk", "version": "1.0.0"}}, 1)
    response, error = await _read_required_response(collector, session, deadline, 1)
    if error:
        return None, error
    if not response:
        return None, "CODEX_INIT_FAILED"
    if "error" in response:
        return None, "CODEX_INIT_REJECTED"

    _send_rpc(session, "initialized", {})
    _send_rpc(session, "account/rateLimits/read", {}, 2)
    return await _read_required_response(collector, session, deadline, 2)


def _parse_rate_limits(target_response, extra_result):
    obs_at = utc_now()
    if not target_response:
        return "error", [], "CODEX_READ_FAILED", None

    if "error" in target_response:
        return "error", [], "CODEX_RATE_LIMITS_REJECTED", None

    res_obj = target_response.get("result", {})
    if not isinstance(res_obj, dict):
        return "error", [], "CODEX_INVALID_RESULT", None

    windows = parse_codex_rate_limits_payload(res_obj, obs_at)
    if extra_result is not None:
        extra_result["reset_credits"] = parse_codex_reset_credits(res_obj, obs_at)

    allowed_scopes = {
        "individual", "team", "enterprise", "business", "pro",
        "free", "standard", "plus", "usage_based", "unknown"
    }
    scope_raw = res_obj.get("accountScope") or res_obj.get("account")
    scope_str = "standard"
    if isinstance(scope_raw, dict):
        stype = scope_raw.get("type") or scope_raw.get("plan_type")
        if isinstance(stype, str):
            s = stype.strip().lower()
            if s in allowed_scopes:
                scope_str = s
    elif isinstance(scope_raw, str):
        s = scope_raw.strip().lower()
        if s in allowed_scopes:
            scope_str = s

    return "fresh", windows, None, scope_str


async def _request_optional(collector, session, deadline, request_id, method, params):
    _send_rpc(session, method, params, request_id)
    while True:
        response, error = await _read_next_rpc_message(collector, session, deadline, min_timeout=0.001)
        if error:
            raise ValueError(error)
        if response is None:
            return {}
        if response.get("id") == request_id:
            return response


async def _collect_availability(collector, session, deadline, availability_result):
    try:
        account_response = await _request_optional(collector, session, deadline, 3, "account/read", {})
        account_result = account_response.get("result")
        account = account_result.get("account") if isinstance(account_result, dict) else None
        if isinstance(account, dict) and (account.get("planType") is None
                or isinstance(account.get("planType"), str)):
            availability_result["plan"] = account.get("planType")
        pages = []
        cursor = None
        for page_index in range(5):
            params = {"includeHidden": True}
            if cursor:
                params["cursor"] = cursor
            response = await _request_optional(collector, session, deadline, 4 + page_index, "model/list", params)
            if "error" in response or "result" not in response:
                break
            page = response["result"]
            pages.append(page)
            cursor = page.get("nextCursor") if isinstance(page, dict) else None
            if not cursor or not isinstance(cursor, str) or page_index == 4:
                parsed = parse_codex_model_list(pages)
                models, details = parsed or (None, None)
                availability_result.update(models=models, details=details, invalid=parsed is None)
                break
    except (OSError, ValueError):
        return


async def _run_rpc(collector, session, executable, timeout, availability_result, extra_result):
    if not _start_session(collector, session, executable):
        return "error", [], "CODEX_JOB_LAUNCH_FAILED", None

    deadline = time.monotonic() + timeout
    response, error = await _read_rate_limits(collector, session, deadline)
    if error:
        return "error", [], error, None

    result = _parse_rate_limits(response, extra_result)
    if result[0] == "fresh" and availability_result is not None:
        await _collect_availability(collector, session, deadline, availability_result)
    return result


async def _cleanup_session(collector, session):
    return await collector._cleanup_usage_process(
        "CODEX", session.job, session.proc,
        (session.stdout_reader, session.stderr_reader, session.active_read_task, session.stderr_task),
    )


class CodexCollectorMixin:
    async def _collect_codex_usage(
        self,
        codex_executable: str,
        timeout: float = 30.0,
        availability_result: Optional[dict] = None,
        extra_result: Optional[dict] = None,
    ) -> Tuple[str, List[UsageWindow], Optional[str], Optional[str]]:
        executable, blocked = self._prepare_usage_collection(
            "CODEX",
            codex_executable,
            find_codex_executable,
        )
        if blocked is not None:
            return blocked

        session = _CodexSession()
        try:
            result = await _run_rpc(
                self, session, executable, timeout, availability_result, extra_result,
            )
        except (asyncio.TimeoutError, TimeoutError):
            result = "error", [], "CODEX_TIMEOUT", None
        except Exception:
            result = "error", [], "CODEX_PROCESS_ERROR", None
        finally:
            cleanup_error = await _cleanup_session(self, session)

        return finalize_collection(
            "CODEX", result, cleanup_error, self._format_lingering_error, self.get_lingering_processes,
            discard_on_cleanup_failure=(availability_result, extra_result),
        )

