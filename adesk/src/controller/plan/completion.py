from ...plan import step_states
from copy import deepcopy

from ...texts import server_text
from ...storage.store_settings import get_settings
from ...conversation.basics import all_messages, append_message_item
from ...storage import chat_record
from ...plan import document as plan_document, lifecycle as plan_lifecycle, progress as plan_progress
from ...storage.chat_storage import last_task_request


DIRECT_END_REASON = "직접 구현 자동 종료"
MAP_AUDIT_MARKS = ("new_files", "stale_rows", "misplaced_rows", "map_warnings")


def user_accept_pending(proposal, report, task, forced, *, reason=None, map_audit=None):
    from ..task.relay import user_accept_payload
    payload = user_accept_payload(proposal, report, forced)
    if reason:
        payload["reason"] = reason
    if map_audit is not None:
        payload["map_audit"] = map_audit
    if not task.get("task_relay") and not (
            task.get("room_id") and any((payload.get("map_audit") or {}).get(key) for key in MAP_AUDIT_MARKS)):
        return None
    return dict(task=deepcopy(task), proposal_id=proposal["id"], report_id=report["id"], payload=payload)


def unfinished_steps(proposal):
    return [key for key, step in (proposal.get("plan_progress") or {}).get("steps", {}).items()
            if step.get("state") not in step_states.DONE]


def retention_notice(state, proposal, numbers):
    record = proposal["plan_file"]
    if not numbers or record.get("unfinished_notice"):
        return
    message_id, created_at = chat_record.new_stamp()
    append_message_item(state, dict(id=message_id, room_id=proposal["room_id"], request_id=None,
        sender="ADesk", system_notice=True, status="completed", created_at=created_at,
        text=server_text(get_settings(state), "plan_preserved_skipped_steps", steps=', '.join(numbers))))
    record["unfinished_notice"] = True


async def close_revised_plan(controller, proposal_id):
    state = controller.core.snapshot()
    proposal = next(p for p in state["proposals"] if p["id"] == proposal_id)
    if (proposal.get("plan_lifecycle") or {}).get("state") in plan_lifecycle.CLOSED:
        return
    steps = proposal["plan_progress"]["steps"]
    if any(steps[s["key"]]["state"] not in step_states.PASSED for s in plan_document.load(proposal)["steps"]):
        controller.parts.task_execution.refresh_report_controls(proposal_id)
        return
    report = next((m for m in reversed(all_messages(state)) if m.get("plan_result")
                   and m.get("proposal_id") == proposal_id and m.get("run_id") == proposal.get("run_id")), None)
    if report is None:
        return
    task = last_task_request(state, proposal)
    audit = await plan_lifecycle.audit_off_loop(state, controller.core.root, proposal)
    pending = user_accept_pending(proposal, report, task, False, reason="계획서 변경으로 남은 단계 없음",
                                  map_audit=audit)
    if await controller.parts.task_execution.end_relay_plan(proposal_id):
        await controller.settle_plan_file_off_loop(proposal_id)
        if pending:
            controller.parts.task_execution.start_user_accept_relay(pending)
