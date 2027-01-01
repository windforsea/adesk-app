from __future__ import annotations

from copy import deepcopy
from datetime import datetime

from ..texts import server_text
from ..conversation import request_states
from ..conversation.basics import all_messages, all_requests, find_request
from ..identity import CLI_NAMES, canonical_ai
from ..project.room_recipient import room_toggle
from ..project.rooms_state import find_room
from ..storage.store_settings import get_settings
from ..usage.common import parse_timestamp, utc_now
from . import document as plan_document, lifecycle as plan_lifecycle
from .applicant import is_applicant_call

AUTO_RESUME_LIMIT = 3


def last_plan_report(state, proposal_id):
    return next((m for m in reversed(all_messages(state))
                 if m.get("proposal_id") == proposal_id and m.get("plan_result")), None)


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


def _exhaustion_reset(exhaustion):
    reset = exhaustion.get("resets_at")
    return reset if reset is not None else exhaustion.get("five_hour_resets_at")


def _reset_datetime(value):
    return value if isinstance(value, datetime) else parse_timestamp(value)


def _request_cli_model(request):
    executor = request.get("executor") if isinstance(request, dict) else None
    cli = executor.get("cli") if isinstance(executor, dict) else None
    if not cli and isinstance(request, dict) and request.get("agent_id"):
        try:
            cli = CLI_NAMES.get(canonical_ai(request["agent_id"]))
        except ValueError:
            cli = None
    model = ((executor.get("model") if isinstance(executor, dict) else None)
             or (request.get("model") if isinstance(request, dict) else None))
    return cli, model


def _append_exhausted(entries, seen, cli, model, exhaustion, report_step, target_step, current):
    if not cli or not isinstance(exhaustion, dict) or not exhaustion:
        return
    reset = _exhaustion_reset(exhaustion)
    reset_at = _reset_datetime(reset)
    if reset_at is not None:
        if reset_at <= current:
            return
    elif target_step is not None and report_step is not None and report_step != target_step:
        return
    item = dict(cli=cli, model=model, resets_at=reset, kind=exhaustion.get("kind"))
    key = (item["cli"], item["model"], item["resets_at"], item["kind"])
    if key not in seen:
        seen.add(key)
        entries.append(item)


def exhausted_executors(state, proposal, *, target_step=None, now=None):
    approval_id = proposal.get("approval_id")
    if not approval_id:
        return []
    if target_step is None:
        target_step = (proposal.get("plan_progress") or {}).get("target_step")
    current = now if now is not None else utc_now()
    from ..storage.chat_storage import request_for_message
    entries = []
    seen = set()
    for message in all_messages(state):
        if message.get("proposal_id") != proposal["id"] or not message.get("plan_result"):
            continue
        request = request_for_message(state, message) or {}
        question = message.get("task_question") or {}
        if (request.get("approval_id") or question.get("approval_id")) != approval_id:
            continue
        report_step = request.get("target_step") or question.get("target_step")
        exhaustion = message.get("exhaustion")
        if isinstance(exhaustion, dict) and exhaustion:
            cli, model = _request_cli_model(request)
            _append_exhausted(entries, seen, cli, model, exhaustion, report_step, target_step, current)
        history = message.get("relay_exhaustions")
        if isinstance(history, list):
            for record in history:
                if isinstance(record, dict) and record.get("cli"):
                    _append_exhausted(
                        entries, seen, record["cli"], record.get("model"), record,
                        record.get("target_step", report_step), target_step, current)
        relay_exhaustion = message.get("relay_exhaustion")
        if isinstance(relay_exhaustion, dict) and relay_exhaustion and not history:
            relay_request = find_request(state, message.get("relay_request_id"))
            cli, model = _request_cli_model(relay_request or proposal)
            _append_exhausted(entries, seen, cli, model, relay_exhaustion, report_step, target_step, current)
    return entries


def report_exhaustion_active(state, proposal, report, *, now=None):
    if not isinstance(report, dict):
        return False
    exhaustion = report.get("exhaustion")
    if not isinstance(exhaustion, dict) or not exhaustion:
        return False
    from ..storage.chat_storage import request_for_message
    request = request_for_message(state, report) or {}
    if len(request.get("wave_steps") or ()) > 1:
        return False
    current = now if now is not None else utc_now()
    reset_at = _reset_datetime(_exhaustion_reset(exhaustion))
    return reset_at is None or reset_at > current


def waiting_task_context(state, room_id, agent_id=None, *, request=None, proposal_id=None,
                         has_resume_candidate=None, now=None):
    waiting = stopped_plans(state, room_id, agent_id, request=request, proposal_id=proposal_id)
    if len(waiting) != 1:
        return None
    proposal, kind = waiting[0]
    question = (proposal.get("task_question") or {}) if kind == "question" else {}
    latest = latest_report(state, proposal)
    report = question or latest
    target = proposal["plan_progress"]["target_step"]
    try:
        document = plan_document.load(proposal)
    except (OSError, ValueError):
        document = dict(title="", steps=[])
    step = next((s for s in document["steps"] if s["key"] == target), dict(number=target, title=""))
    reference = dict(proposal_id=proposal["id"], approval_id=proposal.get("approval_id"),
                     message_id=question.get("message_id") or report.get("id"))
    room = find_room(state, room_id) or {}
    exhausted = question.get("kind") == "rejected" and report_exhaustion_active(state, proposal, latest, now=now)
    result = dict(task_response=reference, run_id=proposal.get("run_id"), target_step=target,
        executor_auto=room_toggle(room, get_settings(state), "executor_auto"),
        applicant_agent_id=proposal["agent_id"], resume_kind=kind,
        plan_path=proposal["plan_path"], plan_title=document["title"],
        step_number=step["number"], step_title=step["title"],
        questions=deepcopy(question.get("questions", [])), user_questions=deepcopy(question.get("user_questions", [])),
        approval_note=proposal.get("approval_note", ""), kind=question.get("kind"),
        auto_resume_count=auto_resume_count(proposal), auto_resume_limit=AUTO_RESUME_LIMIT,
        exhausted=exhausted)
    if has_resume_candidate is not None:
        result["has_resume_candidate"] = bool(has_resume_candidate)
    return result


def can_resume_rejected_step(context):
    if context.get("kind") != "rejected" or context.get("auto_resume_count", 0) >= AUTO_RESUME_LIMIT:
        return False
    if context.get("exhausted"):
        return context.get("executor_auto") is True and context.get("has_resume_candidate") is True
    return True


def can_answer_question(context):
    return (context.get("executor_auto") is True
            and bool(context.get("user_questions"))
            and context.get("auto_resume_count", 0) < AUTO_RESUME_LIMIT)
