# -*- coding: utf-8 -*-
from __future__ import annotations

import re
from typing import Dict, List, Optional

from .prompt_files import read_section
from .work_rules import work_guide


def discussion_stage_guide(stage: int, settings=None, resume: bool = False) -> str:
    if stage not in (1, 2, 3, 4) or resume and stage != 3:
        raise ValueError(f"알 수 없는 토의 단계입니다: {stage}")
    section = f"stage{stage}_resume" if resume else f"stage{stage}"
    return " ".join(filter(None, [read_section("1_discussion.md", section),
                                  work_guide(settings, f"discussion_stage{stage}")]))

_HEADING = re.compile(r"^#{1,3}\s")
_TARGET_HEADING = re.compile(r"^#{1,3}\s*대상\s*:\s*@?(.+?)\s*$")
_REVISION_HEADING = re.compile(r"^#{1,3}\s*보강안\s*:?\s*$")
_DISPOSITION_HEADING = re.compile(r"^#{1,3}\s*지적 처리\s*:?\s*$")


def split_target_sections(text: str, participants: List[str]) -> tuple[Dict[str, str], str, bool]:
    sections: Dict[str, List[str]] = {}
    unclassified: List[str] = []
    current = unclassified
    found = False
    for line in (text or "").splitlines():
        stripped = line.strip()
        match = _TARGET_HEADING.match(stripped)
        if match:
            found = True
            name = match.group(1).strip()
            if name in participants:
                current = sections.setdefault(name, [])
                continue
            current = unclassified
        elif _HEADING.match(stripped):
            current = unclassified
        current.append(line)
    return ({name: "\n".join(body).strip() for name, body in sections.items()},
            "\n".join(unclassified).strip(), found)


def extract_revision(text: str) -> Optional[str]:
    return _extract_section(text, _REVISION_HEADING)


def extract_disputed_lines(text: str) -> Optional[List[str]]:
    section = _extract_section(text, _DISPOSITION_HEADING)
    if section is None:
        return None
    return [line for line in section.splitlines() if "보류" in line or "반박" in line]


def _extract_section(text: str, heading: re.Pattern) -> Optional[str]:
    body: List[str] = []
    collecting = False
    for line in (text or "").splitlines():
        stripped = line.strip()
        if heading.match(stripped):
            collecting = True
            continue
        if collecting and _HEADING.match(stripped):
            break
        if collecting:
            body.append(line)
    revision = "\n".join(body).strip()
    return revision or None
