import os

from .prompt_files import render_prompt

WORK_GUIDE_FILE = "work_guide.md"
OS_ONLY_SECTIONS = {"windows": "nt"}


def delegation_guide_enabled(settings) -> bool:
    return not isinstance(settings, dict) or settings.get("desk_delegation_guide") is not False


def work_guide(settings, section, *, os_name=None, **values) -> str:
    if not delegation_guide_enabled(settings):
        return ""
    required = OS_ONLY_SECTIONS.get(section)
    if required and (os.name if os_name is None else os_name) != required:
        return ""
    return render_prompt(WORK_GUIDE_FILE, section, **values)


def work_rules_block(settings, *, style=False) -> str:
    sections = ["common", *(["style"] if style else []), "windows"]
    return "\n".join(filter(None, (work_guide(settings, section) for section in sections)))
