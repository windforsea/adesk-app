from __future__ import annotations

import asyncio

from ...conversation.ai_messages import (
    find_record, is_incoming_ai_message, is_peer_record,
    refresh_result, set_result, validate_ai_message,
)
from ...conversation.basics import all_messages, append_message_item, find_message
from ...identity import canonical_ai
from ...project.rooms_state import find_room
from ...storage import chat_archive, chat_meta
from ...storage.chat_record import ai_message_record, deliveries
from ...storage.store_settings import get_settings, setting_value
from ...texts import server_text
from .. import state_edit


def check_ai_message_room(state, room_id):
    room = find_room(state, room_id)
    if (not room or room.get("hub") or room.get("archived") or room.get("deleted_at") is not None
            or setting_value(state, "deleted_at")):
        raise ValueError(server_text(get_settings(state), "ai_message_room"))
    return room


def _archived(folder, delivery_id, direction):
    for name in reversed(chat_meta.archive_names(folder)):
        messages, _, _ = chat_archive.read_archive(folder, name)
        found = find_record(messages, delivery_id, direction)
        if found:
            return found


def _result(message, created=False, incoming_id=None):
    return dict(created=created, message_id=message["id"], incoming_id=incoming_id,
                ai_message=dict(message["ai_message"]))


def _check_repeat(old, room_id, sender, target, text, target_id, settings):
    if ((old["room_id"], old["sender"], old["target"], old["text"], old["ai_message"]["target_id"])
            != (room_id, sender, target, text, target_id)):
        raise ValueError(server_text(settings, "ai_message_conflict"))


def _check_pair(outgoing, incoming, source_root, settings):
    peer = outgoing["ai_message"]
    source = incoming["ai_message"]
    if ((incoming["room_id"], incoming["sender"], incoming["target"], incoming["text"])
            != (peer["room_id"], outgoing["sender"], outgoing["target"], outgoing["text"])):
        raise ValueError(server_text(settings, "ai_message_conflict"))
    if (source["project_root"], source["room_id"]) != (source_root, outgoing["room_id"]):
        raise ValueError(server_text(settings, "ai_message_conflict"))


class MessageRecordsMixin:
    async def _existing_record(self, room_id, delivery_id, direction):
        found = find_record(all_messages(self.core.state), delivery_id, direction)
        if found:
            return found
        folder = self.core.store.state_path(self.core.root).parent / room_id
        return await asyncio.to_thread(_archived, folder, delivery_id, direction)

    async def _append_record(self, message, *, active=None):
        validate_ai_message(message)

        def append(state):
            if active is not None and not active():
                raise ConnectionAbortedError
            room = check_ai_message_room(state, message["room_id"])
            append_message_item(state, message)
            room["last_message_at"] = message["created_at"]

        await state_edit.edit_async(self.core, append, rooms=(message["room_id"],))

    async def _record_result(self, outgoing, status, reason):
        room_id = outgoing["room_id"]
        delivery_id = outgoing["ai_message"]["delivery_id"]

        def update(state):
            message = find_record(all_messages(state), delivery_id, "out")
            if not message or message["room_id"] != room_id:
                raise ValueError(server_text(get_settings(state), "ai_message_invalid"))
            changed = set_result(message["ai_message"], status, reason)
            if not changed:
                return state_edit.SKIP

        await state_edit.edit_async(self.core, update, rooms=(room_id,))
        return find_record(all_messages(self.core.state), delivery_id, "out")

    async def sync_incoming_ai_message(self, message):
        if not message or not is_incoming_ai_message(message):
            return
        record = message["ai_message"]
        room_id = message["room_id"]
        delivery_id = record["delivery_id"]
        message_id = message["id"]

        def refresh_local(candidate):
            current = find_message(candidate, message_id)
            if not current or not is_incoming_ai_message(current):
                return state_edit.SKIP
            changed = refresh_result(current)
            if not changed:
                return state_edit.SKIP

        await state_edit.edit_async(self.core, refresh_local, rooms=(room_id,))
        latest = find_message(self.core.state, message_id)
        if not latest or not is_incoming_ai_message(latest):
            return
        latest_record = latest["ai_message"]
        status, reason = latest_record["status"], latest_record["reason"]
        if is_peer_record(latest_record):
            self._notify_peer(latest_record)
            return
        sender_root = latest_record["project_root"]
        sender_room_id = latest_record["room_id"]

        async def update_sender():
            outgoing = find_record(all_messages(self.core.state), delivery_id, "out")
            if not outgoing or outgoing["room_id"] != sender_room_id:
                return
            await self._record_result(outgoing, status, reason)

        try:
            await self.parts.rooms.in_room_project(sender_root, update_sender)
        except (ValueError, RuntimeError, OSError):
            return

    async def sync_request_ai_messages(self, request):
        room_id = request.get("room_id")
        if not room_id:
            return
        ids = set(request.get("user_message_ids") or ())
        if request.get("user_message_id"):
            ids.add(request["user_message_id"])
        request_id = request.get("id")
        targets = [
            m for m in all_messages(self.core.state)
            if m.get("room_id") == room_id and is_incoming_ai_message(m)
            and (m["id"] in ids or any(
                d.get("request_id") == request_id or d.get("reply_request_id") == request_id
                for d in deliveries(m)))
        ]
        for message in targets:
            await self.sync_incoming_ai_message(message)

    async def sync_run_ai_messages(self, run_id):
        targets = [
            m for m in all_messages(self.core.state)
            if is_incoming_ai_message(m) and any(d.get("run_id") == run_id for d in deliveries(m))
        ]
        for message in targets:
            await self.sync_incoming_ai_message(message)

    async def record_ai_message(self, room_id, sender, model, target_id, target, target_model, text, *,
                                delivery_id, round_number, sender_effort=None,
                                source_target_id, resolved_target):
        async with self.parts.projects.switch_lock:
            projects = self.parts.projects
            settings = get_settings(self.core.state)
            room = check_ai_message_room(self.core.state, room_id)
            old = await self._existing_record(room_id, delivery_id, "out")
            if old:
                _check_repeat(old, room_id, sender, target, text, target_id, settings)
                return _result(old)
            source_root = self.core.root
            destination, row = resolved_target
            root, rid = destination
            common = dict(delivery_id=delivery_id, round=round_number, status="saved", reason="")
            if sender_effort is not None:
                common["sender_effort"] = sender_effort
            source = dict(common, direction="in", target_id=source_target_id,
                          project_root=source_root, room_id=room_id,
                          project=projects.message_project_name(source_root), room=room.get("title", ""),
                          agent=canonical_ai(sender), model=model)
            peer = dict(common, direction="out", target_id=target_id,
                        project_root=root, room_id=rid, project=row["project"],
                        room=row["room"], agent=canonical_ai(target), model=target_model)
            outgoing = ai_message_record(room_id, sender, model, target, text, peer)
            await self._append_record(outgoing)

            async def receive():
                existing = await self._existing_record(rid, delivery_id, "in")
                if existing:
                    _check_pair(outgoing, existing, source_root, settings)
                    return existing, False
                incoming = ai_message_record(rid, sender, model, target, text, source)
                await self._append_record(incoming)
                return incoming, True

            try:
                incoming, created = await self.parts.rooms.in_room_project(root, receive)
            except (ValueError, RuntimeError, OSError) as error:
                reason = str(error) or server_text(settings, "ai_message_failed")
                outgoing = await self._record_result(outgoing, "failed", reason)
                return _result(outgoing)
            if not created:
                record = incoming["ai_message"]
                outgoing = await self._record_result(outgoing, record["status"], record["reason"])
            return _result(outgoing, created, incoming["id"])
