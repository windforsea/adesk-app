from __future__ import annotations

import asyncio
from ...conversation import request_states
from copy import deepcopy

from ...texts import server_text
from ...storage.store_settings import get_settings
from ...storage import chat_record
from ...conversation import session_resume
from ...conversation.basics import append_message_item, find_message, find_request, require_message
from ...conversation.completion import hold_control
from ...message_rules import parse_markers, step_numbers
from ...plan import lifecycle as plan_lifecycle, progress as plan_progress, step_states
from ...plan.proposals_state import require_proposal
from ...project.rooms_state import require_room
from .. import state_edit

def next_step_after(proposal, keys):
    if not proposal.get("plan_path") or not proposal.get("project_root"):
        return None
    following = deepcopy(proposal)
    steps = (following.get("plan_progress") or {}).get("steps", {})
    for key in keys:
        if key in steps and steps[key].get("state") not in step_states.PASSED:
            step_states.transition(steps[key], step_states.VERIFIED)
    return plan_progress.next_step(following)


def _held_directive(state, proposal, report, relay):
    progress = proposal.get("plan_progress") or {}
    step = None if relay.get("end_plan") else next_step_after(
        proposal, progress.get("wave_steps") or [progress.get("target_step")])
    if step is None:
        report.update(relay_error=server_text(get_settings(state), "task_relay_directive_no_target"),
                      relay_error_kind="directive_no_target", relay_next=None)
        return None
    return hold_control(dict(action="instruct", text=relay["directive"]), proposal["id"], step)


def _add_relay_staged(report, relay):
    evidence = report.get("evidence")
    if relay.get("staged") and evidence:
        evidence["changed_files"] = list(dict.fromkeys([*(evidence.get("changed_files") or []), *relay["staged"]]))


def relay_report_fields(report, relay):
    _add_relay_staged(report, relay)
    if relay.get("git_warning"):
        report.setdefault("evidence", {}).setdefault("git_warnings", []).append(relay["git_warning"])
    if relay.get("exhaustion"):
        report["relay_exhaustion"] = deepcopy(relay["exhaustion"])
    else:
        report.pop("relay_exhaustion", None)
    report.update(relay_request_id=relay["request_id"], relay_error=relay.get("error"),
                  report_collapsed=not (relay.get("error") or relay.get("stopped")), relay_next=relay.get("next"))
    if relay.get("error_kind"):
        report["relay_error_kind"] = relay["error_kind"]
    else:
        report.pop("relay_error_kind", None)
    if relay.get("stopped"):
        report["relay_stopped"] = True
    else:
        report.pop("relay_stopped", None)


def apply_relay_result(controller, state, proposal, report, relay, room):
    relay_report_fields(report, relay)
    if relay.get("exhaustion"):
        plan_lifecycle.record_relay_exhaustion(proposal, report)
    report.pop("relay_wave_step", None)
    directive = None
    if not relay.get("error"):
        if relay.get("requested_step") and relay.get("resume_body") and len(
                (proposal.get("plan_progress") or {}).get("wave_steps") or ()) > 1:
            report["relay_wave_step"] = ",".join(step_numbers(relay["requested_step"]))
        elif relay.get("requested_step"):
            from ...plan import document as plan_document
            number = relay["requested_step"]
            if number not in {s["number"] for s in plan_document.load(proposal)["steps"]}:
                report["relay_error"] = server_text(get_settings(state), "task_relay_invalid_step", number=number)
                report["relay_error_kind"] = "invalid_step"
                report["relay_next"] = None
            else:
                proposal["plan_progress"]["requested_step"] = number
        if relay.get("directive") and not report.get("relay_error") and report.get("relay_next") == "next_step":
            directive = _held_directive(state, proposal, report, relay)
        report["relay_end_plan"] = bool(relay.get("end_plan"))
        report["relay_resume"] = relay.get("resume_body")
        if not report.get("relay_error") and not relay.get("stopped"):
            plan_lifecycle.clear_relay_exhaustion(state, proposal)
    if relay.get("board_warning"):
        report["board_warning"] = "\n".join(filter(None, (
            report.get("board_warning"), relay["board_warning"])))
    parsed = parse_markers(relay.get("chat"))
    body = parsed["body"]
    if not body and report.get("relay_next") == "next_step" and not relay.get("error"):
        body = server_text(get_settings(state), "task_plan_complete" if relay.get("last_step") else "task_relay_pass")
    markers = [] if relay.get("error") or not (relay.get("resume_body") or directive) else parsed["markers"]
    reset = _record_relay_call(controller, state, report, relay, room, body, markers, control=directive)
    if (relay.get("scheduled_calls") and report.get("relay_next") == "next_step"
            and not report.get("relay_error") and not relay.get("stopped")):
        source = find_request(state, relay["request_id"])
        message = dict(id=relay["message_id"], sender=source["agent_id"], model=source.get("model"),
                       effort=source.get("effort"), schedule_requests=relay["scheduled_calls"])
        if relay.get("last_step"):
            report["relay_pending_schedules"] = message
        else:
            controller.parts.chat.register_message_schedules(state, room, {}, message)
    _store_relay_snapshot(proposal, relay, reset)
    if report.get("plan_result"):
        report["plan_result"]["controls"] = plan_lifecycle.control_actions(proposal, report)


def _store_relay_snapshot(proposal, relay, reset):
    snapshot = relay.get("relay_snapshot") or {}
    step = ((proposal.get("plan_progress") or {}).get("steps") or {}).get(snapshot.get("step"))
    if step is None or relay.get("error") or relay.get("stopped"):
        return
    session_id = (relay.get("session_record") or {}).get("session_id")
    if reset or not snapshot.get("tree"):
        step.pop("relay_snapshot", None)
    elif session_id:
        step["relay_snapshot"] = dict(tree=snapshot["tree"], session_id=session_id)


def apply_after_report(controller, state, request, result):
    from .finish import attach_relay_cost
    report = find_message(state, result["message_id"])
    relay = result["relay"]
    if report is None or report.get("relay_pending") != relay["request_id"]:
        return state_edit.SKIP
    proposal = require_proposal(state, request["proposal_id"])
    room = require_room(state, request["room_id"])
    report.pop("relay_pending")
    for key in ("commit_message", "commit_message_source"):
        if key in result:
            report[key] = result[key]
    recommended, board_warning = controller.apply_task_board(state, proposal, result)
    if board_warning:
        report["board_warning"] = board_warning
    relay_call = find_request(state, relay["request_id"]) or {}
    attach_relay_cost(relay_call or proposal, report, relay, relay_call.get("created_at") or result["created_at"])
    controller.settle_task_report(state, room, proposal, report, result, recommended)


def apply_user_accept_relay(controller, state, proposal, report, relay, room):
    _add_relay_staged(report, relay)
    body = "" if relay.get("error") else parse_markers(relay.get("chat"))["body"]
    _record_relay_call(controller, state, report, relay, room, body)
    if relay.get("exhaustion"):
        plan_lifecycle.set_relay_exhaustion(proposal, report, relay)
    elif not relay.get("error") and not relay.get("stopped"):
        plan_lifecycle.clear_relay_exhaustion(state, proposal)


def _record_relay_call(controller, state, report, relay, room, body, markers=(), *, control=None):
    relay_request = find_request(state, relay["request_id"])
    if relay_request is None:
        return False
    status = request_states.COMPLETED
    if relay.get("error"):
        status = request_states.FAILED
    elif relay.get("stopped"):
        status = request_states.CANCELLED
    request_states.transition_request(relay_request, status, error=relay.get("error"),
                                      usage=deepcopy(relay.get("usage") or {}))
    if body or markers:
        message = dict(id=relay["message_id"], room_id=room["id"], run_id=report["run_id"],
            request_id=relay["request_id"], sender=relay_request["agent_id"], text=body, raw_text=relay.get("raw_text", relay["chat"]),
            status="completed", created_at=chat_record.id_to_created_at(relay["message_id"]), purpose="task_relay",
            task_report_id=report["id"])
        if markers:
            message["markers"] = deepcopy(markers)
        if control:
            message["implementation_control"] = control
        if relay.get("chat_session"):
            message["chat_session"] = deepcopy(relay["chat_session"])
            if (relay.get("session_record") or {}).get("session_id"):
                message["chat_session"]["session_id"] = relay["session_record"]["session_id"]
        append_message_item(state, message)
    reset = ((report.get("session_recommendation") or {}).get("state") == "auto_reset"
             and controller.parts.chat.session_slot(relay_request) == controller.parts.chat.recommendation_slot(state, report))
    if relay.get("session_record") and not reset:
        record = deepcopy(relay["session_record"])
        if not body and not markers and not relay.get("error"):
            record["cursor_message_id"] = report["id"]
        session_resume.store_record(room, controller.parts.chat.session_slot(relay_request), record)
    return reset



async def relay_user_accept(controller, pending):
    from .relay import run_task_relay
    root = pending["task"].get("project_root") or controller.root
    cancelled = False
    try:
        proposal = require_proposal(controller.state, pending["proposal_id"])
        report = require_message(controller.state, pending["report_id"])
        try:
            relay = await run_task_relay(controller, pending["task"], proposal, report, report.get("evidence"), None,
                                         user_accept=pending["payload"])
        except Exception as err:
            controller.events.put(dict(type="ERROR", error=server_text(None, "task_plan_end_relay_failed", detail=err or type(err).__name__)))
            return

        def save(candidate):
            room = require_room(candidate, pending["task"]["room_id"])
            report = require_message(candidate, pending["report_id"])
            current = require_proposal(candidate, pending["proposal_id"])
            apply_user_accept_relay(controller.parts.task_execution, candidate, current, report, relay, room)

        await state_edit.edit_async(controller, save, rooms=[pending["task"]["room_id"]])
        await controller.parts.chat.resend_queued_inputs_async(pending["task"]["run_id"])
        from .relay import flush_room_followups
        await flush_room_followups(
            controller.parts.chat,
            pending["task"]["room_id"],
            root,
        )
        owner = controller.pending_owners.get(relay["request_id"], {})
        if owner.get("cleanup_status") in ("exited", "reaped"):
            controller.pending_owners.pop(relay["request_id"], None)
        if relay.get("error"):
            controller.events.put(dict(type="ERROR", error=server_text(None, "task_plan_end_relay_failed", detail=relay["error"])))
    except asyncio.CancelledError:
        cancelled = True
        raise
    finally:
        if not cancelled and not getattr(controller, "closed", False):
            await controller.parts.plan_queue.advance(root)
