# -*- coding: utf-8 -*-
from __future__ import annotations

from ..texts import server_text
import re
from pathlib import Path
from datetime import datetime, timezone

from ..fileio import atomic_text, is_link, resolve_in_root
from ..storage.store_settings import setting_value, ui_language
from .plan_format import KEYS, key, key_language

GOAL_SOURCES = ("changes", "expected_outcome")
AI_SECTIONS = ("진행 상태", "주의", "참조")

_SUBHEADING = re.compile(r"^###(?!#)\s+(.+?)\s*$")


def board_relative(plan_path):
    if (not isinstance(plan_path, str) or not plan_path.startswith("adk/plans/")
            or "/" in plan_path[len("adk/plans/"):] or "\\" in plan_path
            or not plan_path.lower().endswith(".md")):
        raise ValueError(server_text(None, "plan_board_plan_path_invalid"))
    return "adk/chat/boards/" + plan_path[len("adk/plans/"):-3] + ".board.md"


def ai_relative(plan_path):
    return board_relative(plan_path)[:-len(".board.md")] + ".ai.md"


def board_path(root, plan_path):
    return _safe_path(root, board_relative(plan_path))


def ai_path(root, plan_path):
    return _safe_path(root, ai_relative(plan_path))


def _safe_path(root, relative):
    original = Path(root).absolute()
    if is_link(original):
        raise ValueError(server_text(None, "plan_board_link_changed"))
    return resolve_in_root(
        original,
        relative,
        link_error=server_text(None, "plan_board_link_changed"),
        outside_error=server_text(None, "plan_board_path_outside"),
    )


def _clean(text):
    return str(text or "").replace("\r\n", "\n").replace("\r", "\n").strip("\n")


def subsections(text):
    result, title, body = {}, None, []
    for line in _clean(text).splitlines():
        match = _SUBHEADING.match(line)
        if match:
            if title is not None:
                result[title] = _clean("\n".join(body))
            title, body = match.group(1), []
        elif title is not None:
            body.append(line)
    if title is not None:
        result[title] = _clean("\n".join(body))
    return result


def replace_subsection(text, title, body, *, first=False):
    text = str(text or "")
    lines = text.splitlines(keepends=True)
    block = f"### {title}\n{str(body or '').rstrip(chr(10))}"
    for index, line in enumerate(lines):
        match = _SUBHEADING.match(line.rstrip("\r\n"))
        if match and match.group(1) == title:
            end = index + 1
            while end < len(lines) and not _SUBHEADING.match(lines[end].rstrip("\r\n")):
                end += 1
            suffix = "".join(lines[end:])
            return "".join(lines[:index]) + block + ("\n\n" if suffix else "") + suffix
    if first:
        index = next((i for i, line in enumerate(lines) if _SUBHEADING.match(line.rstrip("\r\n"))), len(lines))
        prefix, suffix = "".join(lines[:index]), "".join(lines[index:])
        return prefix + ("\n" if prefix and not prefix.endswith("\n") else "") + block + ("\n\n" if suffix else "") + suffix
    return text + ("\n" if text.endswith("\n") else "\n\n" if text else "") + block


def ensure_sections(text, titles):
    result = _clean(text)
    for title in titles:
        if title not in subsections(result):
            result = replace_subsection(result, title, "")
    return result


def human_titles(language):
    return key("goal", language), key("current_work", language)


def human_language(text):
    for title in subsections(text):
        language = key_language("goal", title) or key_language("current_work", title)
        if language:
            return language
    return ui_language(None)


def _human_section(text, name):
    sections = subsections(text)
    return next((sections[word] for word in KEYS[name] if word in sections), None)


def current_work(text):
    return _human_section(text, "current_work")


def replace_current(text, body):
    return replace_subsection(text, human_titles(human_language(text))[1], body)


def current_line(language, number, title, label):
    return f"{key('step', language)} {number}. {title} · {label}"


def human_view(text):
    language = human_language(text)
    return dict(goal_text=_human_section(text, "goal") or "", current_text=current_work(text) or "",
                keys=dict(goal=key("goal", language), current_work=key("current_work", language), step=key("step", language)),
                section_titles=dict(human=list(human_titles(language)), ai=list(AI_SECTIONS)))


def write_atomic(path, text):
    atomic_text(path, text)


def load(root, plan_path):
    human_path, ai_file = board_path(root, plan_path), ai_path(root, plan_path)
    def read(path):
        try:
            return path.read_text(encoding="utf-8", errors="replace")
        except FileNotFoundError:
            return ""
    human, ai = read(human_path), read(ai_file)
    times = [path.stat().st_mtime for path in (human_path, ai_file) if path.is_file()]
    return dict(path=board_relative(plan_path), ai_path=ai_relative(plan_path),
                text=human + ("\n\n" + ai if ai else ""), human_text=human, ai_text=ai,
                confirmed_at=datetime.fromtimestamp(max(times), timezone.utc).isoformat() if times else None)


def write(root, plan_path, human_text=None, ai_text=None):
    human_path, ai_file = board_path(root, plan_path), ai_path(root, plan_path)
    for path, text in ((human_path, human_text), (ai_file, ai_text)):
        if text is not None:
            write_atomic(path, str(text))
    return load(root, plan_path)


def active_proposal(state, room_id):
    candidates = []
    for proposal in state.get("proposals", []):
        if (proposal.get("room_id") != room_id or proposal.get("deleted_at") is not None
                or not proposal.get("plan_path") or not proposal.get("approval_id")):
            continue
        lifecycle = (proposal.get("plan_lifecycle") or {}).get("state")
        if (lifecycle in ("completed", "discarded")
                or proposal.get("status") in ("pending", "rejected", "superseded")):
            continue
        if proposal.get("status") == "cancelled" and lifecycle != "question":
            continue
        candidates.append(proposal)
    return max(candidates, key=lambda item: (item.get("created_at") or "", item.get("id") or ""), default=None)


def load_for_room(root, state, room_id):
    proposal = active_proposal(state, room_id)
    preparation = (proposal or {}).get("board_preparation")
    if proposal and (not preparation or preparation.get("state") == "ready"):
        loaded = load(root, proposal["plan_path"])
        if loaded["text"]:
            return proposal, loaded
    return None, dict(path="", text="", human_text="", ai_text="", confirmed_at=None)


def board_relative_for_room(state, room_id):
    root = setting_value(state, "project_root")
    if root and room_id:
        try:
            _, loaded = load_for_room(root, state, room_id)
            return loaded["path"] if loaded["text"] else ""
        except (OSError, ValueError):
            return ""
    return ""


def refresh(root, proposal, *, human=None, ai=None, merge_human=True):
    loaded = load(root, proposal["plan_path"])
    if human is not None and merge_human:
        sections = subsections(human)
        if sections:
            merged = loaded["human_text"]
            for title, body in sections.items():
                merged = replace_subsection(merged, title, body)
            human = merged
    return write(root, proposal["plan_path"], human, ai)


def _first_paragraph(text):
    lines = []
    for line in _clean(text).splitlines():
        if not line.strip():
            if lines:
                break
            continue
        lines.append(line.rstrip())
    return "\n".join(lines)


def goal_text(document):
    sections = document.get("sections") or {}
    for name in GOAL_SOURCES:
        paragraph = _first_paragraph(sections.get(name, ""))
        if paragraph:
            return paragraph
    return str(document.get("title") or "").strip()


def initial_human(document, current, language):
    goal, work = human_titles(language)
    return f"### {goal}\n{goal_text(document)}\n\n### {work}\n{str(current or '').strip()}\n"


def board_language(root, plan_path):
    return human_language(load(root, plan_path)["human_text"])


def prepare(root, proposal, document, current):
    loaded = load(root, proposal["plan_path"])
    ai_text = None if loaded["text"] else ensure_sections("", AI_SECTIONS)
    language = human_language(loaded["human_text"])
    return write(root, proposal["plan_path"], initial_human(document, current, language), ai_text)


def remove(root, plan_path):
    paths = (board_path(root, plan_path), ai_path(root, plan_path))
    removed = False
    for path in paths:
        try:
            path.unlink()
            removed = True
        except FileNotFoundError:
            pass
    return board_relative(plan_path) if removed else None
