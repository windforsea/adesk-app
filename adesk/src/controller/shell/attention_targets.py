# -*- coding: utf-8 -*-
from __future__ import annotations

from itertools import chain, pairwise
from pathlib import PurePath
import re

from ...conversation.basics import is_active
from ...message_rules import is_final_reply
from ...plan.lifecycle import check_passed
from ..conversation.screen_messages import is_action_proposal

_DECISION_PRIORITY = {"question": 3, "boundary": 2, "plan": 1}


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


def _choice_boundary(boundary):
    return _waiting_boundary(boundary) and (not boundary.get("auto") or bool(boundary.get("blocked_reason")))


def _same_boundary(previous, boundary):
    return all(previous.get(key) == boundary.get(key)
               for key in ("run_id", "approval_id", "target_step", "blocked_reason"))


def _decision(old, proposal):
    if proposal.get("status") == "pending" and old.get("status") != "pending":
        return "plan", proposal["id"]
    if not is_action_proposal(proposal):
        return None
    question, previous = proposal.get("task_question"), old.get("task_question")
    if _waiting_question(question) and not (_waiting_question(previous) and previous.get("message_id") == question.get("message_id")):
        return "question", question.get("message_id") or proposal["id"]
    boundary, previous = proposal.get("step_boundary"), old.get("step_boundary")
    if _choice_boundary(boundary) and not (_choice_boundary(previous) and _same_boundary(previous, boundary)):
        return "boundary", boundary.get("token") or proposal["id"]
    return None


def _decision_kind(proposal):
    if proposal.get("status") == "pending":
        return "plan"
    if not is_action_proposal(proposal):
        return ""
    if _waiting_question(proposal.get("task_question")):
        return "question"
    if _choice_boundary(proposal.get("step_boundary")):
        return "boundary"
    return ""


def _active_relay_proposal_ids(requests):
    return {
        req.get("proposal_id")
        for req in requests or ()
        if req.get("kind") == "task_relay" and is_active(req) and req.get("proposal_id")
    }


def _question_relaying(proposal, active_tasks, active_relays, relay_switching):
    return bool(
        (proposal.get("run_id") and proposal.get("run_id") in active_tasks)
        or (proposal.get("id") and proposal.get("id") in active_relays)
        or (proposal.get("id") and proposal.get("id") in relay_switching)
    )


def room_decisions(proposals, requests=(), active_tasks=(), relay_switching=()):
    active_relays = _active_relay_proposal_ids(requests)
    decisions = {}
    for proposal in proposals or ():
        room_id = proposal.get("room_id")
        if not room_id:
            continue
        kind = _decision_kind(proposal)
        if not kind:
            continue
        if kind == "question" and _question_relaying(proposal, active_tasks, active_relays, relay_switching):
            continue
        current = decisions.get(room_id)
        if not current or _DECISION_PRIORITY[kind] > _DECISION_PRIORITY[current]:
            decisions[room_id] = kind
    return decisions


def attention_targets(before_messages, messages, before_proposals, proposals, hub_post_id=None,
                      *, active_tasks=(), requests=(), relay_switching=(), deferred=None):
    flash = False
    sounds = []
    decisions = []
    active_relays = _active_relay_proposal_ids(requests) if (active_tasks or requests or relay_switching) else ()
    report_proposals = None
    run_proposals = None
    proposal_by_id = None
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
            is_task_msg = bool(message.get("proposal_id") or message.get("task_report_id"))
            defer_msg = False
            if is_task_msg and (active_tasks or relay_switching):
                run_id = message.get("run_id")
                pid = message.get("proposal_id")
                if not pid and message.get("task_report_id"):
                    if report_proposals is None:
                        report_proposals = {
                            m["id"]: m["proposal_id"] for m in messages if m.get("id") and m.get("proposal_id")
                        }
                    pid = report_proposals.get(message["task_report_id"])
                if not pid and run_id:
                    if run_proposals is None:
                        run_proposals = {
                            p["run_id"]: p["id"] for p in proposals if p.get("run_id") and p.get("id")
                        }
                    pid = run_proposals.get(run_id)
                if (run_id and run_id in active_tasks) or (pid and pid in relay_switching):
                    defer_msg = True
                    if deferred is not None:
                        if not run_id and pid:
                            if proposal_by_id is None:
                                proposal_by_id = {p["id"]: p for p in proposals if p.get("id")}
                            run_id = (proposal_by_id.get(pid) or {}).get("run_id")
                        if run_id:
                            deferred.add(run_id)
            if not defer_msg:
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
            question = proposal.get("task_question") or {}
            if kind == "question" and _question_relaying(proposal, active_tasks, active_relays, relay_switching):
                if deferred is not None:
                    q_run_id = proposal.get("run_id") or question.get("run_id")
                    if q_run_id:
                        deferred.add(q_run_id)
            else:
                flash = True
                decisions.append({"kind": kind, "room_id": proposal.get("room_id"), "id": identifier})
            if identifier != question.get("message_id") or not question.get("kind"):
                sounds.append(("decision", identifier))
        lifecycle = proposal.get("plan_lifecycle") or {}
        if lifecycle.get("state") == "completed" and (old.get("plan_lifecycle") or {}).get("state") != "completed":
            sounds.append(("all_done", lifecycle.get("accepted_message_id") or proposal["id"]))
    return flash, sounds, decisions


def _target_message(messages, identifier):
    return next((item for item in messages if item.get("id") == identifier), None)


def _target_proposal(proposals, identifier):
    for proposal in proposals:
        if identifier in (proposal.get("id"), (proposal.get("task_question") or {}).get("message_id"),
                          (proposal.get("step_boundary") or {}).get("token"),
                          (proposal.get("plan_lifecycle") or {}).get("accepted_message_id")):
            return proposal
    return None


def target_room_id(messages, proposals, identifier):
    found = _target_message(messages, identifier) or _target_proposal(proposals, identifier)
    return found.get("room_id") if found else None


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
            or question.get("kind") == "rejected" and question.get("message_id") == report["id"]):
        return "failure"
    if _waiting_question(question) and question.get("message_id") == report["id"] and question.get("kind") == "question":
        return "decision"
    return None


LINE_LIMIT = 30
SCAN_LIMIT = 2000
_FENCE = re.compile(r"(`{3,}|~{3,})")
_RULE = re.compile(r"([-*_])(\s*\1){2,}")
_HEADING = re.compile(r"#{1,6}(\s+|$)")
_PREFIX = re.compile(r"^(>\s*)*(([-*+]|\d{1,9}[.)])\s+)?(\[[ xX]\]\s+)?")
_LINK = re.compile(r"!?\[([^\]]*)\]\([^()]*(?:\([^()]*\)[^()]*)*\)")
_CODE = re.compile(r"`+([^`]*)`+")
_EMPHASIS = re.compile(r"(\*{1,3}|~~|(?<![A-Za-z0-9])_{1,3})(?=\S)(.+?)(?<=\S)\1(?(1)(?![A-Za-z0-9_]))")


def _plain(line):
    codes = []

    def hold(match):
        codes.append(match[1])
        return chr(0xF0000 + len(codes) - 1)

    held = _EMPHASIS.sub(r"\2", _CODE.sub(hold, _LINK.sub(r"\1", line[:SCAN_LIMIT])))
    restored = held.translate({0xF0000 + index: code for index, code in enumerate(codes)})
    return " ".join(restored.split())


def _clip(line):
    return line if len(line) <= LINE_LIMIT else line[:LINE_LIMIT - 1].rstrip() + "\u2026"


def _source_lines(text):
    start = 0
    while start < len(text):
        end = text.find("\n", start)
        end = len(text) if end < 0 else end
        yield text[start:end].strip()
        start = end + 1


def _is_table_rule(line):
    return "-" in line and not line.strip("|:- \t")


def _body_line(text):
    if not isinstance(text, str):
        return ""
    fence, heading, table = "", "", False
    for line, following in pairwise(chain(_source_lines(text), [""])):
        marker = _FENCE.match(line)
        if fence:
            if marker and marker[1].startswith(fence):
                fence = ""
            continue
        if marker:
            fence, table = marker[1], False
            continue
        table = "|" in line and (table or "|" in following and _is_table_rule(following))
        if table or not line or line.startswith("|") or _RULE.fullmatch(line) or _is_table_rule(line):
            continue
        if _HEADING.match(line):
            heading = heading or _plain(_HEADING.sub("", line, count=1))
            continue
        plain = _plain(_PREFIX.sub("", line))
        if plain:
            return _clip(plain)
    return _clip(heading)


def _question_line(question):
    items = question.get("user_questions") or question.get("questions") or []
    item = items[0] if items else ""
    if isinstance(item, dict):
        item = item.get("question") or item.get("text")
    return _body_line(item)


def _failure_reasons(message, proposal):
    evidence = message.get("evidence") or {}
    judgment = evidence.get("completion_judgment") or {}
    yield message.get("execution_error")
    yield from message.get("processing_errors") or []
    yield evidence.get("commit_error")
    if judgment.get("accepted") is False:
        yield judgment.get("error") or judgment.get("reason")
    for check in evidence.get("checks") or []:
        if isinstance(check, dict) and not check_passed(check, evidence):
            yield ": ".join(str(check[key]) for key in ("name", "detail") if check.get(key))
    question = (proposal or {}).get("task_question") or {}
    if question.get("kind") == "rejected" and question.get("message_id") == message.get("id"):
        yield from question.get("questions") or []


def _title_line(proposal, plan_title):
    if not proposal or not proposal.get("plan_path"):
        return ""
    return _clip(_plain(plan_title(proposal) or PurePath(proposal["plan_path"]).stem))


def notice_line(kind, messages, proposals, identifier, plan_title):
    message = _target_message(messages, identifier)
    proposal = _target_proposal(proposals, identifier)
    if proposal is None and message:
        proposal = next((item for item in proposals if item.get("id") == message.get("proposal_id")), None)
    if kind == "decision":
        question = (proposal or {}).get("task_question")
        if (_waiting_question(question) and proposal.get("status") != "pending"
                and identifier in (proposal.get("id"), question.get("message_id"))):
            return _question_line(question)
        return _title_line(proposal, plan_title)
    if kind == "failure" and message:
        reason = next((item for item in _failure_reasons(message, proposal) if item), None)
        return _body_line(reason) or _body_line(message.get("text"))
    if kind == "reply" and message:
        return _body_line(message.get("text"))
    if kind == "all_done":
        return _body_line((message or {}).get("text")) or _title_line(proposal, plan_title)
    return ""
