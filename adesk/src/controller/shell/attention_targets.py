# -*- coding: utf-8 -*-
from __future__ import annotations

from ...message_rules import is_final_reply
from ..conversation.screen_messages import is_action_proposal


def _new_message_target(before_messages, messages):
    before = {m.get("id"): m for m in before_messages}
    for message in messages:
        if message.get("deleted_at") or message.get("remote"):
            continue
        final, exhausted = is_final_reply(message), bool(message.get("exhaustion"))
        if not final and not exhausted:
            continue
        old = before.get(message.get("id"))
        if old is None or (final and not is_final_reply(old)) or (exhausted and not old.get("exhaustion")):
            return True
    return False


def _waiting_question(question):
    return isinstance(question, dict) and question.get("state") == "waiting"


def _waiting_boundary(boundary):
    return isinstance(boundary, dict) and boundary.get("state") == "waiting"


def _new_proposal_target(before_proposals, proposals):
    before = {p.get("id"): p for p in before_proposals}
    for proposal in proposals:
        old = before.get(proposal.get("id")) or {}
        if proposal.get("status") == "pending" and old.get("status") != "pending":
            return True
        if not is_action_proposal(proposal):
            continue
        question, old_question = proposal.get("task_question"), old.get("task_question")
        if _waiting_question(question) and not (_waiting_question(old_question)
                                                and old_question.get("message_id") == question.get("message_id")):
            return True
        boundary, old_boundary = proposal.get("step_boundary"), old.get("step_boundary")
        if (_waiting_boundary(boundary) and (not boundary.get("auto") or boundary.get("blocked_reason"))
                and not (_waiting_boundary(old_boundary) and old_boundary.get("token") == boundary.get("token"))):
            return True
    return False


def has_attention_target(before_messages, messages, before_proposals, proposals):
    return ((messages is not before_messages and _new_message_target(before_messages, messages))
            or (proposals is not before_proposals and _new_proposal_target(before_proposals, proposals)))
