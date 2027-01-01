from __future__ import annotations

import json

from ..conversation.basics import all_messages, find_message
from ..conversation.prompt_files import render_prompt
from ..message_rules import plan_check_result
from . import document as plan_document, lifecycle as plan_lifecycle, resume as plan_resume

PROTECTED_SECTIONS = ("changes", "expected_outcome", "acceptance", "constraints", "decisions")


def snapshot_from_document(document):
    sections = document.get("sections") or {}
    steps = tuple(
        (
            str(step.get("number") or ""),
            str(step.get("title") or "").strip(),
            str(step.get("acceptance") or "").strip(),
            str(step.get("difficulty") or "").strip(),
            tuple(sorted(str(item) for item in (step.get("depends_on") or ()))),
        )
        for step in (document.get("steps") or ())
    )
    return {
        "title": str(document.get("title") or "").strip(),
        "sections": {name: str(sections.get(name) or "").strip() for name in PROTECTED_SECTIONS},
        "steps": steps,
    }


def snapshot_plan(proposal):
    return snapshot_from_document(plan_document.load(proposal))


def compare_plan_snapshots(before, after):
    changed = []
    if before["title"] != after["title"]:
        changed.append("title")
    for name in PROTECTED_SECTIONS:
        if before["sections"][name] != after["sections"][name]:
            changed.append(name)
    if before["steps"] != after["steps"]:
        changed.append("steps")
    return changed


def verify_checked_plan(proposal, baseline):
    try:
        current = snapshot_plan(proposal)
    except (OSError, ValueError) as err:
        return [], str(err) or type(err).__name__
    return compare_plan_snapshots(baseline, current), None


def completion_summary(state, after):
    if not isinstance(after, dict):
        return ""
    lifecycle = after.get("plan_lifecycle") or {}
    report = find_message(state, lifecycle.get("accepted_message_id")) or plan_resume.last_plan_report(state, after["id"])
    if report is None:
        return ""
    relay_messages = [
        message for message in all_messages(state)
        if message.get("purpose") == "task_relay"
        and message.get("task_report_id") == report.get("id")
        and isinstance(message.get("text"), str)
        and message["text"].strip()
    ]
    if relay_messages:
        return relay_messages[-1]["text"].strip()
    return str(report.get("summary") or report.get("text") or "").strip()


def previous_plan_changes(state, after):
    if not isinstance(after, dict):
        return [], []
    approval_id = after.get("approval_id")
    commits = []
    seen_commits = set()
    files = []
    seen_files = set()
    for message in all_messages(state):
        if message.get("proposal_id") != after.get("id"):
            continue
        result = message.get("plan_result") or {}
        if not result:
            continue
        if approval_id and plan_lifecycle.result_approval(result) != approval_id:
            continue
        evidence = message.get("evidence") or {}
        commit = evidence.get("commit")
        steps = [str(step) for step in (result.get("steps") or ()) if step is not None]
        if isinstance(commit, str) and commit.strip():
            label = f"단계 {','.join(steps)}: {commit.strip()}" if steps else commit.strip()
            if label not in seen_commits:
                seen_commits.add(label)
                commits.append(label)
        for key in ("committed_files", "changed_files"):
            for path in (evidence.get(key) or ()):
                if isinstance(path, str) and path.strip() and path not in seen_files:
                    seen_files.add(path)
                    files.append(path)
    return commits, files


def build_check_prompt(state, proposal, after, *, interrupted_previous=False):
    approval_input = ((proposal or {}).get("queue") or {}).get("approval_input") or {}
    fallbacks = plan_document.queued_fallbacks(proposal, approval_input.get("plan_selections"))
    commits, changed_files = previous_plan_changes(state, after)
    prev_title = plan_document.title_or_path(after) if isinstance(after, dict) else ""
    summary = completion_summary(state, after)
    lines = [
        f"- 앞 계획 제목: {prev_title or '없음'}",
        f"- 완료 요약 원문:\n{summary or '없음'}",
        f"- 단계별 커밋: {', '.join(commits) if commits else '없음'}",
        f"- 바뀐 파일 목록: {', '.join(changed_files) if changed_files else '없음'}",
        f"- 계획서에 답이 없는 결정에만 적용할 예약 답: {json.dumps(fallbacks, ensure_ascii=False)}",
        f"- 승인 메모: {approval_input.get('approval_note') or '없음'}",
    ]
    interrupted_note = (
        "- 주의: 앞선 점검 AI가 한도 소진으로 도중에 멈췄다. 계획서에 이미 고친 내용이 있으면 유지하고 이어서 점검한다."
        if interrupted_previous else ""
    )
    return render_prompt(
        "2_chat.md",
        "plan_queue_check",
        plan_path=proposal.get("plan_path", ""),
        value_0="\n".join(lines),
        value_1=interrupted_note,
    )


def extract_check_result(message):
    if not isinstance(message, dict):
        return None
    for marker in message.get("markers") or ():
        if isinstance(marker, dict) and marker.get("name") == "계획점검":
            return plan_check_result(marker.get("value"))
    return None
