#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

from acp_delegate import run_and_report
from delegation_record import add_session_cli_arguments, rpc_error_message, save_session
from adesk.src.cli_runner.capabilities import find_codex_executable
from adesk.src.cli_runner.cli_paths import codex_app_server_command
from adesk.src.cli_runner.call_usage import CodexCallUsage
from adesk.src.cli_runner.codex_app_server import CodexAppServerClient, CodexAppServerError, CodexAppServerTimeout


def find_codex(explicit=None):
    if explicit:
        return explicit
    if os.environ.get("CODEX_EXE"):
        return os.environ["CODEX_EXE"]
    return find_codex_executable()


def build_command(codex):
    return codex_app_server_command(codex)


def _text_of(item):
    text = item.get("text")
    return text if isinstance(text, str) else ""


async def _turn(client, args, instruction, events, usage, state):
    await client.start()
    await client.initialize()
    thread = dict(model=args.model, cwd=str(args.cd.resolve()), config=dict(model_reasoning_effort=args.effort))
    if args.resume:
        try:
            await client.resume_thread(args.resume, **thread)
        except CodexAppServerError:
            state["session_missing"] = True
            raise
    else:
        await client.start_thread(ephemeral=not args.keep_session, **thread)
    if args.keep_session or args.resume:
        state["session_id"] = client.thread_id
        save_session(args.events, "codex", client.thread_id)
    turn = await client.start_turn([dict(type="text", text=instruction)], model=args.model, effort=args.effort)
    turn_id = turn["turn"]["id"]
    messages = {}
    while True:
        message = await client.next_notification()
        events.write(json.dumps(message, ensure_ascii=False) + "\n")
        events.flush()
        params = message.get("params") or {}
        if params.get("threadId") != client.thread_id:
            continue
        turn_info = params.get("turn") or {}
        if (params.get("turnId") or turn_info.get("id")) != turn_id:
            continue
        method = message.get("method")
        item = params.get("item") or {}
        if method == "thread/tokenUsage/updated":
            usage.feed(params["tokenUsage"])
        elif method == "item/completed" and item.get("type") == "agentMessage":
            messages[item["id"]] = _text_of(item)
        elif method == "item/completed" and item.get("type") == "commandExecution":
            state["tool_calls"] += 1
        elif method == "turn/completed":
            for item in turn_info.get("items") or []:
                if item.get("type") == "agentMessage":
                    messages[item["id"]] = _text_of(item)
            state["text"] = next(reversed(messages.values()), "")
            if turn_info.get("status") != "completed":
                state["error"] = f"Codex 턴 실패: {turn_info.get('error') or turn_info.get('status')}"
            return


async def run(command, args, instruction, events):
    state = dict(text="", error="", tool_calls=0, session_id=None, session_missing=False)
    usage = CodexCallUsage()
    client = CodexAppServerClient(command, cwd=args.cd)
    try:
        await _turn(client, args, instruction, events, usage, state)
    except CodexAppServerTimeout as exc:
        state["error"] = str(exc)
    except CodexAppServerError as exc:
        error = dict(message=rpc_error_message(exc))
        if isinstance(exc.data, dict) and "codexErrorInfo" in exc.data:
            error["codexErrorInfo"] = exc.data["codexErrorInfo"]
        events.write(json.dumps(dict(method="error", params=dict(error=error)), ensure_ascii=False) + "\n")
        events.flush()
        state["error"] = str(exc)
    except (OSError, RuntimeError, ValueError, KeyError, AttributeError, TypeError) as exc:
        state["error"] = str(exc)
    finally:
        await client.close()
    state["usage"] = usage.result(client.thread_id)
    state["stderr"] = client.stderr_tail.decode("utf-8", errors="replace")
    state["returncode"] = client.process.returncode if client.process is not None else None
    return state


def _never_delete(session_id):
    raise AssertionError(f"codex session without keep must not be deleted: {session_id}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    add_session_cli_arguments(parser, "--codex")
    args = parser.parse_args(argv)
    try:
        codex = find_codex(args.codex)
        if not codex:
            raise ValueError("codex executable not found")
        instruction = args.instruction.read_bytes().decode("utf-8")
        if not args.cd.is_dir():
            raise ValueError(f"working directory not found: {args.cd}")
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return run_and_report(
        args, cli="codex", model=args.model, delete=_never_delete,
        execute=lambda events: asyncio.run(run(build_command(codex), args, instruction, events)),
    )


if __name__ == "__main__":
    sys.exit(main())
