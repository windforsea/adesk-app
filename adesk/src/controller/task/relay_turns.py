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


def has_decision_markers(kind: str, parsed: dict) -> bool:
    allowed = DECISION_MARKERS.get(kind, frozenset())
    return any(marker["name"] in allowed for marker in parsed.get("markers", []))


def decision_signature(kind: str, parsed: dict) -> tuple:
    allowed = DECISION_MARKERS.get(kind, frozenset())
    return tuple(sorted(
        (marker["name"], marker["value"] if marker["name"] in ("재개", "작업할단계") else None)
        for marker in parsed.get("markers", [])
        if marker["name"] in allowed
    ))


def turn_failure_error(turn_result) -> str | None:
    if not isinstance(turn_result, dict):
        return None
    if turn_result.get("failed") or turn_result.get("returncode", 0) != 0 or turn_result.get("execution_error"):
        return turn_result.get("execution_error") or "중계 후속 보고 실행이 비정상 종료됐습니다."
    return None


def resolve_followup_errors(kind: str, settled_parsed: dict, settled_errors: list, turn_result) -> list:
    errors = list(settled_errors)
    failure = turn_failure_error(turn_result)
    if failure:
        if failure not in errors:
            errors.append(failure)
        return errors
    followup_parsed = parse_markers(turn_result.get("text", "") if isinstance(turn_result, dict) else "")
    if not has_decision_markers(kind, followup_parsed):
        return errors
    if decision_signature(kind, followup_parsed) != decision_signature(kind, settled_parsed):
        message = "중계 판정과 후속 보고의 판정이 충돌합니다."
        if message not in errors:
            errors.append(message)
    return errors


def select_retry_turn(kind: str, retry: dict) -> tuple[dict, list[dict]]:
    events = retry.get("turn_events")
    if not events:
        return retry, []
    chosen_index = None
    for index, item in enumerate(events):
        turn = item.get("result") or {}
        if classify_relay_turn(kind, turn, command_wait=bool(item.get("command_wait"))) == "progress":
            continue
        chosen_index = index
        break
    if chosen_index is None:
        return retry, []
    chosen = events[chosen_index].get("result") or {}
    followups = [item.get("result") or {} for item in events[chosen_index + 1:]]
    merged = dict(retry, text=chosen.get("text", retry.get("text", "")))
    if chosen.get("session"):
        merged["session"] = chosen["session"]
    for key in ("failed", "returncode", "execution_error"):
        if chosen.get(key) and not merged.get(key):
            merged[key] = chosen[key]
    return merged, followups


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
            repaired_result, parsed, human, errors, raw_text = self.settled
            next_errors = resolve_followup_errors(self.kind, parsed, errors, turn_result)
            merged_result = dict(
                repaired_result,
                usage=merge_call_usage(repaired_result.get("usage") or {}, turn_result.get("usage") or {}),
            )
            self.settled = (merged_result, parsed, human, next_errors, raw_text)
            if next_errors != errors:
                self.settled_action = "final"
                return "conflict"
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
        resolved_action = "decision" if not errors and has_decision_markers(self.kind, parsed) else "final"
        self.settled = (repaired_result, parsed, human, errors, raw_text)
        self.settled_action = resolved_action
        return resolved_action
