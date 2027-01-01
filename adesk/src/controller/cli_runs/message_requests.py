from __future__ import annotations

import asyncio
import re
import uuid

from ...conversation import request_states
from ...conversation.basics import find_request, find_run
from ...identity import CLI_NAMES
from ...project.rooms_state import find_room
from ...storage.store_settings import get_settings, setting_value
from ...texts import server_text
from .request_channels import (
    MAX_REQUEST_BYTES, REQUEST_FAILED, REQUEST_REJECTED, fail_response, sanitize_request_error,
)


_AI_NAMES = {name.lower() for name in CLI_NAMES} | set(CLI_NAMES.values())
_FIELDS = {
    "list": (), "active": (), "search": ("query",),
    "send": ("target_id", "text"),
}


def _validate(data, settings):
    action = data.get("action")
    required = _FIELDS.get(action) if isinstance(action, str) else None
    allowed = {"kind", "action", *(required or ())}
    if action == "send":
        allowed.add("ai")
    if (required is None or data.keys() - allowed
            or any(not isinstance(data.get(k), str) or not data[k].strip() for k in required)):
        raise ValueError(server_text(settings, "ai_message_invalid"))
    if "ai" in data and (not isinstance(data["ai"], str) or data["ai"] not in _AI_NAMES):
        raise ValueError(server_text(settings, "identity_cli_invalid"))
    if "target_id" in data and not re.fullmatch("[0-9a-f]{10,64}", data["target_id"]):
        raise ValueError(server_text(settings, "ai_message_room"))
    if "text" in data and len(data["text"].encode("utf-8")) > MAX_REQUEST_BYTES:
        raise ValueError(server_text(settings, "managed_program_request_too_large"))
    return action


def _matches(row, query):
    return (any(query in (row[key] or "").casefold() for key in ("project", "room", "recipient", "pc"))
            or query == CLI_NAMES.get(row["recipient"]))


class MessageRequestsMixin:
    def handle_message_request(self, item):
        if item.closing or not item.channel.active:
            return fail_response(item.base, REQUEST_REJECTED,
                                 server_text(item.channel.settings, "managed_program_request_channel_closed"))
        asyncio.run_coroutine_threadsafe(self._respond_message(item), self.core.loop)

    async def _respond_message(self, item):
        try:
            with self.core.project_context(item.channel.project_root):
                response = await self._message_result(item)
        except ValueError as err:
            response = fail_response(item.base, REQUEST_REJECTED, sanitize_request_error(err))
        except Exception as err:
            response = fail_response(item.base, REQUEST_FAILED, sanitize_request_error(err))
        await asyncio.to_thread(item.respond, response)

    async def _message_result(self, item):
        channel, data = item.channel, item.data
        state = self.core.state
        settings = get_settings(state)
        request = find_request(state, channel.call_id)
        run = find_run(state, request.get("run_id")) if request else None
        if (not channel.active or not run or run.get("stopped_by_user") or run.get("status") not in request_states.ACTIVE
                or not self.parts.chat.request_input_open(request)
                or request.get("room_id") != channel.room_id or run.get("room_id") != channel.room_id):
            raise ValueError(server_text(settings, "managed_program_request_channel_closed"))
        room = find_room(state, channel.room_id)
        if (not room or room.get("hub") or room.get("archived") or room.get("deleted_at") is not None
                or setting_value(state, "deleted_at")):
            raise ValueError(server_text(settings, "ai_message_room"))
        if setting_value(state, "ai_messages", True) is False:
            raise ValueError(server_text(settings, "ai_messages_disabled"))
        action = _validate(data, settings)
        if action in ("list", "active", "search"):
            listing = await self.parts.chat.message_listing()
            rows = listing["rooms"]
            if action == "active":
                rows = [row for row in rows if row["running"]]
            elif action == "search":
                query = data["query"].strip().casefold()
                rows = [row for row in rows if _matches(row, query)]
            return dict(item.base, ok=True, status="listed", rooms=rows, errors=listing["errors"])

        delivery_id = uuid.uuid5(uuid.NAMESPACE_URL, f"{channel.call_id}/{item.entry.name}").hex
        result = await self.parts.chat.send_ai_message(
            room_id=channel.room_id, sender=request["agent_id"], source_request=request, source_run=run,
            delivery_id=delivery_id, text=data["text"], target_id=data.get("target_id"),
            target_ai=data.get("ai"),
        )
        record = result["ai_message"]
        if record["status"] in ("failed", "unknown"):
            return fail_response(item.base, REQUEST_FAILED, record["reason"])
        return dict(item.base, ok=True, status="sent", delivery_id=delivery_id, round=record["round"])
