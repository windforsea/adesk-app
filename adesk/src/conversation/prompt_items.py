from __future__ import annotations

from .prompt_files import PROMPT_DIR, plan_key_values, read_section, render_prompt

from ..git import host_commit
from ..project import project_map

CHAT_TITLE_RULE = read_section("2_chat.md", "title")
GUIDE_DIR = PROMPT_DIR.parent / "guides"
ARTIFACT_PREVIEW_RULE = render_prompt("2_chat.md", "artifact_preview", value_0=GUIDE_DIR / "artifact-preview.md")
OUTPUT_FOLDER_RULE = read_section("2_chat.md", "output_folder")


def protected_paths_rule() -> str:
    return render_prompt("3_task.md", "protected", paths=", ".join(host_commit.FIXED_PROTECTED))


TASK_GIT_RULE = read_section("3_task.md", "task_git_rule")
TASK_PROTECTED_RULE = protected_paths_rule()


def task_outside_files_rule(settings) -> str:
    return render_prompt("3_task.md", "outside_files", map_path=project_map.MAP_NAME, **plan_key_values(settings))


TASK_ASSERTION_REPORT_RULE = read_section("3_task.md", "task_assertion_report_rule")
APPROVAL_NOTE_PRIORITY_RULE = read_section("4_step.md", "approval_note_priority")
RETRY_INSTRUCTION_PRIORITY_RULE = read_section("4_step.md", "retry_priority")
TASK_TEST_GUIDE = render_prompt("3_task.md", "task_test_guide", value_0=GUIDE_DIR / "test-setup.md")
