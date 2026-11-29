#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from agy_conversations import delete_conversation  # noqa: E402
from delegation_record import save_record, utc_now  # noqa: E402
from adesk.src.cli_runner.call_usage import _collect_call_usage  # noqa: E402
from adesk.src.cli_runner.codex_app_server import CodexAppServerClient, CodexAppServerTimeout  # noqa: E402

DEFAULT_MODEL = "gemini-4-hydrogen-high"
DEFAULT_EFFORT = "high"


def build_command(agy, add_dirs=()):
    command = [str(agy), "acp", "--dangerously-skip-permissions"]
    for directory in add_dirs:
        command += ["--add-dir", directory]
    return command


async def _prompt(client, args, instruction, events, state):
    await client.start()
    init = await client.request("initialize", dict(protocolVersion=1, clientCapabilities={},
                                                   clientInfo=dict(name="ADesk", version="1")))
    if init.get("protocolVersion") != 1:
        raise RuntimeError("Antigravity ACP 프로토콜 버전이 지원되지 않습니다. agy를 업데이트하세요.")
    session = await client.request("session/new", dict(cwd=str(args.cwd.resolve()), additionalDirectories=args.add_dir))
    session_id = session.get("sessionId")
    if not isinstance(session_id, str) or not session_id:
        raise RuntimeError("Antigravity ACP가 대화 ID를 반환하지 않았습니다.")
    state["conversation_id"] = session_id
    for config_id, value in (("model", args.model), ("thought_level", args.effort), ("mode", "accept-edits")):
        await client.request("session/set_config_option", dict(sessionId=session_id, configId=config_id, value=value))
    prompt = asyncio.create_task(client.request(
        "session/prompt", dict(sessionId=session_id, prompt=[dict(type="text", text=instruction)]),
        timeout=args.timeout + 60))
    chunks = []
    try:
        while not (prompt.done() and client.notifications.empty()):
            try:
                message = await client.next_notification(timeout=0.2)
            except TimeoutError:
                continue
            events.write(json.dumps(message, ensure_ascii=False) + "\n")
            events.flush()
            params = message.get("params", {})
            if message.get("method") != "session/update" or params.get("sessionId") != session_id:
                continue
            update = params.get("update", {})
            content = update.get("content", {})
            if update.get("sessionUpdate") == "tool_call":
                state["tool_calls"] += 1
                chunks = []
            elif (update.get("sessionUpdate") == "agent_message_chunk" and content.get("type") == "text"
                  and isinstance(content.get("text"), str)):
                chunks.append(content["text"])
        result = prompt.result()
    finally:
        if not prompt.done():
            prompt.cancel()
            await asyncio.gather(prompt, return_exceptions=True)
    line = json.dumps(dict(jsonrpc="2.0", id=0, result=result), ensure_ascii=False)
    events.write(line + "\n")
    state["usage"] = _collect_call_usage("Antigravity", [line], {})
    state["text"] = "".join(chunks).strip()
    if result.get("stopReason") != "end_turn":
        state["error"] = f"Antigravity ACP 턴이 완료되지 않았습니다 (stopReason={result.get('stopReason')})."


async def run(command, args, instruction, events):
    state = dict(text="", error="", tool_calls=0, usage={}, conversation_id=None, timed_out=False)
    client = CodexAppServerClient(command, cwd=args.cwd)
    try:
        async with asyncio.timeout(args.timeout):
            await _prompt(client, args, instruction, events, state)
    except CodexAppServerTimeout as exc:
        state["error"] = str(exc)
    except TimeoutError:
        state["timed_out"] = True
    except (OSError, RuntimeError, ValueError, KeyError, AttributeError) as exc:
        state["error"] = str(exc)
    finally:
        await client.close()
    state["stderr"] = client.stderr_tail.decode("utf-8", errors="replace")
    state["returncode"] = client.process.returncode if client.process is not None else None
    return state


def main(argv=None):
    parser = argparse.ArgumentParser(description="agy 위임을 ACP로 실행한다")
    parser.add_argument("--instruction", required=True, type=Path, help="위임 지시문 파일(UTF-8)")
    parser.add_argument("--cwd", required=True, type=Path, help="agy 작업 폴더")
    parser.add_argument("--add-dir", action="append", default=[], help="읽거나 고칠 경로(반복 가능)")
    parser.add_argument("--timeout", type=int, default=2400, help="전체 실행 제한 초")
    parser.add_argument("--out", required=True, type=Path, help="최종 답 텍스트 파일")
    parser.add_argument("--events", required=True, type=Path, help="ACP 알림 원본 파일(stderr는 같은 이름 + .stderr)")
    parser.add_argument("--agy", help="agy 실행 파일(기본: PATH의 agy)")
    parser.add_argument("--task", default="-")
    parser.add_argument("--delegator", default="-")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="실행 모델 (기본: gemini-4-hydrogen-high)")
    parser.add_argument("--effort", default=DEFAULT_EFFORT, help="사고 강도 (기본: high)")
    args = parser.parse_args(argv)

    try:
        if args.timeout <= 0:
            raise ValueError("timeout must be positive")
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    agy = args.agy or shutil.which("agy")
    if not agy:
        print("agy executable not found", file=sys.stderr)
        return 2
    instruction = args.instruction.read_text(encoding="utf-8")

    started_at = utc_now()
    try:
        args.out.unlink(missing_ok=True)
        with args.events.open("w", encoding="utf-8", errors="replace", newline="") as events:
            state = asyncio.run(run(build_command(agy, args.add_dir), args, instruction, events))
    except OSError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    ended_at = utc_now()
    stderr = "\n".join(filter(None, [state["stderr"], state["error"]]))
    returncode = None if state["timed_out"] else state["returncode"]
    ok = not state["timed_out"] and not state["error"] and bool(state["text"])
    result = "중단" if state["timed_out"] else "완료" if ok else "실패"
    record_model = args.model.removesuffix("-high") if args.model.endswith("-high") else args.model
    try:
        Path(str(args.events) + ".stderr").write_text(stderr, encoding="utf-8", errors="replace", newline="")
        args.out.write_text(state["text"], encoding="utf-8", errors="replace", newline="")
        record = save_record(args=args, cli="agy", model=record_model, effort=args.effort,
                             started_at=started_at, ended_at=ended_at, exit_code=returncode,
                             result=result, usage=state["usage"], tool_calls=state["tool_calls"])
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    conversation_deleted = False
    if state["conversation_id"]:
        warning = delete_conversation(state["conversation_id"])
        conversation_deleted = not warning
        if warning:
            print(" ".join(warning.splitlines()), file=sys.stderr)
    print(json.dumps(dict(ok=ok, returncode=returncode, result=result, response_chars=len(state["text"]),
                          usage=state["usage"], tool_calls=state["tool_calls"], record=record,
                          conversation_deleted=conversation_deleted), ensure_ascii=True))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
