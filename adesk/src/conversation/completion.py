# -*- coding: utf-8 -*-
from __future__ import annotations

import time

from . import request_states
from ..plan.board_files import active_proposal
from ..plan import step_states
from typing import Any, Dict

from .delegation_rules import delegation_requests
from ..message_rules import (
    check_markers,
    marker_list_line,
    marker_values,
    parse_markers,
    resubmit_options,
    worktree_request,
)
from ..task.report_rules import implementation_control
from ..storage import chat_record
from ..storage.store_settings import bump_revision, setting_value
from ..plan import document as plan_document, lifecycle as plan_lifecycle
from ..plan.applicant import is_applicant_call
from ..plan.proposals_state import all_proposals, find_proposal
from ..project.rooms_state import find_room, hub_room
from . import basics
from .desk_guide import applicant_conditions, is_consultation, waiting_step
from ..storage.chat_record import deliveries
from .delivery import link_reply
from .routing import live_input_open
from .starting import DEFAULT_ROOM_TITLES, assigned_title


def _reply_kind(state, request):
    run = basics.require_run(state, request["run_id"])
    if run.get("queue_check_proposal_id"):
        return "plan_queue_check"
    if run["kind"] == "discussion":
        return "discussion" if request.get("stage") == 4 else "discussion_title"
    return "review" if run.get("task_review_request_id") else "chat"


_APPLICANT_MARKERS = {"계획종료", "재개", "구현지시", "구현중지", "단계수락"}
_COMPUTER_EXCLUDED = _APPLICANT_MARKERS | {"신청", "작업할단계"}


def _excluded_markers(state, request, kind, waiting):
    excluded = set()
    if kind == "chat" and (request.get("consultation") or is_consultation(state, request, get_waiting=lambda: waiting)):
        excluded.update(_APPLICANT_MARKERS)
    room = find_room(state, request["room_id"])
    if room and room.get("hub"):
        excluded.update(_COMPUTER_EXCLUDED | {"위임", "위임중지", "예약호출", "예약취소"})
    if not room or not room.get("scheduled_calls"):
        excluded.add("예약취소")
    if (room and room.get("hub")) or request.get("work_root") or hub_room(state) is None:
        excluded.add("허브전송")
    if kind != "chat" or not request.get("worktree_offer") or request.get("work_root") or (room and room.get("hub")):
        excluded.add("워크트리")
    return excluded


def reply_marker_options(state, request, *, has_chat_delegations=False):
    kind = _reply_kind(state, request) if request.get("run_id") else "chat"
    if kind == "plan_queue_check":
        return kind, set()
    excluded = set() if assigned_title(state, request) else {"대화방제목"}
    waiting = waiting_step(state, request["room_id"])
    if not waiting:
        excluded.add("단계수락")
    if kind == "chat" and not applicant_conditions(state, request, get_waiting=lambda: waiting):
        excluded.update(_APPLICANT_MARKERS)
    if request.get("work_root"):
        excluded.update(_COMPUTER_EXCLUDED)
    if not has_chat_delegations:
        excluded.add("위임중지")
    excluded.update(_excluded_markers(state, request, kind, waiting))
    return kind, excluded


def reply_marker_line(state, request, *, has_chat_delegations=False):
    return marker_list_line(*reply_marker_options(state, request, has_chat_delegations=has_chat_delegations))


def reply_markers(state, request, text):
    kind = _reply_kind(state, request)
    waiting = waiting_step(state, request["room_id"])
    room = find_room(state, request["room_id"]) or {}
    active = active_proposal(state, request["room_id"]) if kind == "chat" else None
    context = dict(
        now=time.time(), active_proposal_id=(active or {}).get("id"),
        scheduled_ids={item["id"] for item in room.get("scheduled_calls", [])},
        assigned_title=assigned_title(state, request),
        waiting_question=any(p.get("room_id") == request["room_id"] and plan_lifecycle.waiting_question(p)
                             for p in all_proposals(state)),
        waiting_next_step=bool(waiting),
        project_root=request.get("project_root") or setting_value(state, "project_root"),
        work_root=request.get("work_root"),
        agents=setting_value(state, "agents", []),
        excluded_markers=_excluded_markers(state, request, kind, waiting),
    )
    parsed = parse_markers(text)
    values = marker_values(parsed)
    if kind == "chat" and values.get("작업할단계") and "신청" not in values:
        proposal = next((p for p in reversed(all_proposals(state))
                         if p.get("room_id") == request["room_id"] and p.get("approval_id")
                         and p.get("plan_lifecycle", {}).get("state") not in plan_lifecycle.CLOSED), None)
        if proposal:
            try:
                context["step_numbers"] = [s["number"] for s in plan_document.load(proposal)["steps"]]
            except (OSError, ValueError):
                pass
    errors = check_markers(kind, parsed, context)
    if kind == "chat" and not errors:
        delegations = delegation_requests(parsed, context)
        if delegations:
            parsed["delegation_requests"] = delegations
    return parsed, errors


def held_control_reason(state, control):
    proposal = find_proposal(state, control.get("proposal_id"))
    if proposal is None or proposal.get("plan_lifecycle", {}).get("state") in plan_lifecycle.CLOSED:
        return plan_lifecycle.HELD_CLOSED_REASON
    step = (proposal.get("plan_progress") or {}).get("steps", {}).get(control.get("step_key"))
    if step is None or step.get("state") in step_states.DONE:
        return "대상 단계가 진행되지 않고 끝나 전달하지 않았습니다."
    return ""


def hold_control(control, proposal_id, step):
    control.update(status="held", reason="", proposal_id=proposal_id, step_key=step["key"], step_number=step["number"])
    return control


def question_step(state, room_id, request):
    for proposal in reversed(all_proposals(state)):
        if (proposal.get("room_id") == room_id and is_applicant_call(state, proposal, request)
                and plan_lifecycle.waiting_question(proposal)):
            key = (proposal.get("plan_progress") or {}).get("target_step")
            try:
                steps = plan_document.load(proposal)["steps"]
            except (OSError, ValueError):
                return None
            step = next((s for s in steps if s["key"] == key), None)
            return (proposal, step) if step else None
    return None


def expire_held_controls(state, room_id):
    changed = False
    for message in state.get("messages", []):
        control = message.get("implementation_control") or {}
        if message.get("room_id") != room_id or control.get("status") != "held":
            continue
        reason = held_control_reason(state, control)
        if reason:
            control.update(status="expired", reason=reason)
            changed = True
    return changed


def _reply_message(req, run, request_id, agent_id, message_id, now, text, raw_text, *, failed):
    msg = dict(id=message_id, room_id=run.get("room_id"), run_id=run.get("id") if failed else run["id"],
               request_id=request_id, sender=agent_id, text=text, raw_text=raw_text,
               created_at=now, status="failed" if failed else "completed")
    if not failed:
        msg.update(model=req.get("model"), effort=req.get("effort"))
    if "billing" in req:
        msg["billing"] = req["billing"]
    if req.get("user_message_id"):
        msg["user_message_id"] = req["user_message_id"]
    return msg


class CompletionMixin:
    def complete(
        self,
        state: Dict[str, Any],
        request_id: str,
        agent_id: str,
        text: str,
        failed: bool = False,
        *,
        message_stamp: tuple[str, str] | None = None,
    ) -> bool:
        req = basics.find_request(state, request_id)
        if not req:
            return False

        if req.get("status") not in request_states.ACTIVE:
            return False

        if req.get("agent_id") != agent_id:
            return False

        run = basics.find_run(state, req.get("run_id"))
        if not run:
            return False

        if run.get("status") in request_states.CHAT_TERMINAL:
            return False

        expected_turn = run.get("turn", 0) + 1
        if req.get("turn") != expected_turn:
            return False

        message_id, now = message_stamp or chat_record.new_stamp()

        if failed:
            request_states.transition_request(req, request_states.FAILED)
            req["error"] = text
            request_states.transition_run(run, request_states.FAILED)
            run["error"] = text
            run["updated_at"] = now

            fail_msg = _reply_message(req, run, request_id, agent_id, message_id, now, text, text, failed=True)
            state.setdefault("messages", []).append(fail_msg)
            link_reply(state, req, fail_msg)
            bump_revision(state)
            return True

        parsed, errors = reply_markers(state, req, text)
        repair = req.get("marker_repair") or {}
        if errors and not repair.get("errors"):
            return False
        raw_text = repair.get("original_text", text)
        values = {} if repair.get("errors") else marker_values(parsed)
        text = parsed["body"]
        if repair.get("errors"):
            text = text + ("\n\n" if text else "") + "표시 형식 오류로 처리하지 않았습니다: " + repair["errors"][0]
        if assigned_title(state, req):
            title = values.get("대화방제목")
            room = find_room(state, run["room_id"])
            if title and room and room.get("deleted_at") is None and room.get("title") in DEFAULT_ROOM_TITLES:
                room["title"] = title
        request_states.transition_request(req, request_states.COMPLETED)
        msg = _reply_message(req, run, request_id, agent_id, message_id, now, text, raw_text, failed=False)
        if run["kind"] == "mention":
            relative = values.get("신청")
            if relative:
                msg["submitted_plan"] = relative
                options, _ = resubmit_options("\n".join(m["text"] for m in parsed["markers"]))
                if options:
                    msg["resubmit_options"] = options
            control = implementation_control("\n".join(m["text"] for m in parsed["markers"])) if values else None
            if control:
                self._bind_implementation_control(state, run, req, msg, control)
            task_id = req.get("implementation_task_request_id")
            task = basics.find_request(state, task_id) or {}
            relayed_task = task.get("kind") == "task" and task.get("task_relay") is True
            if (not relative and not control and not run.get("task_review_request_id")
                    and (not task_id or relayed_task) and not req.get("task_resume")
                    and "세션권고" in values):
                msg["session_recommendation"] = {"state": "pending", "kind": "chat"}
        elif run["kind"] == "discussion" and req.get("stage") == 4 and "세션권고" in values:
            msg["session_recommendation"] = {"state": "pending", "kind": "discussion"}
        if values:
            msg["markers"] = parsed["markers"]
            if "예약호출" in values:
                msg["schedule_requests"] = parsed["schedule_requests"]
            if "예약취소" in values:
                msg["schedule_cancel_ids"] = [m["value"] for m in parsed["markers"] if m["name"] == "예약취소"]
            if parsed.get("delegation_requests"):
                msg["delegation_requests"] = parsed["delegation_requests"]
        state.setdefault("messages", []).append(msg)
        if run["kind"] == "mention" and (worktree := worktree_request(values.get("워크트리"))):
            msg["worktree_request"] = dict(id=message_id, kind=worktree["kind"], task=worktree["task"],
                                           phase="pending")
        if forward_text := values.get("허브전송"):
            forward_id, created_at = chat_record.new_stamp()
            basics.append_message_item(state, dict(
                id=forward_id, room_id=hub_room(state)["id"], sender=agent_id,
                text=forward_text, raw_text=forward_text, created_at=created_at,
                status="completed", model=msg["model"], effort=msg["effort"],
                forwarded_from=dict(room_id=msg["room_id"], message_id=message_id),
            ))
            msg["hub_forward"] = dict(message_id=forward_id, sent=False)
        link_reply(state, req, msg)
        run["turn"] = expected_turn
        run["updated_at"] = now
        finished = (run["turn"] >= run.get("max_turns", 1)
                    and not live_input_open(run, req.get("process_request_id") or request_id))
        request_states.transition_run(run, request_states.COMPLETED if finished else request_states.RUNNING)
        bump_revision(state)
        return True

    @staticmethod
    def _bind_implementation_control(state, run, request, message, control):
        if control.get("status") == "format_error":
            message["implementation_control"] = control
            return
        expire_held_controls(state, run["room_id"])
        target_id = run.get("task_review_request_id") or request.get("implementation_task_request_id")
        tasks = [r for r in state.get("requests", [])
                 if r.get("kind") == "task" and r.get("room_id") == run["room_id"]
                 and (r["id"] == target_id if target_id else "implementation_task_request_id" not in request)]
        active = [r for r in tasks if r.get("status") == request_states.RUNNING
                  and any(t["id"] == r["run_id"] and t["status"] == request_states.RUNNING for t in state["runs"])]
        task = next((r for r in reversed(active) if is_applicant_call(state, r, request)), None)
        task = task or next(iter(reversed(active or tasks)), None)
        control.update(status="ignored", reason="대상 구현 작업이 없습니다.")
        waiting = None
        if not active and control.get("action") == "instruct":
            waiting = question_step(state, run["room_id"], request)
            if waiting is None and not run.get("task_review_request_id"):
                waiting = waiting_step(state, run["room_id"])
        if waiting and waiting[1] and is_applicant_call(state, waiting[0], request):
            message["implementation_control"] = hold_control(control, waiting[0]["id"], waiting[1])
            return
        if task:
            control.update(request_id=task["id"], run_id=task["run_id"],
                           proposal_id=task.get("proposal_id"), step_key=task.get("target_step"))
            if not is_applicant_call(state, task, request):
                control["reason"] = "작업을 신청한 AI가 아닙니다."
            elif task not in active:
                control["reason"] = "구현 작업이 이미 끝났습니다."
            else:
                control.update(status="pending", reason="")
        message["implementation_control"] = control

    def continue_request(self, state, process_request_id, delivery_id):
        source = basics.require_request(state, process_request_id)
        run = basics.require_run(state, source["run_id"])
        match = next(((m, d) for m in state["messages"] for d in deliveries(m, run_id=run["id"])
                      if d.get("request_id") == process_request_id and d.get("delivery_id") == delivery_id), None)
        message, delivery = match if match else (None, {})
        if (source["status"] != request_states.COMPLETED or run["status"] != request_states.RUNNING or message is None
                or delivery["status"] != "next_turn" or delivery.get("reply_request_id")):
            raise ValueError("이어지는 턴에 대응하는 전달 메시지가 없습니다.")
        return self._append_continuation(state, source, run, process_request_id, message["id"], delivery=delivery)

    def continue_after_wait(self, state, process_request_id):
        source = basics.require_request(state, process_request_id)
        run = basics.require_run(state, source["run_id"])
        if source["status"] != request_states.COMPLETED or run["status"] != request_states.RUNNING:
            raise ValueError("명령 대기 뒤 턴을 이을 실행이 없습니다.")
        return self._append_continuation(state, source, run, process_request_id, source.get("user_message_id"))

    def _append_continuation(self, state, source, run, process_request_id, user_message_id, *, delivery=None):
        request = {key: source.get(key) for key in
                   ("run_id", "room_id", "agent_id", "model", "effort", "stage", "kind")}
        request["user_message_id"] = user_message_id
        for key in ("implementation_task_request_id", "consultation", "work_root", "worktree_offer"):
            if key in source:
                request[key] = source[key]
        request_states.transition_request(request, request_states.RUNNING,
                                          id=basics.new_uuid(), turn=run["turn"] + 1, pid=None, error=None,
                                          created_at=basics.now_iso(), process_request_id=process_request_id)
        state["requests"].append(request)
        if delivery is not None:
            delivery["reply_request_id"] = request["id"]
        run["max_turns"] += 1
        run["live_turns"] = run.get("live_turns", 0) + 1
        bump_revision(state)
        return request

    def stop(self, state: Dict[str, Any], run_id: str) -> None:
        run = basics.find_run(state, run_id)
        now = basics.now_iso()

        if run and run.get("status") in request_states.ACTIVE:
            request_states.transition_run(run, request_states.CANCELLED)
            run["updated_at"] = now

        for req in state.get("requests", []):
            if req.get("run_id") == run_id and req.get("status") in request_states.ACTIVE:
                request_states.transition_request(req, request_states.CANCELLED)

        bump_revision(state)

    def recover(self, state: Dict[str, Any]) -> bool:
        from .ai_messages import recover_messages
        changed = recover_messages(state)
        now = basics.now_iso()

        for r in state.get("runs", []):
            if r.get("status") in request_states.ACTIVE:
                request_states.transition_run(r, request_states.INTERRUPTED)
                r["updated_at"] = now
                changed = True

        for req in state.get("requests", []):
            if req.get("status") in request_states.ACTIVE:
                request_states.transition_request(req, request_states.INTERRUPTED)
                changed = True

        if changed:
            bump_revision(state)

        return changed
