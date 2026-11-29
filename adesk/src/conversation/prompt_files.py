from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import re

from ..plan.plan_format import prompt_keys


PROMPT_DIR = Path(__file__).resolve().parents[2] / "data" / "prompts"
PROMPT_FILES = frozenset({
    "1_discussion.md", "2_chat.md", "3_task.md", "4_step.md", "5_relay.md", "6_applicant.md",
    "7_judge.md", "8_delegate.md", "work_guide.md",
})
PLACEHOLDER_NAMES = frozenset({
    "project_root", "room_id", "board_path", "map_path", "work_root", "chat_path",
    "plan_path", "step", "resume_rule", "redo_rule", "guides", "desk_memory", "step_start", "step_resume", "git_summary", 'value_0', 'value_1', 'value_2', 'value_3',
    "artifact_preview", "paths", "action", "plan_format", "map_format", "agent_id", "user", "guide",
    "delegator", "executor", "task_id", "item_id", "files", "parallel_files", "task_name", "context_cap",
    "reply_language", "address",
}) | frozenset(prompt_keys("ko"))
_PLACEHOLDER = re.compile(r"\{(" + "|".join(sorted(PLACEHOLDER_NAMES)) + r")\}")
_SECTION_NAME = re.compile(r"[a-z0-9_]+")
_SECTION_HEAD = re.compile(r"## ([a-z0-9_]+)[ \t]*")


@lru_cache(maxsize=None)
def read_prompt(name: str) -> str:
    if name not in PROMPT_FILES:
        raise ValueError(f"잘못된 안내 파일 이름입니다: {name}")
    return (PROMPT_DIR / name).read_text(encoding="utf-8", errors="replace")


@lru_cache(maxsize=None)
def prompt_sections(name: str) -> dict[str, str]:
    sections: dict[str, list[str]] = {}
    current = None
    for line in read_prompt(name).split("\n"):
        head = _SECTION_HEAD.fullmatch(line)
        if head:
            if head[1] in sections:
                raise ValueError(f"안내 절이 두 번 있습니다: {name} {head[1]}")
            current = sections[head[1]] = []
        elif current is not None:
            current.append(line)
    return {section: "\n".join(lines).strip("\n") for section, lines in sections.items()}


def read_section(name: str, section: str) -> str:
    if not isinstance(section, str) or not _SECTION_NAME.fullmatch(section):
        raise ValueError(f"잘못된 안내 절 이름입니다: {section}")
    sections = prompt_sections(name)
    if section not in sections:
        raise ValueError(f"없는 안내 절입니다: {name} {section}")
    return sections[section]


def render_prompt(name: str, section: str, **values: object) -> str:
    unknown = values.keys() - PLACEHOLDER_NAMES
    if unknown:
        raise ValueError(f"알 수 없는 안내 자리표시입니다: {', '.join(sorted(unknown))}")
    return _PLACEHOLDER.sub(
        lambda match: str(values[match[1]]) if match[1] in values else match[0],
        read_section(name, section),
    )


def plan_key_values(settings) -> dict[str, str]:
    from ..storage.store_settings import ui_language
    return prompt_keys(ui_language(settings))
