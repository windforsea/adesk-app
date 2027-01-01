from __future__ import annotations

import asyncio
import hashlib
import re
import select
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass

from ...remote import client
from ...remote.peer_messages import CLOSED, INVALID, UNKNOWN, Inbox
from ...storage.store_settings import get_settings

HOST_ID_PREFIX = "adesk-remote-host:"


def host_id(device):
    return hashlib.sha256((HOST_ID_PREFIX + device).encode("utf-8")).hexdigest()[:16]


@dataclass
class Peer:
    identity: str
    name: str
    active: Callable[[], bool]
    send: Callable[[dict], dict]

    async def request(self, data):
        if not self.active():
            return CLOSED
        return await asyncio.to_thread(self.send, data)

    async def rooms(self):
        rows = []
        while True:
            result = await self.request(dict(op="list", offset=len(rows)))
            batch = result.get("rooms")
            if not isinstance(batch, list) or result.get("more") and not batch:
                return None
            for row in batch:
                if (not isinstance(row, dict) or not isinstance(row.get("target_id"), str)
                        or not re.fullmatch("[a-f0-9]{10,64}", row["target_id"])
                        or len(row["target_id"]) % 2
                        or row.keys() - {"target_id", "project", "room", "recipient", "usable_agents",
                                         "last_activity", "running", "plan", "steps"}
                        or "recipient" not in row
                        or not all(isinstance(row.get(k), str) for k in ("project", "room"))
                        or not isinstance(row.get("usable_agents"), list)
                        or row.get("recipient") is not None and not isinstance(row["recipient"], str)
                        or type(row.get("running")) is not bool):
                    return None
            rows.extend(batch)
            if not result.get("more"):
                return rows if self.active() else None


class PeerMessages:
    def __init__(self, core, devices, receive):
        self.core = core
        self.devices = devices
        self.receive = receive
        self.inbox = Inbox()
        self.outbound = None
        self.lock = threading.RLock()

    def enabled(self):
        settings = get_settings(self.core.state)
        return (not self.core.closed and settings.get("ai_messages", True) is True
                and settings.get("ai_messages_remote") is True)

    def refresh(self):
        if not self.enabled():
            self.inbox.close()
            self.disconnect()

    def disconnect(self, session=None):
        with self.lock:
            current = self.outbound
            if not current or session is not None and current[0] is not session:
                return
            self.outbound = None
        source, port, key = current
        threading.Thread(target=client.peer, args=(port, source.token, key, "close"), daemon=True).start()

    def follow(self, session):
        while not session.closed.is_set():
            if not self.enabled() or not session.forward.alive() or not session.host_id:
                session.closed.wait(0.3)
                continue
            current = session, session.forward.local_port, uuid.uuid4().hex
            with self.lock:
                if session.closed.is_set() or not self.enabled():
                    continue
                self.outbound = current
            peer = self._outgoing(current)
            while peer.active():
                result = client.peer(current[1], session.token, current[2], "poll")
                if "error" in result:
                    break
                if "key" in result and peer.active():
                    threading.Thread(target=self._answer, args=(current, peer, result), daemon=True).start()
            with self.lock:
                if self.outbound is current:
                    self.outbound = None
            session.closed.wait(0.5)

    def _outgoing(self, current):
        session, port, key = current

        def active():
            return (self.outbound is current and not session.closed.is_set() and self.enabled()
                    and session.forward.local_port == port and session.forward.alive())

        def send(data):
            return client.peer(port, session.token, key, "request", data=data) if active() else CLOSED

        return Peer(session.host_id, session.title, active, send)

    def _answer(self, current, peer, job):
        session, port, key = current
        result = self._receive(peer, job.get("data"))
        if peer.active():
            client.peer(port, session.token, key, "result", key=job["key"], result=result)

    def _incoming(self, device, session):
        def active():
            return self.enabled() and self.inbox.active().get(device) == session

        def send(data):
            return self.inbox.request(device, session, data) if active() else CLOSED

        return Peer(host_id(device), self.devices.name_of(device) or "PC", active, send)

    def connected(self):
        if not self.enabled():
            return {}
        peers = [self._incoming(device, key) for device, key in self.inbox.active().items()]
        current = self.outbound
        if current:
            peers.append(self._outgoing(current))
        return {peer.identity: peer for peer in peers if peer.active()}

    def _receive(self, peer, data):
        if not peer.active():
            return CLOSED
        if not isinstance(data, dict):
            return INVALID
        try:
            return self.core.call(self.receive(peer, data), timeout=10, cancel_on_timeout=True)
        except (ValueError, KeyError, TypeError, AttributeError):
            return INVALID
        except (OSError, RuntimeError, asyncio.CancelledError):
            return UNKNOWN

    def handle(self, device, body, connection):
        session = body.get("session")
        if not isinstance(session, str) or not re.fullmatch("[0-9a-f]{32}", session):
            return INVALID
        action = body.get("action")
        if action == "close":
            self.inbox.close(device, session)
            return {"ok": True}
        if not self.enabled():
            return CLOSED
        if action == "poll":
            return self.inbox.poll(device, session, lambda: self.enabled() and not select.select([connection], [], [], 0)[0])
        if action == "result":
            return self.inbox.finish(device, session, body.get("key"), body.get("result"))
        if action == "request":
            return self._receive(self._incoming(device, session), body.get("data"))
        return INVALID
