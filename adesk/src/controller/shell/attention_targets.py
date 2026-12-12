# -*- coding: utf-8 -*-
from __future__ import annotations

from ...message_rules import is_final_reply
from ...plan.lifecycle import check_passed
from ..conversation.screen_messages import is_action_proposal


def _changes(before, after):
    if before is after:
        return
    previous = {item.get("id"): item for item in before}
    for item in after:
        old = previous.get(item.get("id"))
        if old is not item:
            yield old or {}, item


def _waiting_question(question):
    return isinstance(question, dict) and question.get("state") == "waiting"


def _waiting_boundary(boundary):
    return isinstance(boundary, dict) and boundary.get("state") == "waiting"


def _decision(old, proposal):
    if proposal.get("status") == "pending" and old.get("status") != "pending":
        return "plan", proposal["id"]
    if not is_action_proposal(proposal):
        return None
    question, previous = proposal.get("task_question"), old.get("task_question")
    if _waiting_question(question) and not (_waiting_question(previous) and previous.get("message_id") == question.get("message_id")):
        return "question", question.get("message_id") or proposal["id"]
    boundary, previous = proposal.get("step_boundary"), old.get("step_boundary")
    if (_waiting_boundary(boundary) and (not boundary.get("auto") or boundary.get("blocked_reason"))
            and not (_waiting_boundary(previous) and previous.get("token") == boundary.get("token"))):
        return "boundary", boundary.get("token") or proposal["id"]
    return None


def attention_targets(before_messages, messages, before_proposals, proposals, hub_post_id=None):
    flash = False
    sounds = []
    decisions = []
    for old, message in _changes(before_messages, messages):
        if message.get("deleted_at"):
            continue
        identifier = message.get("id")
        if message.get("remote"):
            if not old and hub_post_id and identifier == hub_post_id:
                sounds.append(("hub_post", identifier))
            continue
        final = is_final_reply(message) and not is_final_reply(old)
        exhausted = message.get("exhaustion") and not old.get("exhaustion")
        if final or exhausted:
            flash = True
        if message.get("proposal_id") or message.get("task_report_id") or message.get("progress"):
            continue
        if exhausted or (message.get("status") == "failed" and old.get("status") != "failed"
                         and message.get("request_id") and not message.get("auto_rework")):
            sounds.append(("failure", identifier))
        elif final and not message.get("forwarded_from") and not message.get("delegation_requests"):
            sounds.append(("reply", identifier))
    for old, proposal in _changes(before_proposals, proposals):
        decision = _decision(old, proposal)
        if decision:
            kind, identifier = decision
            flash = True
            decisions.append({"kind": kind, "room_id": proposal.get("room_id"), "id": identifier})
            question = proposal.get("task_question") or {}
            if identifier != question.get("message_id") or not question.get("kind"):
                sounds.append(("decision", identifier))
        lifecycle = proposal.get("plan_lifecycle") or {}
        if lifecycle.get("state") == "completed" and (old.get("plan_lifecycle") or {}).get("state") != "completed":
            sounds.append(("all_done", lifecycle.get("accepted_message_id") or proposal["id"]))
    return flash, sounds, decisions


def task_report_sound(proposal, report, run):
    if (not report or report.get("deleted_at") or report.get("auto_rework") or report.get("relay_pending")
            or run.get("stopped_by_user") or report.get("proposal_status") == "cancelled"
            or proposal.get("run_id") != report.get("run_id")):
        return None
    question = proposal.get("task_question") or {}
    evidence = report.get("evidence") or {}
    if (report.get("exhaustion") or report.get("relay_exhaustion") or report.get("status") == "failed"
            or evidence.get("commit_error") or (evidence.get("completion_judgment") or {}).get("accepted") is False
            or any(not check_passed(check, evidence) for check in evidence.get("checks") or [] if isinstance(check, dict))
            or question.get("kind") == "rejected"):
        return "failure"
    if _waiting_question(question) and question.get("message_id") == report["id"] and question.get("kind") == "question":
        return "decision"
    return None
