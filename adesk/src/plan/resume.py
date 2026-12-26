from __future__ import annotations

from copy import deepcopy

from ..texts import server_text
from ..conversation import request_states
from ..conversation.basics import all_messages, all_requests
from ..task.assertion_changes import JUDGE_MESSAGES
from ..project.room_recipient import room_toggle
from ..project.rooms_state import find_room
from ..storage.store_settings import get_settings
from . import document as plan_document, lifecycle as plan_lifecycle
from .applicant import is_applicant_call

AUTO_RESUME_LIMIT = 3


def latest_report(state, proposal):
    return next((m for m in reversed(all_messages(state))
                 if m.get("proposal_id") == proposal["id"] and m.get("run_id") == proposal.get("run_id")
                 and m.get("plan_result")), {})


def _latest_reports(state):
    return {(m.get("proposal_id"), m.get("run_id")): m for m in all_messages(state) if m.get("plan_result")}


def _report_for(state, proposal, reports):
    if reports is None:
        return latest_report(state, proposal)
    return reports.get((proposal["id"], proposal.get("run_id")), {})


def unreported_request(state, proposal):
    if proposal.get("status") != "interrupted" or not proposal.get("plan_progress"):
        return None
    return next((r for r in reversed(all_requests(state)) if r.get("kind") == "task"
                 and r.get("run_id") == proposal.get("run_id") and r.get("status") not in request_states.ACTIVE), None)


def stopped_kind(state, proposal, *, reports=None):
    if (proposal.get("status") == "superseded"
            or proposal.get("plan_lifecycle", {}).get("state") in plan_lifecycle.CLOSED):
        return None
    if plan_lifecycle.waiting_question(proposal):
        return "question"
    boundary = proposal.get("step_boundary") or {}
    if boundary.get("state") == "waiting" and boundary.get("blocked_reason"):
        return "boundary"
    report = _report_for(state, proposal, reports)
    if boundary.get("state") == "held" or report.get("relay_final_hold"):
        return "held"
    if plan_lifecycle.run_unfinished(proposal, report) if report else unreported_request(state, proposal):
        return "retry"
    if report and not report.get("auto_rework") and _direct_rework(state, proposal, report):
        return "rework"
    return None


def _direct_rework(state, proposal, report):
    from ..storage.chat_storage import request_for_message
    request = request_for_message(state, report) or {}
    return not request.get("task_relay") and "rework" in plan_lifecycle.control_actions(proposal, report)


def auto_resume_count(proposal):
    progress = proposal.get("plan_progress") or {}
    target = progress.get("target_step")
    step = progress.get("steps", {}).get(target) or {}
    question = proposal.get("task_question") or {}
    previous = (question.get("auto_resume_count", 0)
                if question.get("approval_id") == proposal.get("approval_id")
                and question.get("target_step") == target else 0)
    return max(step.get("auto_resume_count", 0), previous)


def consume_auto_resume(proposal, *, settings=None):
    count = auto_resume_count(proposal) + 1
    if count > AUTO_RESUME_LIMIT:
        raise ValueError(server_text(settings, "plan_resume_limit_reached"))
    progress = proposal["plan_progress"]
    progress["steps"][progress["target_step"]]["auto_resume_count"] = count
    return count


def stopped_plans(state, room_id, agent_id=None, *, request=None, proposal_id=None):
    candidates = [p for p in state["proposals"] if p.get("room_id") == room_id
                  and (proposal_id is None or p["id"] == proposal_id)
                  and (agent_id is None or p.get("agent_id") == agent_id)
                  and (request is None or is_applicant_call(state, p, request))]
    reports = _latest_reports(state) if candidates else None
    waiting = [(p, stopped_kind(state, p, reports=reports)) for p in candidates]
    return [(p, kind) for p, kind in waiting if kind]


def waiting_task_context(state, room_id, agent_id=None, *, request=None, proposal_id=None):
    waiting = stopped_plans(state, room_id, agent_id, request=request, proposal_id=proposal_id)
    if len(waiting) != 1:
        return None
    proposal, kind = waiting[0]
    question = (proposal.get("task_question") or {}) if kind == "question" else {}
    report = question or latest_report(state, proposal)
    target = proposal["plan_progress"]["target_step"]
    try:
        document = plan_document.load(proposal)
    except (OSError, ValueError):
        document = dict(title="", steps=[])
    step = next((s for s in document["steps"] if s["key"] == target), dict(number=target, title=""))
    judgment = question.get("assertion_judgment") or {}
    reference = dict(proposal_id=proposal["id"], approval_id=proposal.get("approval_id"),
                     message_id=question.get("message_id") or report.get("id"))
    room = find_room(state, room_id) or {}
    return dict(task_response=reference, run_id=proposal.get("run_id"), target_step=target,
        executor_auto=room_toggle(room, get_settings(state), "executor_auto"),
        applicant_agent_id=proposal["agent_id"], resume_kind=kind,
        plan_path=proposal["plan_path"], plan_title=document["title"],
        step_number=step["number"], step_title=step["title"],
        questions=deepcopy(question.get("questions", [])), user_questions=deepcopy(question.get("user_questions", [])),
        assertion_judgment=deepcopy(judgment),
        judgment_reason=judgment.get("resume_error") or judgment.get("error") or judgment.get("text"),
        approval_note=proposal.get("approval_note", ""), kind=question.get("kind"),
        auto_resume_count=auto_resume_count(proposal), auto_resume_limit=AUTO_RESUME_LIMIT)


def can_resume_rejection(context):
    reason = (context.get("judgment_reason") or "").strip()
    judgment = context.get("assertion_judgment") or {}
    has_reason = judgment.get("has_reason", reason != JUDGE_MESSAGES["rejected"])
    return (not context.get("user_questions") and context.get("auto_resume_count", 0) < AUTO_RESUME_LIMIT
            and judgment.get("accepted") is False and bool(reason)
            and bool(has_reason or judgment.get("resume_error") or judgment.get("error")))


def can_resume_rejected_step(context):
    return context.get("kind") == "rejected" and context.get("auto_resume_count", 0) < AUTO_RESUME_LIMIT


def can_answer_question(context):
    return (context.get("executor_auto") is True
            and bool(context.get("user_questions")) and not context.get("assertion_judgment")
            and context.get("auto_resume_count", 0) < AUTO_RESUME_LIMIT)
