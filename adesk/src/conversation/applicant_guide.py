from __future__ import annotations

from .prompt_files import plan_key_values, read_section, render_prompt
from .prompt_items import GUIDE_DIR

APPLICANT_FILE = "6_applicant.md"
MAP_AUDIT_GUIDE = GUIDE_DIR / "map-audit.md"


FINISHED_STEP_REDO_RULE = read_section(APPLICANT_FILE, "redo")


def wave_steps(numbers) -> str:
    return render_prompt(APPLICANT_FILE, "wave_steps", step="·".join(str(number) for number in numbers))


def task_resume_rule(settings=None) -> str:
    return render_prompt(APPLICANT_FILE, "resume", **plan_key_values(settings))


def applicant_sections(settings, *sections):
    values = dict(plan_key_values(settings), value_0=MAP_AUDIT_GUIDE,
                  resume_rule=task_resume_rule(settings), redo_rule=FINISHED_STEP_REDO_RULE)
    return "\n".join(render_prompt(APPLICANT_FILE, section, **values) for section in sections)
