from __future__ import annotations

import asyncio
from bisect import bisect_left, bisect_right
from copy import deepcopy
from datetime import datetime

from ...texts import server_text

from ...conversation.basics import all_messages, find_message
from ...project.rooms_state import active_room_id as state_active_room_id
from ...storage import chat_archive
from ...storage.store_settings import setting_value
from ...storage.room_state_files import room_dir

FEED_MESSAGE_WINDOW = 120


def _read_chat_previous(chat_base, room_id):
    folder = room_dir(chat_base, room_id)
    try:
        return chat_archive.read_previous(folder / "chat.md")
    except FileNotFoundError:
        return None


def _read_archive_bundle(chat_base, room_id, file_name):
    folder = room_dir(chat_base, room_id)
    return chat_archive.read_archive(folder, file_name)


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
            search = bisect_right if message.get("deleted_at") else bisect_left
            pos = search(live_indices, idx)
            return pos if pos < len(live_indices) else default_pos
    if isinstance(start_index, int) and start_index >= 0:
        pos = bisect_left(live_indices, start_index)
        return pos if pos < len(live_indices) else default_pos
    return default_pos


def selection_references(proposals, runs):
    proposal_refs = tuple(
        (
            p.get("room_id"),
            p.get("status"),
            p.get("created_at"),
            p.get("run_id"),
            (p.get("plan_lifecycle") or {}).get("state"),
            (p.get("step_boundary") or {}).get("state"),
            (p.get("step_boundary") or {}).get("token"),
            p["task_question"].get("state") if isinstance(p.get("task_question"), dict) else None,
            p["task_question"].get("message_id") if isinstance(p.get("task_question"), dict) else None,
        )
        for p in (proposals or ())
    )
    run_ids = frozenset(r.get("id") for r in (runs or ()) if r.get("id"))
    return proposal_refs, run_ids


def selection_dependencies(selected, active_room_id, proposals, runs, feed_window):
    rooms = {message.get("room_id") for message in selected if message.get("room_id") != active_room_id}
    message_ids = {message["task_report_id"] for message in selected if message.get("task_report_id")}
    run_ids = set()
    for proposal in proposals or ():
        if active_room_id is None or proposal.get("room_id") != active_room_id:
            continue
        if proposal.get("source_message_id"):
            message_ids.add(proposal["source_message_id"])
        question = proposal.get("task_question")
        if isinstance(question, dict) and question.get("message_id"):
            message_ids.add(question["message_id"])
        if proposal.get("run_id"):
            run_ids.add(proposal["run_id"])
    return dict(rooms=frozenset(rooms), message_ids=frozenset(message_ids), run_ids=frozenset(run_ids))


def other_room_changes_matter(messages, active_room_id, before, after, dependencies):
    changed = {room for room in (*before, *after) if before.get(room, 0) != after.get(room, 0)}
    changed.discard(active_room_id)
    if not changed:
        return False
    if changed & dependencies["rooms"]:
        return True
    message_ids, run_ids = dependencies["message_ids"], dependencies["run_ids"]
    for message in messages:
        if message.get("room_id") not in changed:
            continue
        if message.get("id") in message_ids:
            return True
        if message.get("run_id") in run_ids and (message.get("plan_result") or message.get("deleted_at")):
            return True
    return False


def _live_message_indices(messages, active_room_id):
    if active_room_id is None:
        return []
    return [i for i, m in enumerate(messages) if m.get("room_id") == active_room_id and not m.get("deleted_at")]


def _empty_archive_result(room_id, **extra):
    result = {
        "ok": True,
        "room_id": room_id,
        "archive_file": None,
        "archive_messages": [],
        "archive_proposals": [],
        "has_more_archive": False,
    }
    result.update(extra)
    return result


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
    live_indices = _live_message_indices(messages, active_room_id)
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
        next_anchor = None
        if window_anchor and window_anchor[:2] == (root, active_room_id):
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
        if (active_room_id and message.get("room_id") == active_room_id and not message.get("deleted_at")
                and (message.get("status") in ("progress", "running")
                     or (not message.get("status") and message.get("progress") is True))):
            selected.append(dict(screen_message(message), feed_progress=True))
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

    def _archive_feed_entry(self, root, room_id):
        entry = self.core.archive_feed
        if entry is None or (entry.get("root"), entry.get("room_id")) != (root, room_id):
            entry = {
                "root": root,
                "room_id": room_id,
                "initialized": False,
                "next_file": None,
                "raw_texts": {},
                "inflight": None,
            }
            self.core.archive_feed = entry
        return entry

    async def _peek_archive_previous(self, root, room_id):
        entry = self._archive_feed_entry(root, room_id)
        if entry["initialized"]:
            return entry["next_file"]
        chat_base = self.core.store.state_path(root).parent
        previous = await asyncio.to_thread(_read_chat_previous, chat_base, room_id)
        if self.core.archive_feed is entry and not entry["initialized"]:
            entry["next_file"] = previous
            entry["initialized"] = True
        return previous

    async def _load_next_archive(self, root, room_id):
        entry = self._archive_feed_entry(root, room_id)
        inflight = entry.get("inflight")
        if inflight is not None:
            return deepcopy(await asyncio.shield(inflight))
        future = asyncio.get_running_loop().create_future()
        entry["inflight"] = future
        try:
            chat_base = self.core.store.state_path(root).parent
            target_file = await self._peek_archive_previous(root, room_id)
            if not target_file:
                result = _empty_archive_result(room_id)
            else:
                try:
                    archive_messages, archive_records, next_previous = await asyncio.to_thread(
                        _read_archive_bundle, chat_base, room_id, target_file,
                    )
                except FileNotFoundError:
                    entry["next_file"] = None
                    result = _empty_archive_result(room_id)
                else:
                    entry["next_file"] = next_previous
                    screen_messages = []
                    for message in archive_messages:
                        if message.get("deleted_at"):
                            continue
                        msg_id = message.get("id")
                        if msg_id:
                            entry["raw_texts"][msg_id] = message.get("raw_text") or ""
                        view = dict(screen_message(message))
                        view["archive_file"] = target_file
                        screen_messages.append(view)
                    screen_proposals = []
                    for proposal in (archive_records.get("proposals") or ()):
                        if not isinstance(proposal, dict) or proposal.get("deleted_at"):
                            continue
                        prop_view = dict(proposal)
                        prop_view.setdefault("room_id", room_id)
                        prop_view["archive_file"] = target_file
                        screen_proposals.append(prop_view)
                    result = {
                        "ok": True,
                        "room_id": room_id,
                        "archive_file": target_file,
                        "archive_messages": screen_messages,
                        "archive_proposals": screen_proposals,
                        "has_more_archive": bool(next_previous),
                    }
            if not future.done():
                future.set_result(result)
            return deepcopy(result)
        except BaseException as exc:
            if not future.done():
                future.set_exception(exc)
            raise
        finally:
            if entry.get("inflight") is future:
                entry["inflight"] = None

    def get_message_raw_text(self, message_id):
        return self.core.call(self._read_message_raw_text(message_id))

    async def _read_message_raw_text(self, message_id):
        if not isinstance(message_id, str) or not message_id:
            raise ValueError(server_text(None, "chat_original_id_required"))
        message = find_message(self.core.state, message_id)
        if message is None and self.core.pending_results:
            message = find_message(self.core.snapshot(), message_id)
        if message is not None:
            if message.get("deleted_at"):
                raise ValueError(server_text(None, "chat_original_missing"))
            return {"ok": True, "message_id": message_id, "raw_text": message.get("raw_text") or ""}
        archive = self.core.archive_feed
        active_room_id = state_active_room_id(self.core.state)
        if archive is not None and (archive.get("root"), archive.get("room_id")) == (self.core.root, active_room_id):
            raw_texts = archive.get("raw_texts") or {}
            if message_id in raw_texts:
                return {"ok": True, "message_id": message_id, "raw_text": raw_texts[message_id]}
        raise ValueError(server_text(None, "chat_original_missing"))

    def _matches_feed(self, scope, room):
        return (isinstance(scope, dict) and room and scope.get("room_id") == room
                and scope.get("project_root") == setting_value(self.core.state, "project_root", ""))

    def set_feed_anchor(self, payload):
        return self.core.call(self._set_feed_anchor(payload))

    async def _set_feed_anchor(self, payload):
        root = self.core.root
        room = state_active_room_id(self.core.state)
        if not self._matches_feed(payload, room) or "start_id" not in payload:
            return {"ok": False}
        start = payload["start_id"]
        if start is None:
            self.core.feed_window = None
        else:
            messages = all_messages(self.core.snapshot()) if self.core.pending_results else all_messages(self.core.state)
            index = next((i for i, m in enumerate(messages)
                          if m.get("room_id") == room and m.get("id") == start), None)
            if index is None:
                return {"ok": False}
            self.core.feed_window = (root, room, start, index)
        self.core.publish()
        return {"ok": True}

    def load_older_messages(self, scope=None):
        return self.core.call(self._read_older_messages(scope))

    async def _read_older_messages(self, scope):
        root = self.core.root
        active_room_id = state_active_room_id(self.core.state)
        if scope is not None and not self._matches_feed(scope, active_room_id):
            return {"ok": False, "room_id": active_room_id}
        messages = all_messages(self.core.snapshot()) if self.core.pending_results else all_messages(self.core.state)
        live_indices = _live_message_indices(messages, active_room_id)
        current_pos = (
            _resolve_window_start(
                messages,
                active_room_id,
                live_indices,
                self.core.feed_window,
                root,
                FEED_MESSAGE_WINDOW,
            )
            if live_indices
            else 0
        )
        if live_indices and current_pos > 0:
            new_pos = max(0, current_pos - FEED_MESSAGE_WINDOW)
            new_idx = live_indices[new_pos]
            self.core.feed_window = (root, active_room_id, messages[new_idx].get("id"), new_idx)
            state = self.core.publish(emit_state=False)
            has_more_archive = False
            if new_pos == 0 and root and active_room_id:
                has_more_archive = bool(await self._peek_archive_previous(root, active_room_id))
            return {"ok": True, "room_id": active_room_id, "state": state, "has_more_archive": has_more_archive}
        if root and active_room_id:
            return await self._load_next_archive(root, active_room_id)
        state = self.core.publish(emit_state=False)
        return _empty_archive_result(active_room_id, state=state)
