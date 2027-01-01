#!/usr/bin/env python3
from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from adesk.src.conversation.message_search import created_time  # noqa: E402
from adesk.src.storage.chat_find import DEFAULT_LIMIT, MAX_LIMIT, find  # noqa: E402


def _day(value):
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError("날짜는 YYYY-MM-DD 형식으로 주세요.") from None


def _limit(value):
    number = int(value)
    if not 1 <= number <= MAX_LIMIT:
        raise argparse.ArgumentTypeError(f"--limit은 1~{MAX_LIMIT} 사이여야 합니다.")
    return number


def parser():
    result = argparse.ArgumentParser(description="ADesk 방 대화 기록에서 낱말이나 메시지 ID의 위치를 찾습니다(읽기 전용).")
    result.add_argument("room", help="방 기록 폴더(chat.md가 있는 폴더)")
    result.add_argument("words", nargs="*", help="찾을 내용(문장이나 낱말). 큰따옴표로 묶으면 필수 구절로 찾습니다.")
    result.add_argument("--limit", type=_limit, default=DEFAULT_LIMIT, help=f"보일 결과 수(기본 {DEFAULT_LIMIT}, 최대 {MAX_LIMIT})")
    result.add_argument("--rooms", choices=("current", "all"), default="current", help="current: 이 방만(기본), all: 프로젝트의 모든 방")
    result.add_argument("--id", nargs="+", action="extend", default=[], dest="ids", help="메시지 ID로 위치 찾기(여러 개나 여러 번 가능)")
    result.add_argument("--after", type=_day, help="이 날짜(YYYY-MM-DD, 포함) 이후 메시지만")
    result.add_argument("--before", type=_day, help="이 날짜(YYYY-MM-DD, 포함) 이전 메시지만")
    result.add_argument("--sender", help="보낸 이 이름의 일부")
    return result


def _when(entry):
    created = created_time(entry)
    if created == created_time({}):
        return "시각 미상"
    return created.astimezone().strftime("%Y-%m-%d %H:%M")


def _room(entry):
    return f"{entry['room_id']} {entry['title']}".strip() if entry["title"] else entry["room_id"]


def _skipped(result):
    parts = []
    if result["files_skipped"]:
        parts.append(f"읽지 못한 파일 {result['files_skipped']}개")
    if result["uncertain"]:
        parts.append(f"확인할 수 없는 기록 {result['uncertain']}개")
    if result["rooms_skipped"]:
        parts.append(f"열 수 없는 방 {result['rooms_skipped']}개")
    return f" · 건너뜀: {', '.join(parts)}(빠진 결과가 있을 수 있음)" if parts else ""


def render(result, label, seconds):
    if result["scope"] == "all":
        scope = f"모든 방 {result['rooms']}개"
    else:
        scope = "이 방"
    lines = [f"찾기: {label} · 범위: {scope} · 훑은 파일 {result['files_read']}개, 메시지 {result['messages']}개 · "
             f"일치 {result['total']}개 · 보인 결과 {len(result['results'])}개 · {seconds:.2f}초{_skipped(result)}",
             f"기준 폴더: {result['base']}"]
    if result["note"]:
        lines.append(result["note"])
    if result.get("missing_terms"):
        lines.append("기록에 없는 낱말: " + ", ".join(result["missing_terms"]))
    if result.get("other_rooms_count"):
        lines.append(f"다른 방에는 그 낱말이 든 글이 {result['other_rooms_count']}개 있습니다. --rooms all로 찾으세요.")
    for number, entry in enumerate(result["results"], 1):
        score = f" · 점수 {entry['score']:.2f}" if entry["score"] is not None else ""
        lines.append(f"{number}. {_when(entry)} · {entry['sender'] or '보낸 이 미상'} · {_room(entry)} · "
                     f"{entry['file']} {entry['start']}-{entry['end']} · id {entry['id']}{score}")
        if entry["excerpt"]:
            lines.append(f"   {entry['excerpt']}")
        prev = entry.get("previous")
        if prev:
            where = f"{prev['start']}-{prev['end']}" if prev["file"] == entry["file"] else f"{prev['file']} {prev['start']}-{prev['end']}"
            lines.append(f"   앞 질문({where}): {prev['text']}")
    if result.get("missing"):
        lines.append("찾지 못한 ID: " + ", ".join(result["missing"]) + " (삭제했거나 다른 방의 메시지일 수 있습니다. --rooms all로 넓혀 보세요.)")
    if not result["total"] and "terms" in result:
        lines.append("일치하는 메시지가 없습니다. 다른 표현(한국어·영어, 줄임말, 낱말 일부)으로 다시 찾아 보세요.")
    elif result["total"] > len(result["results"]):
        lines.append("결과가 더 있습니다. 낱말을 더하거나 --after·--before(날짜), --sender(보낸 이)로 좁히세요.")
    return "\n".join(lines)


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = parser().parse_args(argv)
    folder = Path(args.room)
    if not folder.is_dir():
        print(f"방 기록 폴더가 없습니다: {folder}")
        return 2
    if not args.ids and not " ".join(args.words).strip():
        print("찾을 낱말이나 --id를 주세요.")
        return 2
    started = time.perf_counter()
    result = find(folder, " ".join(args.words), ids=args.ids, rooms=args.rooms, after=args.after,
                  before=args.before, sender=args.sender, limit=args.limit)
    label = "ID " + ", ".join(args.ids) if args.ids else " ".join(args.words)
    print(render(result, label, time.perf_counter() - started))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
