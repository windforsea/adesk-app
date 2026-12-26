from __future__ import annotations

import asyncio
from collections import deque
from inspect import isawaitable
import time

from ..texts import server_text
from . import protocol


_CONNECTION_ERRORS = (OSError, EOFError, TimeoutError, protocol.ProtocolError)
MAX_UPLOAD_QUEUE = 64
_EVENTS = {"message", "delete", "participants", "base_updated", "reject", "bye",
           "attachment_chunk", "attachment_missing"}
_SEND_TYPES = {"message", "delete", "run_status", "branch_status", "card_status", "base_updated",
               "attachment_request"}


class HubClientError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class HubClient:
    def __init__(self, *, pc_id, name, ai=(), card="", on_event=None, on_state=None, settings=None,
                 ping_interval=protocol.PING_INTERVAL, idle_timeout=protocol.IDLE_TIMEOUT):
        self._identity = dict(pc_id=pc_id, name=name, ai=list(ai), card=card)
        self._on_event = on_event
        self._on_state = on_state
        self._settings = settings
        self._ping_interval = ping_interval
        self._idle_timeout = idle_timeout
        self._writer = None
        self._task = None
        self._closed_by_user = False
        self._bye_reason = None
        self.close_reason = None
        self._lock = asyncio.Lock()
        self._write_lock = asyncio.Lock()
        self._urgent = 0
        self._quiet = asyncio.Event()
        self._quiet.set()
        self._uploads = asyncio.Queue(maxsize=MAX_UPLOAD_QUEUE)
        self._pending_uploads = set()
        self._uploaded = deque()

    @property
    def connected(self):
        return self._writer is not None and not self._writer.is_closing()

    def _version_error(self, version):
        return HubClientError("version", server_text(
            self._settings, "hub_version_mismatch", host=version, local=protocol.VERSION,
        ))

    def _rejection_error(self, packet):
        key = protocol.REJECTION_TEXT_KEYS.get(packet["code"])
        message = server_text(self._settings, key) if key else packet["message"]
        return HubClientError(packet["code"], message)

    def _disconnected_error(self):
        return HubClientError("disconnected", server_text(self._settings, "hub_disconnected"))

    async def _write(self, writer, packet):
        line = protocol.encode_packet(packet, settings=self._settings)
        await protocol.write_line(writer, line, self._idle_timeout)

    async def _write_urgent(self, writer, packet):
        self._urgent += 1
        self._quiet.clear()
        try:
            async with self._write_lock:
                await self._write(writer, packet)
        finally:
            self._urgent -= 1
            if not self._urgent:
                self._quiet.set()

    async def _write_bulk(self, writer, packet):
        while True:
            await self._quiet.wait()
            async with self._write_lock:
                if not self._urgent:
                    await self._write(writer, packet)
                    return

    def queue_attachment(self, message_id, attachment_id, load, done=None):
        if not self.connected:
            return
        item = (message_id, attachment_id, load, done)
        if not self._pending_uploads:
            try:
                self._uploads.put_nowait(item)
                return
            except asyncio.QueueFull:
                pass
        uploads = self._uploads
        task = asyncio.create_task(uploads.put(item))
        self._pending_uploads.add(task)
        task.add_done_callback(self._pending_uploads.discard)

    async def _upload(self, writer):
        while True:
            message_id, attachment_id, load, done = await self._uploads.get()
            try:
                data = await load()
            except (OSError, ValueError):
                continue
            if data is None:
                continue
            chunks = protocol.attachment_chunks(message_id, attachment_id, data)
            await self._write_bulk(writer, protocol.validate_packet(next(chunks), from_host=False))
            for packet in chunks:
                await self._write_bulk(writer, packet)
            if done is not None:
                self._uploaded.append((time.monotonic(), done))

    async def _confirm_uploads(self):
        while self._uploaded and time.monotonic() - self._uploaded[0][0] >= self._idle_timeout:
            _, done = self._uploaded.popleft()
            await done()

    async def _read(self, reader):
        raw = await protocol.read_packet(reader, self._idle_timeout)
        return protocol.validate_packet(raw, from_host=True)

    async def _handshake(self, port, code, purpose, *, root_commit=None, last_seq=0):
        writer = None
        success = False
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(protocol.LOOPBACK, port, limit=protocol.MAX_LINE), self._idle_timeout,
            )
            challenge = await self._read(reader)
            if challenge["type"] != "challenge":
                raise protocol.ProtocolError()
            if challenge["version"] != protocol.VERSION:
                raise self._version_error(challenge["version"])
            hello = dict(type="hello", version=protocol.VERSION, purpose=purpose,
                         mac=protocol.authentication_mac(code, challenge["nonce"]),
                         root_commit=root_commit, last_seq=last_seq, **self._identity)
            await self._write(writer, protocol.validate_packet(hello, from_host=False))
            answer = await self._read(reader)
            if answer["type"] == "reject":
                raise self._rejection_error(answer)
            if answer["type"] != {"join": "welcome", "repo_info": "repo_info"}[purpose]:
                raise protocol.ProtocolError()
            if purpose == "join" and answer["version"] != protocol.VERSION:
                raise self._version_error(answer["version"])
            success = True
            return reader, writer, answer
        except _CONNECTION_ERRORS as exc:
            raise self._disconnected_error() from exc
        finally:
            if writer is not None and not success:
                await protocol.close_stream(writer, self._idle_timeout)

    async def repo_info(self, port, code):
        _, writer, answer = await self._handshake(port, code, "repo_info")
        await protocol.close_stream(writer, self._idle_timeout)
        return answer

    async def connect(self, port, code, *, root_commit, last_seq=0):
        async with self._lock:
            if self.connected:
                raise HubClientError("connected", server_text(self._settings, "hub_already_connected"))
            if self._task is not None:
                await self._task
            reader, writer, welcome = await self._handshake(
                port, code, "join", root_commit=root_commit, last_seq=last_seq,
            )
            self._writer = writer
            self._closed_by_user = False
            self._bye_reason = None
            self.close_reason = None
            self._task = asyncio.create_task(self._run(reader, writer, welcome))
            return welcome

    async def send(self, packet):
        if not self.connected:
            raise self._disconnected_error()
        if packet.get("type") not in _SEND_TYPES:
            raise protocol.ProtocolError()
        packet = protocol.validate_packet(packet, from_host=False)
        writer = self._writer
        try:
            await self._write_urgent(writer, packet)
        except (OSError, TimeoutError) as exc:
            writer.close()
            raise self._disconnected_error() from exc

    async def close(self):
        async with self._lock:
            writer = self._writer
            if self.connected:
                self._closed_by_user = True
                try:
                    await self._write_urgent(writer, {"type": "bye", "reason": "client_closed"})
                except _CONNECTION_ERRORS:
                    pass
                finally:
                    writer.close()
            if self._task is not None:
                await self._task

    async def _receive(self, reader):
        while True:
            packet = await self._read(reader)
            await self._confirm_uploads()
            kind = packet["type"]
            if kind == "ping":
                continue
            if kind not in _EVENTS:
                raise protocol.ProtocolError()
            if self._on_event:
                result = self._on_event(packet)
                if isawaitable(result):
                    await result
            if kind == "bye":
                self._bye_reason = packet["reason"]
                return

    async def _run(self, reader, writer, welcome):
        tasks = []
        reason = "closed"
        try:
            if self._on_state:
                self._on_state(True)
            if self._on_event:
                result = self._on_event(welcome)
                if isawaitable(result):
                    await result
            tasks = [
                asyncio.create_task(self._receive(reader)),
                asyncio.create_task(protocol.run_ping(
                    lambda packet: self._write_urgent(writer, packet), self._ping_interval,
                )),
                asyncio.create_task(self._upload(writer)),
            ]
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
            if self._bye_reason:
                reason = "bye:" + self._bye_reason
        except TimeoutError:
            reason = "timeout"
        except protocol.ProtocolError:
            reason = "protocol"
        except (OSError, EOFError):
            reason = "closed"
        finally:
            pending = tuple(self._pending_uploads)
            self._pending_uploads.clear()
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await protocol.close_stream(writer, self._idle_timeout)
            self._writer = None
            self._task = None
            self._uploads = asyncio.Queue(maxsize=MAX_UPLOAD_QUEUE)
            self._uploaded.clear()
            self.close_reason = "client_closed" if self._closed_by_user else reason
            if self._on_state:
                self._on_state(False)
