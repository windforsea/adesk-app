#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sys
from pathlib import Path

from delegation_record import save_record, utc_now
from adesk.src.cli_runner.call_usage import CodexCallUsage
from adesk.src.cli_runner.codex_app_server import CodexAppServerClient, CodexAppServerTimeout


def find_codex(explicit=None):
    if explicit:
        return explicit
    if os.environ.get("CODEX_EXE"):
        return os.environ["CODEX_EXE"]
    executable = shutil.which("codex")
    if executable:
        return executable
    local_appdata = os.environ.get("LOCALAPPDATA")
    if local_appdata:
        candidates = [path for path in (Path(local_appdata) / "OpenAI" / "Codex" / "bin").glob("*/codex.exe")
                      if path.is_file()]
        if candidates:
            return str(max(candidates, key=lambda path: path.stat().st_mtime_ns))
    return None


def build_command(codex):
    return [str(codex), "app-server", "--stdio"]


def _text_of(item):
    text = item.get("text")
    return text if isinstance(text, str) else ""


async def _turn(client, args, instruction, events, usage, state):
    await client.start()
    await client.initialize()
    await client.start_thread(model=args.model, cwd=str(args.cd.resolve()), ephemeral=True,
                              config=dict(model_reasoning_effort=args.effort))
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
    state = dict(text="", error="", tool_calls=0, timed_out=False)
    usage = CodexCallUsage()
    client = CodexAppServerClient(command, cwd=args.cd)
    try:
        async with asyncio.timeout(args.timeout):
            await _turn(client, args, instruction, events, usage, state)
    except CodexAppServerTimeout as exc:
        state["error"] = str(exc)
    except TimeoutError:
        state["timed_out"] = True
    except (OSError, RuntimeError, ValueError, KeyError, AttributeError, TypeError) as exc:
        state["error"] = str(exc)
    finally:
        await client.close()
    state["usage"] = usage.result(client.thread_id)
    state["stderr"] = client.stderr_tail.decode("utf-8", errors="replace")
    state["returncode"] = client.process.returncode if client.process is not None else None
    return state


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--instruction", required=True, type=Path)
    parser.add_argument("--cd", required=True, type=Path)
    parser.add_argument("--model", required=True)
    parser.add_argument("--effort", required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--delegator", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--events", required=True, type=Path)
    parser.add_argument("--codex")
    parser.add_argument("--timeout", type=int, default=3600)
    args = parser.parse_args(argv)
    try:
        codex = find_codex(args.codex)
        if not codex:
            raise ValueError("codex executable not found")
        instruction = args.instruction.read_bytes().decode("utf-8")
        if not args.cd.is_dir():
            raise ValueError(f"working directory not found: {args.cd}")
        if args.timeout <= 0:
            raise ValueError("timeout must be positive")
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    started_at = utc_now()
    try:
        args.out.unlink(missing_ok=True)
        with args.events.open("w", encoding="utf-8", errors="replace", newline="") as events:
            state = asyncio.run(run(build_command(codex), args, instruction, events))
    except OSError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    ended_at = utc_now()
    stderr = "\n".join(filter(None, [state["stderr"], state["error"]]))
    try:
        Path(str(args.events) + ".stderr").write_text(stderr, encoding="utf-8", errors="replace", newline="")
        args.out.write_text(state["text"], encoding="utf-8", errors="replace", newline="")
        ok = not state["timed_out"] and not state["error"] and bool(state["text"].strip())
        result = "중단" if state["timed_out"] else "완료" if ok else "실패"
        returncode = None if state["timed_out"] else state["returncode"]
        record = save_record(args=args, cli="codex", model=args.model, effort=args.effort,
                             started_at=started_at, ended_at=ended_at, exit_code=returncode, result=result,
                             usage=state["usage"], tool_calls=state["tool_calls"])
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(dict(ok=ok, returncode=returncode, result=result, usage=state["usage"],
                          tool_calls=state["tool_calls"], record=record), ensure_ascii=True))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
