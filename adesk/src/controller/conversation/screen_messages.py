from __future__ import annotations

from datetime import datetime

from ...texts import server_text

from ...conversation.basics import all_messages, find_message
from ...project.rooms_state import active_room_id as state_active_room_id

FEED_MESSAGE_WINDOW = 120


def _parse_iso(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _at_or_after(created_at, start_at):
    if not start_at:
        return True
    if not created_at:
        return False
    left, right = _parse_iso(created_at), _parse_iso(start_at)
    if left is not None and right is not None and (left.tzinfo is None) == (right.tzinfo is None):
        return left >= right
    return str(created_at) >= str(start_at)


def always_visible_proposal(proposal):
    status = proposal.get("status")
    return not status or status in ("pending", "question")


def is_action_proposal(proposal):
    return ((proposal.get("plan_lifecycle") or {}).get("state") not in ("completed", "discarded")
            and proposal.get("status") not in ("pending", "approved", "running"))


def is_visible_proposal(proposal, active_room_id, feed_window):
    if active_room_id is None or proposal.get("room_id") != active_room_id:
        return False
    if always_visible_proposal(proposal):
        return True
    if not feed_window or feed_window.get("before", 0) <= 0 or not feed_window.get("start_at"):
        return True
    return _at_or_after(proposal.get("created_at"), feed_window.get("start_at"))


def screen_message(message, *, feed_hidden=False):
    if "raw_text" not in message and "processing_error_display" not in message and not feed_hidden:
        return message
    view = dict(message)
    display_errors = view.pop("processing_error_display", None)
    if display_errors is not None:
        view["processing_errors"] = display_errors
    if "raw_text" in view and view.pop("raw_text"):
        view["has_raw_text"] = True
    if feed_hidden:
        view["feed_hidden"] = True
    return view


def _resolve_window_start(messages, active_room_id, live_indices, window_anchor, root, window_size):
    default_pos = max(0, len(live_indices) - window_size)
    if not window_anchor:
        return default_pos
    saved_root, saved_room, start_id, start_index = window_anchor
    if saved_root != root or saved_room != active_room_id or not start_id:
        return default_pos
    for idx, message in enumerate(messages):
        if message.get("id") == start_id and message.get("room_id") == active_room_id:
            if not message.get("deleted_at"):
                for pos, live_idx in enumerate(live_indices):
                    if live_idx >= idx:
                        return pos
                return default_pos
            for pos, live_idx in enumerate(live_indices):
                if live_idx > idx:
                    return pos
            return default_pos
    if isinstance(start_index, int) and start_index >= 0:
        for pos, live_idx in enumerate(live_indices):
            if live_idx >= start_index:
                return pos
    return default_pos


def select_screen_messages(
    messages,
    active_room_id,
    *,
    proposals=(),
    runs=(),
    window_anchor=None,
    root=None,
    window_size=FEED_MESSAGE_WINDOW,
):
    live_indices = (
        [i for i, m in enumerate(messages) if m.get("room_id") == active_room_id and not m.get("deleted_at")]
        if active_room_id is not None
        else []
    )
    if not live_indices:
        feed_window = {"before": 0, "start_at": None}
        in_range_indices = set()
        next_anchor = None
    else:
        start_pos = _resolve_window_start(messages, active_room_id, live_indices, window_anchor, root, window_size)
        start_idx = live_indices[start_pos]
        before = start_pos
        start_at = messages[start_idx].get("created_at") if before > 0 else None
        feed_window = {"before": before, "start_at": start_at}
        in_range_indices = set(live_indices[start_pos:])
        next_anchor = (root, active_room_id, messages[start_idx].get("id"), start_idx)

    visible_proposals = [p for p in proposals if is_visible_proposal(p, active_room_id, feed_window)]
    referenced_report_ids = {
        messages[i]["task_report_id"]
        for i in in_range_indices
        if messages[i].get("task_report_id")
    }
    visible_proposal_run_ids = {p["run_id"] for p in visible_proposals if p.get("run_id")}
    action_proposals = [
        p for p in proposals
        if active_room_id is not None and p.get("room_id") == active_room_id and is_action_proposal(p)
    ]
    action_run_ids = {p["run_id"] for p in action_proposals if p.get("run_id")}
    boundary_tokens = {
        boundary["token"] for p in action_proposals
        if (boundary := p.get("step_boundary") or {}).get("state") == "waiting" and boundary.get("token")
    }
    waiting_question_ids = {
        question["message_id"] for p in action_proposals
        if (question := p.get("task_question") or {}).get("state") == "waiting" and question.get("message_id")
    }
    question_message_ids = {
        p["task_question"]["message_id"]
        for p in visible_proposals
        if isinstance(p.get("task_question"), dict) and p["task_question"].get("message_id")
    }
    run_ids = {r.get("id") for r in runs if r.get("id")}

    selected = []
    for idx, message in enumerate(messages):
        if idx in in_range_indices:
            selected.append(screen_message(message))
            continue
        deleted = bool(message.get("deleted_at"))
        keep_hidden = False
        if deleted:
            if (
                active_room_id is not None
                and message.get("room_id") == active_room_id
                and message.get("run_id") in run_ids
            ):
                keep_hidden = True
        else:
            msg_id = message.get("id")
            if msg_id in referenced_report_ids or msg_id in question_message_ids:
                keep_hidden = True
            elif message.get("plan_result") and message.get("run_id") in visible_proposal_run_ids:
                keep_hidden = True
            elif message.get("room_id") == active_room_id:
                result = message.get("plan_result") or {}
                keep_hidden = (
                    msg_id in waiting_question_ids
                    or (message.get("purpose") == "assertion_judge" and message.get("task_report_id") in waiting_question_ids)
                    or (message.get("step_boundary") or {}).get("token") in boundary_tokens
                    or (message.get("run_id") in action_run_ids
                        and (result.get("controls") or result.get("review") == "accepted"))
                )
        if keep_hidden:
            selected.append(screen_message(message, feed_hidden=True))

    return selected, feed_window, next_anchor


class ScreenMessagesMixin:

    def get_message_raw_text(self, message_id):
        return self.core.call(self._read_message_raw_text(message_id))

    async def _read_message_raw_text(self, message_id):
        if not isinstance(message_id, str) or not message_id:
            raise ValueError(server_text(None, "chat_original_id_required"))
        message = find_message(self.core.state, message_id)
        if message is None:
            message = find_message(self.core.snapshot(), message_id)
        if message is None or message.get("deleted_at"):
            raise ValueError(server_text(None, "chat_original_missing"))
        return {"ok": True, "message_id": message_id, "raw_text": message.get("raw_text") or ""}

    def load_older_messages(self):
        return self.core.call(self._read_older_messages())

    async def _read_older_messages(self):
        active_room_id = state_active_room_id(self.core.state)
        messages = all_messages(self.core.snapshot()) if self.core.pending_results else all_messages(self.core.state)
        live_indices = (
            [i for i, m in enumerate(messages) if m.get("room_id") == active_room_id and not m.get("deleted_at")]
            if active_room_id is not None
            else []
        )
        if live_indices:
            current_pos = _resolve_window_start(
                messages,
                active_room_id,
                live_indices,
                self.core.feed_window,
                self.core.root,
                FEED_MESSAGE_WINDOW,
            )
            new_pos = max(0, current_pos - FEED_MESSAGE_WINDOW)
            new_idx = live_indices[new_pos]
            self.core.feed_window = (self.core.root, active_room_id, messages[new_idx].get("id"), new_idx)
        state = self.core.publish(emit_state=False)
        return {"ok": True, "room_id": active_room_id, "state": state}
