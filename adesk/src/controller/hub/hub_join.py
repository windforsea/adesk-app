from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from pathlib import Path

from ...git import branch_ops
from ...hub import invite
from ...hub.client import HubClient
from ...project.computer_project import is_computer_project
from ...storage.store import StoreError, normalize_project_root
from . import hub_sync


HISTORY_BATCH_SIZE = 200


@dataclass
class _Connection:
    root: str
    client: HubClient
    role: str
    endpoint: tuple[str, int] | None = None
    path: str = "unknown"
    participants: list = field(default_factory=list)
    history_end: int | None = None
    sync_failed: bool = False
    sending: bool = False
    sent: set = field(default_factory=set)
    running: set = field(default_factory=set)
    card: str = ""
    incoming: dict = field(default_factory=dict)
    incoming_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    base_update: dict | None = None
    base_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    branch_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    connected_at: float = field(default_factory=time.monotonic)


class HubJoinMixin:
    def _parse_invite(self, raw_invite):
        try:
            return invite.parse_invite(raw_invite)
        except (ValueError, AttributeError):
            raise ValueError(self._text("hub_invalid_invite")) from None

    async def _connect_room(self, payload):
        raw_invite, mode = payload.get("invite"), payload.get("mode")
        address, port, code = self._parse_invite(raw_invite)
        if mode not in ("project", "clone"):
            raise ValueError(self._text("hub_join_mode_invalid"))
        endpoint = address, port
        async with self._connect_lock:
            self._check_open()
            root = self._root(payload) if mode == "project" else None
            if root and is_computer_project(root, self.core.store.data_dir):
                raise ValueError(self._text("hub_local_project"))
            self._connecting_address = address
            connection = None
            try:
                process, binary = await self._forward(endpoint)
                identity = self._identity()
                info = await HubClient(**identity).repo_info(process.local_port, code)
                clone_settings = None
                if mode == "clone":
                    root, parent = await self._clone(payload, info)
                    clone_settings = dict(project_root=root, hub_last_clone_parent=parent)
                    discovered = await self.parts.usage.discover_agents()
                else:
                    async with self.parts.projects.switch_lock:
                        async with self._open_project(root):
                            self._check_project(root)
                            self._connecting_root = root
                            identity = self._identity()
                remote, base, _, first = await asyncio.to_thread(self._repository, root, base=info["base"])
                if first != info["root_commit"]:
                    raise ValueError(self._text("hub_repo_mismatch"))
                await asyncio.to_thread(branch_ops.ensure_personal_branch, root, base, payload.get("branch", ""))
                worktree, _, warning = await asyncio.to_thread(self._worktree, root, remote, base)
                room = self._new_room(root, info["remote_url"], role="client", code=code, remote=remote, base=base,
                                      worktree=worktree, invite=dict(address=address, port=port))
                room_id = room["id"]
                with self.core.project_context(root):
                    connection, activate = await self._prepare_join(
                        root, room, process.local_port, first, endpoint, identity)
                async with self._lock, self.parts.projects.switch_lock:
                    self._check_open()
                    self.core.project_path(root)
                    if not connection.client.connected or not process.alive():
                        raise RuntimeError(self._text("hub_disconnected"))
                    if clone_settings is not None:
                        await self.parts.settings.save_settings_locked(clone_settings, discovered=discovered)
                    async with self._open_project(root):
                        self._check_project(root)
                        await self._save_room(room)
                        self._attempted.add((root, room_id))
                        self._cloned.pop(root, None)
                        await self._register(room_id, connection, activate)
                        connection = None
                await self._probe(room_id, binary, address)
                return self._result(room_id, warning)
            finally:
                if connection is not None:
                    await connection.client.close()
                async with self._lock:
                    self._connecting_root = self._connecting_address = None
                    if root:
                        self.core.release_idle_project_lock(root)
                    await self._release_forwards()

    async def _clone(self, payload, info):
        raw_parent = payload.get("parent_folder")
        if not isinstance(raw_parent, str) or not Path(raw_parent).is_absolute():
            raise ValueError(self._text("project_root_absolute_required"))
        parent = self.core.project_path(raw_parent)
        folder = payload.get("folder_name")
        if (not isinstance(folder, str) or not folder.strip() or folder.endswith((".", " "))
                or any(char in folder for char in '/\\:\x00') or Path(folder).name != folder):
            raise ValueError(self._text("hub_clone_folder_invalid"))
        target, url, base = Path(parent) / folder, info["remote_url"], info["base"]
        root = normalize_project_root(target)
        cloned = self._cloned.get(root)
        if not cloned or cloned != (url, base, await asyncio.to_thread(branch_ops.clone_address, target)):
            await asyncio.to_thread(branch_ops.check_clone_branch, parent, url, payload.get("branch", ""))
            await asyncio.to_thread(branch_ops.clone, url, target, base)
            self._cloned[root] = url, base, await asyncio.to_thread(branch_ops.clone_address, target)
        return self.core.project_path(root), parent

    async def _join(self, root, room, port, first, endpoint=None, identity=None):
        connection, activate = await self._prepare_join(root, room, port, first, endpoint,
                                                        identity or self._identity())
        await self._register(room["id"], connection, activate)

    async def _prepare_join(self, root, room, port, first, endpoint, identity):
        room_id, hub = room["id"], room["hub"]
        pending = []
        history_batch = []

        def on_event(packet):
            if pending is not None:
                pending.append(packet)
                return
            return receive_live(packet)

        def fail_sync(exc):
            connection.sync_failed = True
            self._errors[room_id] = str(exc)
            self._schedule(self._lost(room_id, connection))

        def discard_sent(packet):
            if packet["pc_id"] == identity["pc_id"]:
                kind = packet["type"]
                identifier = packet["message"]["id"] if kind == "message" else packet["message_id"]
                connection.sent.discard((kind, identifier))

        async def flush_history():
            if not history_batch:
                return False
            batch = list(history_batch)
            history_batch.clear()
            await hub_sync.save_packets(self.core, root, room_id, identity["pc_id"], batch, live=False)
            for item in batch:
                discard_sent(item)
            return True

        async def activate():
            nonlocal pending
            async with connection.incoming_lock:
                packets, pending = pending, None
                for packet in packets:
                    await receive(packet)
                if not connection.sync_failed and self._connections.get(room_id) is connection:
                    try:
                        if await flush_history():
                            self.messages_saved(room_id)
                    except (StoreError, OSError, ValueError) as exc:
                        fail_sync(exc)

        async def receive_live(packet):
            async with connection.incoming_lock:
                await receive(packet)

        async def receive(packet):
            kind = packet["type"]
            if connection.sync_failed or self._connections.get(room_id) is not connection:
                return
            if kind in ("attachment_chunk", "attachment_missing"):
                try:
                    if await flush_history():
                        self.messages_saved(room_id)
                except (StoreError, OSError, ValueError) as exc:
                    fail_sync(exc)
                    return
                task = self._schedule(receive_attachment(packet))
                if task is not None:
                    try:
                        await asyncio.shield(task)
                    except asyncio.CancelledError:
                        await task
                        raise
                return
            try:
                if kind == "welcome":
                    await flush_history()
                    connection.history_end = packet["last_seq"]
                    if packet["deleted_ids"]:
                        await save(packet)
                elif kind in ("message", "delete"):
                    if connection.history_end is not None:
                        history_batch.append(packet)
                        if len(history_batch) < HISTORY_BATCH_SIZE:
                            return
                        await flush_history()
                    else:
                        await save(packet)
                        discard_sent(packet)
                elif kind == "participants" and connection.history_end is not None:
                    await flush_history()
                    if connection.history_end:
                        await save(dict(type="history_complete", seq=connection.history_end))
                    connection.history_end = None
                    hub_sync.resume_uploads(self.core, connection, room_id)
                    self._branches.connected(room_id, connection)
                    self._schedule(self._request_attachments(room_id, connection))
                elif kind == "base_updated":
                    await flush_history()
                    await self._branches.base_received(room_id, connection, hub, identity["pc_id"], packet)
            except (StoreError, OSError, ValueError) as exc:
                fail_sync(exc)
                return
            if kind in ("welcome", "participants"):
                connection.participants = packet["participants"]
                self._changed(check_badges=kind == "participants")
            self.messages_saved(room_id)

        async def receive_attachment(packet):
            transfers = self._transfers.setdefault(room_id, {})
            if await hub_sync.receive_attachment(self.core, connection, room_id, transfers, packet):
                if self._connections.get(room_id) is connection:
                    self._changed(check_badges=True)

        async def save(packet):
            await hub_sync.save_packet(self.core, root, room_id, identity["pc_id"], packet,
                                       live=connection.history_end is None)

        def state_changed(connected):
            if not connected and self._connections.get(room_id) is connection:
                self._schedule(self._lost(room_id, connection))

        client = HubClient(**identity, on_event=on_event, on_state=state_changed)
        connection = _Connection(root, client, hub["role"], endpoint, path="direct" if endpoint is None else "unknown",
                                 card=identity["card"])
        welcome = await client.connect(port, hub["code"], root_commit=first, last_seq=hub["last_seq"])
        connection.history_end = welcome["last_seq"]
        connection.participants = welcome["participants"]
        return connection, activate
