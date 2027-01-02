from __future__ import annotations

import asyncio
import uuid
import weakref

from ...cli_runner import DEFAULT_ENGINE_EFFORTS, DEFAULT_ENGINE_MODELS
from ...conversation import request_states
from ...conversation.ai_messages import (
    MAX_AI_MESSAGE_CHAIN, PEER_ID_LENGTH, find_record, incoming_round,
)
from ...conversation.basics import all_messages, all_requests, all_runs, find_run, require_message
from ...conversation.delivery import refresh_followup
from ...conversation.routing import new_run
from ...identity import CLI_NAMES, canonical_ai, is_valid_agent_id
from ...project.room_recipient import card_profile, default_recipient, usable_agents
from ...storage.chat_record import deliveries
from ...storage.store_settings import get_settings, setting_value
from ...texts import server_text
from .. import state_edit
from ..core import now_iso
from .message_records import check_ai_message_room

_AI_ALIASES = {
    **{name.lower(): name for name in CLI_NAMES},
    "agy": "Antigravity",
}


def _normalize_ai_name(value, settings):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(server_text(settings, "identity_cli_invalid"))
    raw = value.strip()
    if is_valid_agent_id(raw):
        return canonical_ai(raw)
    name = _AI_ALIASES.get(raw.lower())
    if name is None:
        raise ValueError(server_text(settings, "identity_cli_invalid"))
    return name


def _usable_agent_by_name(settings, canonical_name):
    for agent in usable_agents(settings.get("agents")):
        if canonical_ai(agent["identity"]) == canonical_name:
            return agent
    return None


def _usable_agent_by_identity(settings, identity):
    for agent in usable_agents(settings.get("agents")):
        if agent["identity"] == identity:
            return agent
    return _usable_agent_by_name(settings, canonical_ai(identity))


def _agent_profile(agent, fallback_profiles, identity, canonical_name):
    profile = dict(fallback_profiles.get(identity) or {}) if fallback_profiles else {}
    model = (agent or {}).get("model") or profile.get("model") or DEFAULT_ENGINE_MODELS.get(canonical_name)
    effort = (agent or {}).get("effort") or profile.get("effort") or DEFAULT_ENGINE_EFFORTS.get(canonical_name)
    return dict(model=model, effort=effort)


def _room_profile(room, target_agent_id, app_agent, fallback_profiles):
    canonical_name = canonical_ai(target_agent_id)
    recipient = room.get("recipient") or {}
    if recipient.get("target") == target_agent_id:
        card = recipient.get("card")
        if card and app_agent:
            try:
                profile = card_profile(app_agent, card)
            except ValueError:
                profile = None
            if profile:
                return profile
        room_profile = (room.get("agent_profiles") or {}).get(target_agent_id) or {}
        if room_profile.get("model") and room_profile.get("effort"):
            return dict(model=room_profile["model"], effort=room_profile["effort"])
    return _agent_profile(app_agent, fallback_profiles, target_agent_id, canonical_name)


def incoming_target_profile(state, room, incoming, target_agent_id, settings, fallback_profiles):
    record = incoming["ai_message"]
    app_agent = _usable_agent_by_identity(settings, target_agent_id)
    target_canonical = canonical_ai(target_agent_id)
    if record["round"] >= 2:
        peer_key = (record["project_root"], record["room_id"], record["agent"])
        for message in reversed(state.get("messages", [])):
            if message.get("room_id") != room["id"] or message.get("sender") != target_agent_id:
                continue
            sent = message.get("ai_message")
            if (sent and sent.get("direction") == "out"
                    and (sent.get("project_root"), sent.get("room_id"), sent.get("agent")) == peer_key):
                fallback = _agent_profile(app_agent, fallback_profiles, target_agent_id, target_canonical)
                return dict(
                    model=message.get("model") or fallback["model"],
                    effort=sent.get("sender_effort") or fallback["effort"],
                )
    return _room_profile(room, target_agent_id, app_agent, fallback_profiles)


class MessageDeliveryMixin:
    def _find_live_target(self, room_id, target_agent_id, target_model):
        state = self.core.state
        runs = {r["id"]: r for r in all_runs(state) if r.get("room_id") == room_id}
        task_match = None
        chat_match = None
        chat_model_match = None
        for req in reversed(all_requests(state)):
            if req.get("room_id") != room_id or req.get("agent_id") != target_agent_id:
                continue
            run = runs.get(req.get("run_id"))
            if not run or run.get("queue_check_proposal_id") or run.get("stopped_by_user") or run.get("live_input_interrupting"):
                continue
            if not self._live_input_open(req["id"]):
                continue
            kind = req.get("kind")
            if kind == "task":
                if (req.get("status") == request_states.RUNNING
                        and run.get("status") == request_states.RUNNING
                        and not req.get("wave_delegated")
                        and task_match is None):
                    task_match = (run, req, "task")
            elif kind == "mention" and not req.get("task_relay") and not run.get("task_review_request_id"):
                active = req.get("status") == request_states.RUNNING and run.get("status") == request_states.RUNNING
                open_after = req.get("status") == request_states.COMPLETED
                if active or open_after:
                    if target_model and req.get("model") == target_model and chat_model_match is None:
                        chat_model_match = (run, req, "live")
                    elif chat_match is None:
                        chat_match = (run, req, "live")
        return task_match or chat_model_match or chat_match

    def _ai_message_send_lock(self, room_id):
        locks = self.__dict__.get("_ai_message_send_locks")
        if locks is None:
            locks = self._ai_message_send_locks = weakref.WeakValueDictionary()
        lock = locks.get(room_id)
        if lock is None:
            lock = asyncio.Lock()
            locks[room_id] = lock
        return lock

    async def send_ai_message(
        self,
        *,
        room_id,
        sender,
        target_id=None,
        target_ai=None,
        text,
        delivery_id=None,
        source_request=None,
        source_run=None,
    ):
        dispatch = None
        async with self._ai_message_send_lock(room_id):
            settings = get_settings(self.core.state)
            if setting_value(self.core.state, "ai_messages", True) is False:
                raise ValueError(server_text(settings, "ai_messages_disabled"))
            if not isinstance(text, str) or not text.strip():
                raise ValueError(server_text(settings, "ai_message_text_required"))
            if not is_valid_agent_id(sender):
                raise ValueError(server_text(settings, "identity_agent_missing", agent_id=sender))
            check_ai_message_room(self.core.state, room_id)

            source_root = self.core.root
            sender_canonical = canonical_ai(sender)
            if source_request is not None and source_run is None:
                source_run = find_run(self.core.state, source_request.get("run_id"))
            sender_agent = _usable_agent_by_identity(settings, sender)
            sender_fallback = _agent_profile(sender_agent, self.core.profiles, sender, sender_canonical)
            model = (source_request or {}).get("model") or sender_fallback["model"]
            effort = (source_request or {}).get("effort") or sender_fallback["effort"]
            delivery_id = delivery_id or uuid.uuid4().hex

            existing = await self._existing_record(room_id, delivery_id, "out")
            if existing:
                return dict(created=False, message_id=existing["id"], incoming_id=None,
                            ai_message=dict(existing["ai_message"]))

            recorded_or_dispatch = await self._prepare_ai_send(
                room_id=room_id, source_root=source_root, sender=sender,
                sender_canonical=sender_canonical, model=model, effort=effort,
                target_id=target_id, target_ai=target_ai, text=text,
                delivery_id=delivery_id, source_run=source_run, settings=settings,
            )
            if "result" in recorded_or_dispatch:
                return recorded_or_dispatch["result"]
            dispatch = recorded_or_dispatch.get("dispatch")
        if "peer_dispatch" in recorded_or_dispatch:
            return await self._dispatch_peer(*recorded_or_dispatch["peer_dispatch"])
        return await self._dispatch_recorded(**dispatch)

    async def _prepare_ai_send(
        self,
        *,
        room_id,
        source_root,
        sender,
        sender_canonical,
        model,
        effort,
        target_id,
        target_ai,
        text,
        delivery_id,
        source_run,
        settings,
    ):
        if not isinstance(target_id, str) or not target_id.strip():
            raise ValueError(server_text(settings, "ai_message_target_required"))
        listing, targets = await self.parts.projects.message_room_catalog()
        destination = targets.get(target_id)
        row = next((r for r in listing["rooms"] if r["target_id"] == target_id), None)
        peer = None
        if not destination and len(target_id) == PEER_ID_LENGTH:
            peer, row, destination = await self._peer_destination(target_id, settings)
        if not destination or not row:
            raise ValueError(server_text(settings, "ai_message_room"))
        dest_root, dest_room_id = destination

        if target_ai is not None and str(target_ai).strip():
            target_canonical = _normalize_ai_name(target_ai, settings)
        else:
            fallback_target = row.get("recipient")
            if not fallback_target and not peer:
                fallback_target = (default_recipient(settings) or {}).get("target", "").split("(", 1)[0]
            if not fallback_target:
                raise ValueError(server_text(settings, "project_recipient_unavailable"))
            target_canonical = _normalize_ai_name(fallback_target, settings)

        if not peer:
            target_agent = _usable_agent_by_name(settings, target_canonical)
            if target_agent is None:
                raise ValueError(server_text(settings, "project_recipient_unavailable"))
            target_agent_id = target_agent["identity"]

        if (dest_root, dest_room_id, target_canonical) == (source_root, room_id, sender_canonical):
            raise ValueError(server_text(settings, "ai_message_self"))

        round_number = incoming_round(self.core.state, source_run) + 1
        if round_number > MAX_AI_MESSAGE_CHAIN:
            raise ValueError(server_text(settings, "ai_message_limit", max_count=MAX_AI_MESSAGE_CHAIN))

        if peer:
            return await self._prepare_peer(
                peer, row, room_id, sender, model, target_canonical, text, delivery_id,
                round_number, targets, sender_effort=effort)
        source_target_id = next((tid for tid, pair in targets.items() if pair == (source_root, room_id)), None)
        if not source_target_id:
            raise ValueError(server_text(settings, "ai_message_room"))
        target_profile = _agent_profile(target_agent, self.core.profiles, target_agent_id, target_canonical)
        recorded = await self.record_ai_message(
            room_id, sender, model, target_id, target_agent_id, target_profile["model"], text,
            delivery_id=delivery_id, round_number=round_number, sender_effort=effort,
            source_target_id=source_target_id, resolved_target=(destination, row),
        )
        if not recorded["created"]:
            return dict(result=recorded)
        return dict(dispatch=dict(
            source_room_id=room_id,
            delivery_id=delivery_id,
            dest_root=dest_root,
            dest_room_id=dest_room_id,
            incoming_id=recorded["incoming_id"],
            target_agent_id=target_agent_id,
            settings=settings,
        ))

    async def _dispatch_recorded(self, *, source_room_id, delivery_id, dest_root, dest_room_id,
                                 incoming_id, target_agent_id, settings):
        try:
            await self.parts.rooms.in_room_project(
                dest_root,
                lambda: self._deliver_in_target_room(
                    dest_root, dest_room_id, incoming_id, target_agent_id, app_settings=settings,
                ),
            )
        except (ValueError, RuntimeError, OSError) as err:
            reason = str(err) or server_text(settings, "ai_message_failed")
            outgoing = find_record(all_messages(self.core.state), delivery_id, "out")
            if outgoing and outgoing["room_id"] == source_room_id:
                outgoing = await self._record_result(outgoing, "failed", reason)
                return dict(created=False, message_id=outgoing["id"], incoming_id=incoming_id,
                            ai_message=dict(outgoing["ai_message"]))
            raise
        outgoing = find_record(all_messages(self.core.state), delivery_id, "out")
        return dict(created=True, message_id=outgoing["id"], incoming_id=incoming_id,
                    ai_message=dict(outgoing["ai_message"]))

    async def _deliver_in_target_room(self, dest_root, dest_room_id, incoming_id, target_agent_id, *, app_settings):
        room = check_ai_message_room(self.core.state, dest_room_id)
        incoming = require_message(self.core.state, incoming_id)
        if incoming.get("deliveries"):
            return
        profile = incoming_target_profile(
            self.core.state, room, incoming, target_agent_id, app_settings, self.core.profiles)
        live = self._find_live_target(dest_room_id, target_agent_id, profile["model"])
        if live is not None:
            run, req, kind = live
            item = dict(agent_id=target_agent_id, run_id=run["id"], request_id=req["id"],
                        kind=kind, status="queued", reason="unsupported", delivery_id=None)

            def attach_live(candidate):
                current = require_message(candidate, incoming_id)
                if current.get("deliveries"):
                    return state_edit.SKIP
                current["run_id"] = run["id"]
                current["deliveries"] = [item]
                if kind == "live":
                    refresh_followup(candidate, find_run(candidate, run["id"]))

            await state_edit.edit_async(self.core, attach_live, rooms=(dest_room_id,))
            await self.deliver_live_target(incoming_id, item)
            updated = require_message(self.core.state, incoming_id)
            delivered = deliveries(updated, agent_id=target_agent_id)
            if delivered and delivered[0]["status"] in ("same_turn", "next_turn", "completed"):
                return
            current_run = find_run(self.core.state, run["id"]) if delivered else None
            if kind == "live" and current_run and not current_run.get("stopped_by_user"):
                if current_run["id"] in self.core.tasks or delivered[0]["kind"] == "new":
                    return
            room = check_ai_message_room(self.core.state, dest_room_id)

        created = {}

        def attach_new(candidate):
            current = require_message(candidate, incoming_id)
            target_room = check_ai_message_room(candidate, dest_room_id)
            existing_items = deliveries(current, agent_id=target_agent_id)
            if existing_items and existing_items[0]["status"] in ("same_turn", "next_turn", "completed"):
                return state_edit.SKIP
            run = new_run(target_room, current["text"], [target_agent_id], {target_agent_id: profile},
                          target_agent_id, now_iso(), None)
            candidate.setdefault("runs", []).append(run)
            current["run_id"] = run["id"]
            current["deliveries"] = [dict(
                agent_id=target_agent_id, run_id=run["id"], request_id=None,
                kind="new", status="queued", reason="", delivery_id=None,
            )]
            created["run_id"] = run["id"]

        await state_edit.edit_async(self.core, attach_new, rooms=(dest_room_id,))
        run_id = created.get("run_id")
        if run_id:
            self.core.tasks[run_id] = self.core.create_project_task(self.drive(run_id), root=dest_root)
