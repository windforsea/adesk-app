from __future__ import annotations

from copy import deepcopy

from ...cli_runner.call_usage import merge_call_usage
from ...conversation.basics import append_message_item
from ...message_rules import parse_markers
from ...storage import chat_record
from .. import state_edit

DECISION_MARKERS = {
    "completion_relay": frozenset({"단계수락", "재개", "계획종료", "작업할단계"}),
    "question_relay": frozenset({"재개", "계획종료", "작업할단계"}),
    "rejected_relay": frozenset({"재개", "계획종료", "작업할단계"}),
    "user_accept_relay": frozenset(),
}
COMPANION_MARKERS = frozenset({"커밋", "스테이징", "세션권고"})


def classify_relay_turn(kind: str, result: dict, *, command_wait: bool = False) -> str:
    parsed = parse_markers(result.get("text", "") if isinstance(result, dict) else "")
    names = {marker["name"] for marker in parsed["markers"]}
    if names & DECISION_MARKERS.get(kind, frozenset()):
        return "decision"
    if command_wait:
        return "progress"
    return "final"


async def save_progress_reply(controller, room_id, report, request, proposal, result):
    raw_text = result.get("text", "") if isinstance(result, dict) else ""
    parsed = parse_markers(raw_text)
    body = parsed["body"]
    if not body:
        return None
    message_id = chat_record.new_id()
    message = dict(
        id=message_id,
        room_id=room_id,
        run_id=report.get("run_id") or request["run_id"],
        relay_request_id=request["id"],
        sender=proposal["agent_id"],
        text=body,
        raw_text=raw_text,
        status="completed",
        created_at=chat_record.id_to_created_at(message_id),
        purpose="task_relay_progress",
        task_report_id=report["id"],
    )
    await state_edit.edit_async(
        controller.core,
        lambda candidate: append_message_item(candidate, deepcopy(message)),
        rooms=[room_id],
    )
    return message_id


class RelayTurnSession:
    def __init__(self, controller, room_id, report, request, proposal, kind, path, previous, rules_context, repair_fn):
        self.controller = controller
        self.room_id = room_id
        self.report = report
        self.request = request
        self.proposal = proposal
        self.kind = kind
        self.path = path
        self.previous = previous
        self.rules_context = rules_context
        self.repair_fn = repair_fn
        self.progress_usage = {}
        self.progress_count = 0
        self.settled = None
        self.settled_action = None

    async def handle_turn(self, turn_result, command_wait):
        if self.settled is not None:
            return "ignored"
        action = classify_relay_turn(self.kind, turn_result, command_wait=command_wait)
        if action == "progress":
            await save_progress_reply(
                self.controller, self.room_id, self.report, self.request, self.proposal, turn_result,
            )
            self.progress_usage = merge_call_usage(self.progress_usage, turn_result.get("usage") or {})
            self.progress_count += 1
            return "progress"
        raw_text = turn_result.get("text", "")
        repaired_result, parsed, human, errors = await self.repair_fn(
            self.controller, self.request, turn_result, self.path, self.previous, self.kind, self.rules_context,
        )
        repaired_result = dict(
            repaired_result,
            usage=merge_call_usage(self.progress_usage, repaired_result.get("usage") or {}),
        )
        self.settled = (repaired_result, parsed, human, errors, raw_text)
        self.settled_action = action
        return action
