from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass, field
import hmac
import secrets
from urllib.parse import urlsplit

from ..texts import server_text
from . import invite, protocol


_DISCONNECTED = (OSError, EOFError, TimeoutError, protocol.ProtocolError)
MAX_PEER_QUEUE_BYTES = 16 * 1024 * 1024
_REJECTION_KEYS = {
    "auth": "hub_auth_failed",
    "repo": "hub_repo_mismatch",
    "invalid": "hub_protocol_invalid",
    "forbidden": "hub_delete_forbidden",
}


class HubHostError(RuntimeError):
    pass


@dataclass(eq=False)
class _Peer:
    reader: asyncio.StreamReader
    writer: asyncio.StreamWriter
    participant: dict = field(default_factory=dict)
    outgoing: deque = field(default_factory=deque)
    bulk: deque = field(default_factory=deque)
    queued_bytes: int = 0
    ready: asyncio.Event = field(default_factory=asyncio.Event)
    space: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task | None = None

    def put(self, line, *, bulk=False):
        if self.writer.is_closing():
            return
        size = len(line)
        if self.queued_bytes + size > MAX_PEER_QUEUE_BYTES:
            self.stop("queue_full")
            return
        (self.bulk if bulk else self.outgoing).append(line)
        self.queued_bytes += size
        self.ready.set()

    def pop(self):
        queue = self.outgoing or self.bulk
        if not queue:
            return None
        line = queue.popleft()
        self.queued_bytes -= len(line)
        self.space.set()
        return line

    async def put_chunk(self, line):
        while not self.writer.is_closing():
            if self.queued_bytes + len(line) <= MAX_PEER_QUEUE_BYTES:
                self.put(line, bulk=True)
                return True
            self.space.clear()
            await self.space.wait()
        return False

    def stop(self, reason):
        self.outgoing.clear()
        self.bulk.clear()
        self.queued_bytes = 0
        if not self.writer.is_closing():
            self.writer.write(protocol.encode_packet({"type": "bye", "reason": reason}))
            self.writer.close()
        self.space.set()


@dataclass
class _Room:
    code: str
    repo: dict
    base_commit: str
    history: dict
    deleted: set
    seq: int
    read_attachment: object = None
    peers: dict = field(default_factory=dict)

    def participants(self):
        return [peer.participant for peer in self.peers.values()]


def _public_remote(url):
    if url.lower().startswith(("http://", "https://")):
        parts = urlsplit(url)
        return parts._replace(netloc=parts.netloc.rsplit("@", 1)[-1]).geturl()
    return url


class HubHost:
    def __init__(self, host_name, *, port=0, on_base_updated=None, settings=None,
                 ping_interval=protocol.PING_INTERVAL, idle_timeout=protocol.IDLE_TIMEOUT):
        self._host_name = host_name
        self._requested_port = port
        self._on_base_updated = on_base_updated
        self._settings = settings
        self._ping_interval = ping_interval
        self._idle_timeout = idle_timeout
        self._server = None
        self._rooms = {}
        self._peers = set()
        self._answers = set()
        self._lock = asyncio.Lock()

    @property
    def port(self):
        return self._server.sockets[0].getsockname()[1] if self._server else None

    async def add_room(self, room_id, *, code, base, remote_url, root_commit, base_commit,
                       messages=(), deleted_ids=(), read_attachment=None):
        code = invite.normalize_code(code)
        repo = protocol.validate_packet(
            dict(type="repo_info", base=base, remote_url=_public_remote(remote_url), root_commit=root_commit),
            from_host=True,
        )
        welcome = protocol.validate_packet(
            dict(type="welcome", version=protocol.VERSION, host_name=self._host_name, base=base,
                 base_commit=base_commit, last_seq=0, deleted_ids=list(deleted_ids), participants=[]),
            from_host=True,
        )
        restored = sorted(
            (protocol.validate_packet(dict(item, type="message"), from_host=True) for item in messages),
            key=lambda item: item["seq"],
        )
        history = {item["message"]["id"]: item for item in restored}
        room = _Room(code, repo, base_commit, history, set(welcome["deleted_ids"]),
                     restored[-1]["seq"] if restored else 0, read_attachment)
        async with self._lock:
            if room_id in self._rooms:
                raise HubHostError(server_text(self._settings, "hub_room_exists", name=room_id))
            if any(room.code == other.code for other in self._rooms.values()):
                raise HubHostError(server_text(self._settings, "hub_code_in_use"))
            if self._server is None:
                try:
                    self._server = await asyncio.start_server(
                        self._accept, protocol.LOOPBACK, self._requested_port, limit=protocol.MAX_LINE,
                    )
                except OSError as exc:
                    raise HubHostError(server_text(
                        self._settings, "hub_port_unavailable", port=self._requested_port,
                    )) from exc
            self._rooms[room_id] = room
            return self.port

    async def remove_room(self, room_id):
        async with self._lock:
            room = self._rooms.pop(room_id, None)
            if self._rooms and room:
                await self._disconnect(tuple(room.peers.values()), "room_closed")
            elif not self._rooms:
                await self._stop("room_closed")

    async def rotate_code(self, room_id):
        async with self._lock:
            room = self._rooms[room_id]
            codes = {other.code for other in self._rooms.values()}
            code = invite.new_code()
            while code in codes:
                code = invite.new_code()
            room.code = code
            peers = tuple(room.peers.values())
            room.peers.clear()
            await self._disconnect(peers, "code_changed")
            return code

    async def close(self):
        async with self._lock:
            self._rooms.clear()
            await self._stop("host_closed")

    async def _stop(self, reason):
        server, self._server = self._server, None
        for task in tuple(self._answers):
            task.cancel()
        if server:
            server.close()
            await self._disconnect(tuple(self._peers), reason)
            await server.wait_closed()

    async def _disconnect(self, peers, reason):
        for peer in peers:
            peer.stop(reason)
        await asyncio.gather(*(peer.task for peer in peers))

    def _accept(self, reader, writer):
        if self._server is None:
            writer.close()
            return
        peer = _Peer(reader, writer)
        self._peers.add(peer)
        peer.task = asyncio.create_task(self._serve(peer))

    async def _send(self, peer, packet):
        await protocol.write_line(
            peer.writer, protocol.encode_packet(packet, settings=self._settings), self._idle_timeout,
        )

    def _reject(self, code, *, version=None):
        if code == "version":
            message = server_text(self._settings, "hub_version_mismatch", host=protocol.VERSION, local=version)
        else:
            message = server_text(self._settings, _REJECTION_KEYS[code])
        return dict(type="reject", code=code, message=message)

    async def _authenticate(self, peer):
        nonce = secrets.token_hex(16)
        await self._send(peer, dict(type="challenge", version=protocol.VERSION, nonce=nonce))
        packet = await protocol.read_packet(peer.reader, self._idle_timeout)
        version = packet.get("version")
        if packet.get("type") == "hello" and type(version) is int and version != protocol.VERSION:
            await self._send(peer, self._reject("version", version=version))
            return None
        try:
            hello = protocol.validate_packet(packet, from_host=False)
            if hello["type"] != "hello":
                raise protocol.ProtocolError()
        except protocol.ProtocolError:
            await self._send(peer, self._reject("invalid"))
            return None

        for room_id, room in self._rooms.items():
            if hmac.compare_digest(hello["mac"], protocol.authentication_mac(room.code, nonce)):
                if hello["purpose"] == "repo_info":
                    await self._send(peer, room.repo)
                    return None
                if hello["root_commit"] == room.repo["root_commit"]:
                    return room_id, room, hello
                await self._send(peer, self._reject("repo"))
                return None
        await self._send(peer, self._reject("auth"))
        return None

    async def _serve(self, peer):
        try:
            authenticated = await self._authenticate(peer)
            if authenticated is not None and not peer.writer.is_closing():
                await self._join(peer, *authenticated)
        except _DISCONNECTED:
            pass
        finally:
            peer.space.set()
            await protocol.close_stream(peer.writer, self._idle_timeout)
            self._peers.discard(peer)

    async def _join(self, peer, room_id, room, hello):
        pc_id = hello["pc_id"]
        previous = room.peers.get(pc_id)
        peer.participant = dict(pc_id=pc_id, name=hello["name"], ai=hello["ai"], online=True,
                                running=[], card=hello["card"], branch=None)
        members = room.peers | {pc_id: peer}
        participants = [member.participant for member in members.values()]
        welcome = dict(type="welcome", version=protocol.VERSION, host_name=self._host_name,
                       base=room.repo["base"], base_commit=room.base_commit, last_seq=room.seq,
                       deleted_ids=sorted(room.deleted), participants=participants)
        try:
            first_line = protocol.encode_packet(welcome, settings=self._settings)
        except protocol.LineTooLong:
            await self._send(peer, self._reject("invalid"))
            return
        if previous:
            previous.stop("replaced")
        room.peers[pc_id] = peer
        tasks = []
        try:
            history = tuple(item for item in room.history.values() if item["seq"] > hello["last_seq"]
                            and item["message"]["id"] not in room.deleted)
            self._broadcast_participants(room)
            tasks = [
                asyncio.create_task(self._write_peer(peer, first_line, history)),
                asyncio.create_task(self._read_peer(peer, room_id, room)),
                asyncio.create_task(protocol.run_ping(lambda packet: self._send(peer, packet), self._ping_interval)),
            ]
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if room.peers.get(pc_id) is peer:
                del room.peers[pc_id]
                self._broadcast_participants(room)

    async def _write_peer(self, peer, first_line, history):
        await protocol.write_line(peer.writer, first_line, self._idle_timeout)
        for item in history:
            await self._send(peer, item)
        while True:
            line = peer.pop()
            if line is None:
                peer.ready.clear()
                await peer.ready.wait()
                continue
            await protocol.write_line(peer.writer, line, self._idle_timeout)

    def _broadcast(self, room, packet):
        line = protocol.encode_packet(packet, settings=self._settings)
        self._enqueue(room, line)

    def _enqueue(self, room, line):
        for peer in tuple(room.peers.values()):
            peer.put(line)

    def _broadcast_participants(self, room):
        if room.peers:
            self._broadcast(room, dict(type="participants", participants=room.participants()))

    async def _read_peer(self, peer, room_id, room):
        pc_id = peer.participant["pc_id"]
        while room.peers.get(pc_id) is peer and not peer.writer.is_closing():
            raw = await protocol.read_packet(peer.reader, self._idle_timeout)
            if room.peers.get(pc_id) is not peer or peer.writer.is_closing():
                return
            try:
                packet = protocol.validate_packet(raw, from_host=False)
                if packet["type"] == "bye":
                    return
                await self._handle(peer, room_id, room, packet)
            except protocol.ProtocolError:
                peer.put(protocol.encode_packet(self._reject("invalid")))

    async def _handle(self, peer, room_id, room, packet):
        kind = packet["type"]
        member = peer.participant
        pc_id = member["pc_id"]
        if kind == "ping":
            return
        if kind == "message":
            self._publish_message(room, member, packet["message"])
        elif kind == "delete":
            message_id = packet["message_id"]
            original = room.history.get(message_id)
            if not original or original["pc_id"] != pc_id:
                peer.put(protocol.encode_packet(self._reject("forbidden")))
            elif message_id not in room.deleted:
                room.deleted.add(message_id)
                self._broadcast(room, dict(packet, pc_id=pc_id))
        elif kind == "base_updated":
            update = dict(packet, pc_id=pc_id, name=member["name"])
            room.base_commit = update["commit"]
            if self._on_base_updated:
                self._on_base_updated(room_id, dict(update))
            self._broadcast(room, update)
        elif kind in ("run_status", "branch_status", "card_status"):
            self._update_participant(room, member, packet)
        elif kind in ("attachment_chunk", "attachment_request"):
            await self._handle_attachment(peer, room, packet)
        else:
            raise protocol.ProtocolError()

    async def _handle_attachment(self, peer, room, packet):
        message_id, attachment_id = packet["message_id"], packet["attachment_id"]
        original = room.history.get(message_id)
        allowed = (original is not None and message_id not in room.deleted
                   and any(item["id"] == attachment_id for item in original["message"]["attachments"]))
        if packet["type"] == "attachment_chunk":
            allowed = allowed and original["pc_id"] == peer.participant["pc_id"]
        if not allowed:
            peer.put(protocol.encode_packet(self._reject("forbidden")))
        elif packet["type"] == "attachment_chunk":
            line = protocol.encode_packet(dict(packet, pc_id=original["pc_id"]))
            for member in tuple(room.peers.values()):
                if member is not peer:
                    await member.put_chunk(line)
        else:
            task = asyncio.create_task(self._answer_request(peer, room, original, attachment_id))
            self._answers.add(task)
            task.add_done_callback(self._answers.discard)

    async def _answer_request(self, peer, room, original, attachment_id):
        message_id = original["message"]["id"]
        data = None
        if room.read_attachment is not None:
            try:
                data = await room.read_attachment(message_id, attachment_id)
            except (OSError, ValueError):
                data = None
        if data is None:
            peer.put(protocol.encode_packet(dict(
                type="attachment_missing", message_id=message_id, attachment_id=attachment_id,
            )))
            return
        for packet in protocol.attachment_chunks(message_id, attachment_id, data):
            line = protocol.encode_packet(dict(packet, pc_id=original["pc_id"]))
            if not await peer.put_chunk(line):
                break

    def _publish_message(self, room, member, message):
        message_id = message["id"]
        if message_id in room.history or message_id in room.deleted:
            return
        sender = member["name"]
        if message["kind"] == "ai":
            sender = next((agent["identity"] for agent in member["ai"] if agent["name"] == message["ai"]), None)
            if sender is None:
                raise protocol.ProtocolError()
        item = dict(type="message", message=dict(message, sender=sender), seq=room.seq + 1,
                    pc_id=member["pc_id"], name=member["name"])
        self._broadcast(room, item)
        room.seq = item["seq"]
        room.history[message_id] = item

    def _update_participant(self, room, member, packet):
        if packet["type"] == "branch_status":
            updated = dict(member, branch=packet["branch"])
        elif packet["type"] == "card_status":
            updated = dict(member, card=protocol.check_card(packet["card"], member["ai"]))
        else:
            ai = packet["ai"]
            if not any(agent["name"] == ai for agent in member["ai"]):
                raise protocol.ProtocolError()
            running = set(member["running"])
            if packet["activity"] == "running":
                running.add(ai)
            else:
                running.discard(ai)
            updated = dict(member, running=sorted(running))
        participants = [updated if person is member else person for person in room.participants()]
        line = protocol.encode_packet(dict(type="participants", participants=participants), settings=self._settings)
        member.update(updated)
        self._enqueue(room, line)
