from __future__ import annotations

import asyncio
import contextvars
import hashlib
import re

from ...conversation.ai_messages import MAX_AI_MESSAGE_CHAIN, PEER_ID_LENGTH, find_record
from ...conversation.basics import all_messages, require_message
from ...identity import canonical_ai, is_valid_agent_id
from ...remote.peer_messages import CLOSED, INVALID, LARGE, UNKNOWN, page
from ...storage.chat_record import ai_message_record
from ...storage.store_settings import get_settings
from ...texts import server_text
from .message_delivery import _agent_profile, _usable_agent_by_name
from .message_records import check_ai_message_room, _result


def _remote_id(identity, local):
    return hashlib.sha256(f"{identity}/{local}".encode()).hexdigest()[:PEER_ID_LENGTH]


def _local_id(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{10,64}", value) and len(value) % 2 == 0


def _reason(settings, result):
    key = result.get("error")
    if key not in (CLOSED["error"], INVALID["error"], LARGE["error"], UNKNOWN["error"],
                   "ai_message_room", "project_recipient_unavailable", "ai_message_conflict"):
        key = "ai_message_failed"
    return server_text(settings, key)


class PeerDeliveryMixin:
    async def _peer_rows(self, errors=None):
        peers = list(self.parts.remote.peers.connected().values())
        batches = await asyncio.gather(*(peer.rooms() for peer in peers))
        unavailable = self.parts.remote.connected_pc_names() if errors is not None else []
        for peer, batch in zip(peers, batches):
            if batch is None or not peer.active():
                if peer.name not in unavailable:
                    unavailable.append(peer.name)
                continue
            if peer.name in unavailable:
                unavailable.remove(peer.name)
            for row in batch:
                yield peer, row, _remote_id(peer.identity, row["target_id"])
        if errors is not None:
            reason = server_text(get_settings(self.core.state), "remote_messages_closed")
            errors.extend(dict(pc=name, reason=reason) for name in unavailable)

    async def message_listing(self):
        listing = await self.parts.projects.list_message_rooms()
        name = self.parts.remote.targets.name()
        for row in listing["rooms"]:
            row["pc"] = name
        async for peer, row, target in self._peer_rows(listing["errors"]):
            listing["rooms"].append(dict(row, target_id=target, pc=peer.name))
        return listing

    async def _peer_destination(self, target_id, settings):
        async for peer, row, target in self._peer_rows():
            if target_id == target:
                return peer, row, ("pc:" + peer.identity, row["target_id"])
        raise ValueError(server_text(settings, "remote_messages_closed"))

    async def _prepare_peer(self, peer, row, room_id, sender, model, target, text, delivery_id,
                            round_number, targets, *, sender_effort=None):
        settings = get_settings(self.core.state)
        source = next((tid for tid, pair in targets.items() if pair == (self.core.root, room_id)), None)
        if not source:
            raise ValueError(server_text(settings, "ai_message_room"))
        destination = row["target_id"]
        profile = await peer.request(dict(op="resolve", target=destination, agent=target))
        identity = profile.get("identity")
        if (not is_valid_agent_id(identity) or canonical_ai(identity) != target
                or not isinstance(profile.get("model"), str)):
            raise ValueError(_reason(settings, profile))
        room = check_ai_message_room(self.core.state, room_id)
        record = dict(delivery_id=delivery_id, round=round_number,
                      target_id=_remote_id(peer.identity, destination), status="saved", reason="",
                      direction="out", pc=peer.name, project_root="pc:" + peer.identity,
                      room_id=destination, project=row["project"], room=row["room"], agent=target,
                      model=profile["model"])
        if sender_effort is not None:
            record["sender_effort"] = sender_effort
        data = dict(op="send", source=source, target=destination, agent=target,
                    project=self.parts.projects.message_project_name(self.core.root), room=room.get("title", ""),
                    sender=sender, model=model, text=text, delivery_id=delivery_id,
                    round=round_number)
        outgoing = ai_message_record(room_id, sender, model, identity, text, record)
        await self._append_record(outgoing)
        self._pending_peer[self.core.root, delivery_id] = peer
        if self._peer_watcher is None or self._peer_watcher.done():
            self._peer_watcher = contextvars.Context().run(asyncio.create_task, self._watch_peer_results())
        return dict(peer_dispatch=(peer, outgoing, data))

    async def _watch_peer_results(self):
        while self._pending_peer and not self.core.closed:
            await asyncio.sleep(0.25)
            for key, peer in tuple(self._pending_peer.items()):
                if peer.active() or self._pending_peer.get(key) is not peer:
                    continue
                root, delivery_id = key
                try:
                    async with self.parts.projects.switch_lock:
                        await self.parts.rooms.in_room_project(
                            root, lambda: self._end_peer_delivery(peer, delivery_id))
                except (ValueError, RuntimeError, OSError) as error:
                    self.core.events.put(dict(type="ERROR", error=str(error)))
                finally:
                    self._pending_peer.pop(key, None)

    async def _end_peer_delivery(self, peer, delivery_id):
        outgoing = find_record(all_messages(self.core.state), delivery_id, "out")
        if not outgoing:
            return
        record = outgoing["ai_message"]
        if record["project_root"] == "pc:" + peer.identity and record["status"] in ("saved", "queued"):
            await self._record_result(outgoing, "unknown", _reason(get_settings(self.core.state), UNKNOWN))

    async def _dispatch_peer(self, peer, outgoing, data):
        result = await peer.request(data)
        status = result.get("status")
        if status not in ("saved", "queued", "delivered", "failed", "unknown"):
            status = "unknown" if result == UNKNOWN else "failed"
        reason = ""
        if status in ("failed", "unknown"):
            reason = _reason(get_settings(self.core.state), UNKNOWN if status == "unknown" else result)
        updated = await self._record_result(outgoing, status, reason)
        if updated["ai_message"]["status"] not in ("saved", "queued"):
            self._pending_peer.pop((self.core.root, data["delivery_id"]), None)
        return _result(updated, status not in ("failed", "unknown"), result.get("incoming_id"))

    async def receive_peer_message(self, peer, data):
        op = data.get("op")
        if op not in ("list", "resolve", "send", "status") or not peer.active():
            return INVALID
        listing, targets = await self.parts.projects.message_room_catalog()
        if not peer.active():
            return CLOSED
        if op == "list":
            return page(listing["rooms"], data.get("offset")) if set(data) == {"op", "offset"} else INVALID
        target = data.get("target")
        if not _local_id(target) or target not in targets:
            return {"error": "ai_message_room"}
        root, rid = targets[target]
        if op == "status":
            return await self.parts.rooms.in_room_project(root, lambda: self._peer_status(peer, data, rid))
        settings = get_settings(self.core.state)
        agent = _usable_agent_by_name(settings, data.get("agent"))
        if agent is None:
            return {"error": "project_recipient_unavailable"}
        identity = agent["identity"]
        profile = _agent_profile(agent, self.core.profiles, identity, data["agent"])
        if op == "resolve":
            return dict(identity=identity, model=profile["model"])
        required = {"op", "target", "source", "agent", "sender", "model", "text", "project", "room",
                    "delivery_id", "round"}
        if (set(data) != required or not _local_id(data["source"])
                or not is_valid_agent_id(data["sender"]) or type(data["round"]) is not int
                or not 1 <= data["round"] <= MAX_AI_MESSAGE_CHAIN):
            return INVALID
        return await self.parts.rooms.in_room_project(
            root, lambda: self._accept_peer(peer, data, rid, identity))

    async def _accept_peer(self, peer, data, rid, identity):
        delivery = data["delivery_id"]
        source_root = "pc:" + peer.identity
        async with self._ai_message_send_lock(rid):
            check_ai_message_room(self.core.state, rid)
            old = await self._existing_record(rid, delivery, "in")
            if old:
                prior = old["ai_message"]
                if (prior["project_root"] != source_root or prior["room_id"] != data["source"]
                        or old["room_id"] != rid or old["text"] != data["text"]
                        or old["sender"] != data["sender"] or old["target"] != identity
                        or prior["round"] != data["round"]):
                    return {"error": "ai_message_conflict"}
                return dict(status=prior["status"], incoming_id=old["id"])
            record = dict(direction="in", pc=peer.name, project_root=source_root, room_id=data["source"],
                          target_id=_remote_id(peer.identity, data["source"]), status="saved", reason="",
                          agent=canonical_ai(data["sender"]),
                          **{key: data[key] for key in ("delivery_id", "round", "project", "room", "model")})
            incoming = ai_message_record(rid, data["sender"], data["model"], identity, data["text"], record)
            if not peer.active():
                return CLOSED
            try:
                await self._append_record(incoming, active=peer.active)
            except ConnectionAbortedError:
                return CLOSED
        await self._deliver_in_target_room(self.core.root, rid, incoming["id"], identity,
                                           app_settings=get_settings(self.core.state))
        current = require_message(self.core.state, incoming["id"])
        return dict(status=current["ai_message"]["status"], incoming_id=incoming["id"])

    async def _peer_status(self, peer, data, rid):
        outgoing = find_record(all_messages(self.core.state), data.get("delivery_id"), "out")
        if (not outgoing or outgoing["room_id"] != rid or not peer.active()
                or outgoing["ai_message"]["project_root"] != "pc:" + peer.identity
                or data.get("status") not in ("delivered", "unknown", "failed")):
            return INVALID
        reason = ""
        if data["status"] != "delivered":
            reason = _reason(get_settings(self.core.state), UNKNOWN if data["status"] == "unknown" else {})
        await self._record_result(outgoing, data["status"], reason)
        self._pending_peer.pop((self.core.root, data["delivery_id"]), None)
        return {"ok": True}

    def _notify_peer(self, record):
        peer = self.parts.remote.peers.connected().get(record["project_root"].removeprefix("pc:"))
        if peer and record["status"] in ("delivered", "unknown", "failed"):
            data = dict(op="status", target=record["room_id"], delivery_id=record["delivery_id"],
                        status=record["status"])
            self.core.create_project_task(peer.request(data))
