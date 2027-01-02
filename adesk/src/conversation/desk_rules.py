from __future__ import annotations

from pathlib import Path

from .prompt_files import render_prompt

RULES_FILE = "rules.md"
RULES_LIMIT = 40000


def rules_path(data_dir):
    return Path(data_dir).absolute() / RULES_FILE


def read_rules(data_dir):
    try:
        return rules_path(data_dir).read_text(encoding="utf-8-sig", errors="replace")
    except FileNotFoundError:
        return ""


def rules_status(data_dir):
    return {"ok": True, "limit": RULES_LIMIT, "truncated": len(read_rules(data_dir).strip()) > RULES_LIMIT}


def _full_text(data_dir, rules, prompt_file="2_chat.md"):
    if len(rules) > RULES_LIMIT:
        note = render_prompt("2_chat.md", "common_rules_truncated", value_0=rules_path(data_dir))
        rules = rules[:RULES_LIMIT] + "\n" + note
    return render_prompt(prompt_file, "common_rules", value_0=rules)


def rules_text_block(data_dir, prompt_file="2_chat.md"):
    try:
        rules = read_rules(data_dir).strip()
    except OSError:
        return ""
    return _full_text(data_dir, rules, prompt_file) if rules else ""


def registration_block(data_dir, skills_dir=None, has_project=True):
    places = [("registration_all_rules", rules_path(data_dir))]
    if skills_dir is not None:
        places.append(("registration_all_skills", skills_dir))
    if has_project:
        places.append(("registration_project_rules", ""))
        if skills_dir is not None:
            places.append(("registration_project_skills", ""))
    lines = [render_prompt("2_chat.md", section, value_0=value) for section, value in places]
    return render_prompt("2_chat.md", "registration", value_0="\n".join(lines))


def common_rules_block(data_dir):
    try:
        rules = read_rules(data_dir).strip()
    except OSError:
        return ""
    return _full_text(data_dir, rules) if rules else render_prompt("2_chat.md", "common_rules_none")


def rules_block(data_dir, skills_dir=None, has_project=True):
    body = common_rules_block(data_dir)
    return body + "\n" + registration_block(data_dir, skills_dir, has_project) if body else ""
