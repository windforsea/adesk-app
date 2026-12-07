from __future__ import annotations

from ..project import project_map
from .prompt_files import plan_key_values, read_section, render_prompt

APPLICANT_FILE = "6_applicant.md"


def _completion_prompt(settings) -> str:
    return render_prompt(APPLICANT_FILE, "completion",
                         value_0=f"{project_map.MAP_ROW_RULE} {project_map.map_language_rule(settings)}")


FINISHED_STEP_REDO_RULE = read_section(APPLICANT_FILE, "redo")


def wave_relay_rule(numbers) -> str:
    return render_prompt(APPLICANT_FILE, "wave", step="·".join(str(number) for number in numbers))


def task_resume_rule(settings=None) -> str:
    return render_prompt(APPLICANT_FILE, "resume", **plan_key_values(settings))


def applicant_usage_set(*, work_root=None, settings=None):
    if work_root:
        return ""
    keys = plan_key_values(settings)
    parts = [read_section(APPLICANT_FILE, "main"), render_prompt(APPLICANT_FILE, "control", **keys),
             render_prompt(APPLICANT_FILE, "state", resume_rule=task_resume_rule(settings), redo_rule=FINISHED_STEP_REDO_RULE)]
    for title, name in (
        ("완료·반려·커밋 반려·질문 대기 중계에 공통 적용:", "sources"),
        ("완료 중계 호출에 적용:", "completion"),
        ("반려 중계 호출에 적용:", "rejected"),
        ("커밋 반려 중계 호출에 적용:", "commit"),
        ("반려 중계와 커밋 반려 중계에 공통 적용:", "rejection"),
        ("질문 대기 중계 호출에 적용:", "question"),
        ("완료·반려·커밋 반려·질문 대기 중계에 공통 적용:", "board"),
        ("사용자 수락 중계 호출에 적용:", "user_accept"),
    ):
        text = _completion_prompt(settings) if name == "completion" else render_prompt(APPLICANT_FILE, name, **keys)
        parts.append(title + "\n" + text)
    return "\n\n".join(parts)
