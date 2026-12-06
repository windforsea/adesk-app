# -*- coding: utf-8 -*-
from __future__ import annotations

from ...conversation import request_states
import asyncio
from copy import deepcopy

from ...texts import server_text

from ...conversation import resolve_mentions
from ...project.rooms_state import find_room, require_room, set_active_room_id
from ...storage.store_settings import state_settings
from .. import state_edit
from ...identity import find_agent
from .quote_sources import resolve_quote_sources


class ChatDiscussionPart:
    PART_DEPENDENCIES = ("chat", "hub", "rooms")

    def __init__(self, core, parts):
        self.core = core
        self.parts = parts

    def preview_discussion_participants(self, payload):
        return self.core.call(self._preview_discussion_participants(payload))

    @staticmethod
    def _participant_allowed(settings, agent):
        return bool(agent and agent.get("installed") and agent.get("chat_enabled")
                    and (settings.get("antigravity_allowed", False) or agent.get("name") != "Antigravity"))

    async def _preview_discussion_participants(self, payload):
        if not isinstance(payload, dict) or not isinstance(payload.get("text"), str):
            raise ValueError(server_text(None, "chat_text_invalid"))
        settings = state_settings(self.core.state)
        candidates = [a["identity"] for a in settings["agents"] if self._participant_allowed(settings, a)]
        participants = resolve_mentions(payload["text"], settings.get("worker") or "사용자", candidates)
        return {"ok": True, "participants": participants}

    def start_discussion(self, payload):
        return self.core.call(self._start_discussion(payload))

    async def _start_discussion(self, payload):
        self.core.assert_ready()
        payload = dict(payload)
        room = find_room(self.core.state, payload.get("room_id"))
        if room is None:
            raise ValueError(server_text(None, "chat_room_missing"))
        if room.get("deleted_at") is not None:
            raise ValueError(server_text(None, "chat_discussion_room_deleted"))
        self.parts.hub.assert_input_allowed(room)
        attachment_ids = payload.get("attachment_ids", [])
        existing = next((m for m in self.core.state["messages"] if payload.get("client_message_id")
                         and m.get("client_message_id") == payload["client_message_id"]), None)
        if "quoted_message_ids" in payload:
            if (existing is not None
                    and payload.get("quoted_message_ids") == existing.get("input_payload", {}).get("quoted_message_ids")
                    and "quoted_messages" in existing.get("input_payload", {})):
                payload["quoted_messages"] = deepcopy(existing["input_payload"]["quoted_messages"])
            else:
                payload["quoted_messages"] = await resolve_quote_sources(
                    self.core, payload, self.parts.hub.prompt_state)
        attachments = []
        if existing is not None:
            if attachment_ids and existing.get("deleted_at"):
                raise ValueError(server_text(None, "chat_attachment_deleted"))
            if attachment_ids != [a["id"] for a in existing.get("attachments", [])]:
                raise ValueError(server_text(None, "chat_discussion_attachment_conflict"))
        elif "attachment_ids" in payload:
            attachments = self.parts.rooms.attachment_store().resolve_pending(self.core.state, room["id"], attachment_ids)
        if existing is None:
            settings = state_settings(self.core.state)
            if not settings.get("antigravity_allowed", False):
                for identity in payload.get("participants") or []:
                    agent = find_agent(settings["agents"], identity)
                    if (agent and agent.get("name") == "Antigravity") or str(identity).startswith("Antigravity("):
                        raise ValueError(server_text(None, "chat_discussion_ai_unavailable", identity=identity))
        candidate = deepcopy(self.core.state)
        set_active_room_id(candidate, room["id"])
        run = self.core.engine.start_discussion(candidate, payload)
        if existing is not None:
            return {"ok": True, "run_id": run["id"]}
        if attachments:
            message = next(m for m in candidate["messages"] if m.get("run_id") == run["id"]
                           and m.get("request_id") is None)
            message["attachments"] = deepcopy(attachments)
        saved_room = require_room(candidate, room["id"])
        saved_room["participants"] = deepcopy(run["participants"])
        saved_room["agent_profiles"] = deepcopy(run.get("agent_profiles", {}))
        state_edit.put(self.core, candidate, project=True, rooms=[room["id"]])
        if attachments and message.get("created_at"):
            self.parts.rooms.attachment_store().mark_sent(
                room["id"], [a["id"] for a in attachments], message["created_at"])
        if run["status"] in request_states.ACTIVE and run["id"] not in self.core.tasks:
            self.core.tasks[run["id"]] = self.core.create_project_task(self.parts.chat.drive(run["id"]))
        return {"ok": True, "run_id": run["id"]}

    def validate_participants(self, participants):
        if not isinstance(participants, list) or not participants or len(set(participants)) != len(participants):
            raise ValueError(server_text(None, "chat_discussion_participants"))
        settings = state_settings(self.core.state)
        agents = settings["agents"]
        for identity in participants:
            agent = find_agent(agents, identity)
            if not self._participant_allowed(settings, agent):
                raise ValueError(server_text(None, "chat_discussion_ai_unavailable", identity=identity))
