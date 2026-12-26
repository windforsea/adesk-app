from pathlib import Path
import re


TEXT_FILE_CHARS = 50_000
TEXT_TOTAL_CHARS = 100_000


def prompt_section(attachments, agent_id, missing=(), overflow=()):
    if not attachments and not missing and not overflow:
        return ""
    lines = ["[첨부 파일]"]
    remaining = TEXT_TOTAL_CHARS
    codex = agent_id.startswith("Codex")
    has_file = truncated = False
    for index, item in enumerate(attachments, 1):
        name, path = item["name"], Path(item["path"])
        size = f"{item['size'] / 1024:.1f}KB"
        if item["kind"] == "image":
            location = "함께 전달됨" if codex else f"경로: {path}"
            lines.append(f"{index}. 이미지 {name} ({item['mime']}, {size}) — {location}")
        elif item["kind"] == "file":
            lines.append(f"{index}. 파일 {name} ({item['mime']}, {size}) — 경로: {path}")
            has_file = True
        else:
            text = path.read_text(encoding="utf-8", errors="replace")
            cap = min(TEXT_FILE_CHARS, remaining)
            content = re.sub(r"(?m)^>>>", "> > >", text[:cap])
            remaining -= min(len(text), cap)
            cut = len(text) > cap
            if cut:
                truncated = True
                content += f"\n(이하 생략, 전체 {len(text)}자)"
            location = "" if codex and not cut else f" — 경로: {path}"
            lines.append(f"{index}. 텍스트 {name} ({size}){location} — 내용:\n<<<{name}\n{content}\n>>>")
    if has_file:
        lines.append("경로의 파일을 도구로 열어 읽는다. 읽지 못하면 못 읽었다고 답한다.")
    if truncated:
        lines.append("이하 생략된 텍스트는 경로의 파일을 도구로 열어 나머지를 읽는다. 읽지 못하면 못 읽었다고 답한다.")
    if missing:
        lines.append("체크 인용 첨부 중 원본 없음: " + ", ".join(missing))
    if overflow:
        lines.append("체크 인용 첨부 중 개수 초과로 넘기지 않음: " + ", ".join(overflow))
    return "\n".join(lines)
