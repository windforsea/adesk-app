#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from acp_delegate import DelegateHooks, new_state, run_and_report, run_session  # noqa: E402
from delegation_record import add_session_cli_arguments  # noqa: E402
from adesk.src.cli_runner import capabilities, grok_acp, grok_sessions  # noqa: E402
from adesk.src.cli_runner.call_usage import call_usage_from_events  # noqa: E402
from adesk.src.cli_runner.cli_paths import cli_environment  # noqa: E402
from adesk.src.cli_runner.codex_app_server import (  # noqa: E402
    CodexAppServerClient, CodexAppServerError, CodexAppServerTimeout,
)
from adesk.src.texts import server_text  # noqa: E402


def build_command(grok):
    return grok_acp.grok_command(grok)


class _GrokClient(CodexAppServerClient):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.session_id = None
        self.denied = []

    def _deny_request(self, message):
        response, denied = grok_acp.permission_decision(
            message.get("method"), message.get("params"), self.session_id)
        if denied:
            self.denied.append(denied)
        self._queue_message(dict(id=message["id"], **response))


class _Grok(DelegateHooks):
    cli = "grok"
    errors = DelegateHooks.errors + (TypeError,)

    async def session_params(self, args):
        return dict(cwd=str(args.cd.resolve()), mcpServers=[])

    def request_error(self, operation, exc):
        return grok_acp.request_error(operation, dict(code=exc.code, message=str(exc)))

    def session_missing(self, error):
        return error.kind == "session"

    def protocol_error(self):
        return grok_acp.GrokError("protocol", server_text(None, "cli_grok_protocol_unsupported"))

    def mismatch_error(self):
        return grok_acp.GrokError("session", server_text(None, "cli_grok_session_mismatch"))

    def missing_id_error(self):
        return grok_acp.GrokError("protocol", server_text(None, "cli_grok_no_session_id"))

    async def select_model(self, client, args, session_id):
        client.session_id = session_id
        try:
            await client.request("session/set_model", grok_acp.model_params(session_id, args.model, args.effort))
        except CodexAppServerError as exc:
            raise self.request_error("session/set_model", exc) from exc

    def prompt_error(self, exc, received):
        error = self.request_error("session/prompt", exc)
        if received:
            error = grok_acp.GrokError(
                error.kind, str(error) + server_text(None, "cli_acp_received_response", response=received))
        return error

    def complete(self, client, state, session_id, result, line, text, received):
        if not isinstance(result, dict):
            raise grok_acp.GrokError(
                "protocol", server_text(None, "cli_grok_response_invalid", operation="session/prompt"))
        usage = call_usage_from_events("Grok", [json.loads(line)], {})
        if usage:
            usage["session_id"] = session_id
        state["usage"] = usage
        reason = result.get("stopReason")
        if reason == "cancelled" and client.denied:
            message = server_text(None, "cli_grok_denied", tools=", ".join(dict.fromkeys(client.denied)))
            if received:
                message += server_text(None, "cli_acp_received_response", response=received)
            raise grok_acp.GrokError("denied", message)
        if reason != "end_turn":
            raise grok_acp.GrokError("failed", server_text(None, "cli_grok_turn_incomplete", reason=reason))
        if not text:
            raise grok_acp.GrokError("failed", server_text(None, "cli_empty_output"))
        state["text"] = text

    def record_failure(self, state, exc):
        state["error"] = str(exc)
        if isinstance(exc, CodexAppServerTimeout):
            state["error_kind"] = "timeout"
        else:
            state["error_kind"] = exc.kind if isinstance(exc, grok_acp.GrokError) else "failed"


async def run(command, args, instruction, events, env=None):
    client = _GrokClient(command, cwd=args.cd, env=env if env is not None else cli_environment("Grok"))
    return await run_session(client, _Grok(), args, instruction, events, new_state(error_kind=None))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    add_session_cli_arguments(parser, "--grok")
    args = parser.parse_args(argv)
    try:
        grok = args.grok or capabilities.find_grok_executable()
        if not grok:
            raise ValueError("grok executable not found")
        instruction = args.instruction.read_bytes().decode("utf-8")
        if not args.cd.is_dir():
            raise ValueError(f"working directory not found: {args.cd}")
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2

    env = cli_environment("Grok")

    def execute(events):
        blocked = capabilities.grok_route_block(grok, env, str(args.cd))
        if blocked:
            return dict(new_state(error_kind="route"), error=blocked, stderr="", returncode=None)
        return asyncio.run(run(build_command(grok), args, instruction, events, env=env))

    return run_and_report(args, cli="grok", model=args.model, execute=execute,
                          delete=grok_sessions.delete_grok_session, extra_keys=("error_kind",))


if __name__ == "__main__":
    sys.exit(main())
