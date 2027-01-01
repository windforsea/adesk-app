from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time
import uuid


def _stdin():
    if sys.stdin.isatty():
        raise ValueError("보낼 본문을 입력하세요.")
    raw = sys.stdin.buffer.read()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp949")


def _arguments():
    parser = argparse.ArgumentParser(description="이 컴퓨터의 다른 방에 AI 메시지를 보냅니다.")
    parser.add_argument("folder", type=Path, help="이번 호출의 요청 폴더")
    parser.add_argument("action", choices=("list", "active", "search", "send"))
    parser.add_argument("values", nargs="*", help="검색어 또는 대상 ID와 본문. 본문을 생략하면 표준 입력을 읽습니다.")
    parser.add_argument("--ai", type=str.lower, help="받는 AI 이름")
    args = parser.parse_intermixed_args()
    action, values = args.action, args.values
    data = dict(kind="ai_message", action=action)
    if args.ai:
        if action != "send":
            parser.error("--ai는 send에만 쓸 수 있습니다.")
        data["ai"] = args.ai
    if action == "send":
        if len(values) not in (1, 2):
            parser.error("대상 ID와 본문을 지정하세요.")
        data["target_id"] = values[0]
        data["text"] = values[1] if len(values) == 2 else _stdin()
    elif action == "search" and len(values) == 1:
        data["query"] = values[0]
    elif values or action == "search":
        parser.error("search에는 검색어 하나가 필요합니다. list와 active에는 추가 인자를 넣지 마세요.")
    return args.folder, data


def _exchange(folder, data):
    request_id = uuid.uuid4().hex
    draft = folder / f"{request_id}.tmp"
    response = folder.parent / "responses" / f"{request_id}.response.json"
    draft.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8", errors="replace")
    draft.replace(folder / f"{request_id}.json")
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if response.is_file():
            result = json.loads(response.read_text(encoding="utf-8", errors="replace"))
            if not isinstance(result, dict) or result.get("request_id") != request_id:
                raise ValueError("요청과 응답이 일치하지 않습니다.")
            return result
        time.sleep(0.1)
    raise TimeoutError("앱의 처리 결과를 확인하지 못했습니다. 다시 보내기 전에 방 기록을 확인하세요.")


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        result = _exchange(*_arguments())
        if not result.get("ok"):
            label = "실패" if result.get("status") == "failed" else "거절"
            print(label, result["error"], file=sys.stderr)
            return 1
        if result["status"] == "listed":
            print(json.dumps(dict(rooms=result["rooms"], errors=result["errors"]), ensure_ascii=False))
        else:
            print("보냄", result["delivery_id"], f'({result["round"]}회차)')
        return 0
    except (OSError, ValueError, KeyError) as err:
        print("실패", err, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
