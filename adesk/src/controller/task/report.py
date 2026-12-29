# -*- coding: utf-8 -*-
from __future__ import annotations

from ...texts import server_text
from ...storage.store_settings import get_settings
import hashlib
from pathlib import Path

from ...conversation.basics import all_messages, all_requests
from ...conversation.prompt_files import read_section, render_prompt
from ...git import host_commit, host_staging
from ...identity import PROCESS_SCOPE_KINDS
from ...plan import board_files as plan_board_files, files as plan_files
from ...plan.proposals_state import all_proposals
from ...message_rules import is_request_answer
from ...task.report_rules import parse_task_report
from ...task.validation import normalize_report

BEFORE_QUESTION = "질문 전 이 단계가 고친 파일"


def task_scope_ended(result):
    scope = result.get("scope_evidence", {})
    return (result.get("process_ended") is True and scope.get("kind") in PROCESS_SCOPE_KINDS
            and scope.get("assigned_before_resume") is True and scope.get("active_processes") == 0
            and scope.get("root_ended") is True)


def reported_paths(root, details):
    base = Path(root).resolve()
    paths = []
    for item in (details or {}).get("files") or []:
        text = str(item.get("path") or "").strip().replace("\\", "/")
        if not text:
            continue
        target = (base / text).resolve()
        if target.is_relative_to(base) and target != base:
            relative = target.relative_to(base).as_posix()
            if relative not in paths:
                paths.append(relative)
    return paths


def _reported_attempt(root, state, request, details=None):
    files = []
    if request.get("retry_mode") == "answer":
        previous = next((r for r in all_requests(state) if r.get("run_id") == request.get("retry_of")
                         and r.get("kind") == "task" and r.get("id") != request.get("id")), None)
        if previous is not None:
            files = _reported_attempt(root, state, previous)
    if details is None:
        report = next((m for m in all_messages(state) if is_request_answer(m, request.get("id"))), None)
        details = (report or {}).get("details")
    return list(dict.fromkeys(files + reported_paths(root, details)))


def _changed_paths(root, state, scope, before, after):
    owned = plan_files.owned_paths(root, all_proposals(state)) if scope is None else []
    changed = sorted(path for path in set(before) | set(after)
                     if before.get(path) != after.get(path) and path not in owned)
    return [path for path in changed if not host_commit.protected_path(root, path)
            and not host_commit.excluded_path(root, path, scope)]


def _shared_snapshot(root, scope, shared):
    if "base" not in shared:
        shared["base"] = host_commit.snapshot(root, hash_files=False)
        shared["hashes"] = {}
    base = shared["base"]
    if base is None:
        return None
    scoped = (host_commit.scoped_snapshot(root, base, scope) if scope
              else dict(base, changes=dict(base["changes"])))
    return host_commit.fill_hashes(root, scoped, shared["hashes"])


def _attempt_snapshots(root, state, request, scope, details, *, staged=False, shared=None):
    baseline = request.get("git_baseline")
    scope = scope or (baseline or {}).get("scope")
    if baseline is not None:
        baseline = host_commit.scoped_snapshot(root, baseline, scope) if scope else baseline
        if staged:
            return {}, {path: True for path in host_staging.staged_files(root)}, baseline, scope
        current = (_shared_snapshot(root, scope, shared) if shared is not None
                   else host_commit.snapshot(root, **({"scope": scope} if scope else {})))
        if current is None:
            raise ValueError(server_text(get_settings(state), "task_resume_git_status_unavailable"))
        return baseline["changes"], current["changes"], baseline, scope
    return {}, {path: True for path in _reported_attempt(root, state, request, details)}, None, scope


def attempt_changes(root, state, request, scope=None, *, details=None, staged=False, shared=None):
    before, after, baseline, scope = _attempt_snapshots(root, state, request, scope, details, staged=staged, shared=shared)
    return _changed_paths(root, state, scope, before, after), baseline


def board_hash(text):
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()[:16]


def question_marks(root, request, plan_path):
    marks = dict(board_hash=board_hash(plan_board_files.load(root, plan_path)["ai_text"])) if plan_path else {}
    return marks


def board_unchanged(answer, current_board):
    saved = (answer or {}).get("board_hash")
    return saved is not None and saved == board_hash((current_board or {}).get("ai_text", ""))


def _change_lines(root, state, request, scope):
    before, after, baseline, scope = _attempt_snapshots(root, state, request, scope, None, staged=True)
    changed = _changed_paths(root, state, scope, before, after)
    lines = []
    if changed:
        label = BEFORE_QUESTION if baseline is None else "현재 스테이징한 파일"
        lines.append(label + ": " + ", ".join(changed))
    return lines, changed, baseline


def _format_answer_context(root, answer, change_lines, changed, baseline, *, with_diff=False, diff=None):
    lines = [read_section("4_step.md", "answer_resume")]
    if with_diff:
        lines.append("이전 질문:\n" + "\n".join(answer["questions"]))
    if answer.get("plan_revision"):
        lines.append(render_prompt("4_step.md", "answer_plan_changed", value_0=", ".join(answer["plan_revision"])))
    if answer.get("text"):
        lines.append(("중계자 판단:\n" if answer.get("source") == "applicant" else "") + answer["text"])
    lines.extend(change_lines)
    if with_diff or answer["kind"] in ("stopped", "rejected"):
        body = host_commit.resume_diff(root, changed, baseline) if diff is None else diff
        lines.append("지금까지의 diff:\n" + body)
    return "\n".join(lines) + "\n"


def task_answer_contexts(root, state, request, *, scope=None):
    change_lines, changed, baseline = _change_lines(root, state, request, scope)
    diff = host_commit.resume_diff(root, changed, baseline)
    answer = request["task_answer"]
    return (_format_answer_context(root, answer, change_lines, changed, baseline, with_diff=False, diff=diff),
            _format_answer_context(root, answer, change_lines, changed, baseline, with_diff=True, diff=diff))


def task_answer_context(root, state, request, *, with_diff=False, scope=None):
    change_lines, changed, baseline = _change_lines(root, state, request, scope)
    return _format_answer_context(root, request["task_answer"], change_lines, changed, baseline, with_diff=with_diff)


def read_task_report(raw, context=None):
    report, errors = parse_task_report(raw, dict(context or {}, allow_commit_fallback=True))
    return normalize_report(report or {}), errors
