from __future__ import annotations

import asyncio
import time
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote, urlsplit
from uuid import uuid4

from ...conversation.basics import all_requests, all_runs
from ...git import branch_ops
from ...git.host_commit import git_checked
from ...hub import invite, tailcat
from ...hub.client import HubClient
from ...hub.host import HubHost
from ...hub.tailcat import TailcatBlockedError
from ...project.computer_project import is_computer_project
from ...project.project_lock import project_access
from ...project.rooms_state import find_room, hub_room, insert_room, update_hub_room
from ...storage.store import StoreError
from ...storage.store_settings import state_settings
from ...texts import server_text
from .. import state_edit
from ..core import now_iso
from . import hub_sync
from .hub_branches import HubBranches
from .hub_invites import HubInvitesMixin
from .hub_reconnect import HubReconnectMixin
from .hub_tailcat import HubTailcatMixin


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
    base_update: dict | None = None
    base_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    branch_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    connected_at: float = field(default_factory=time.monotonic)


class HubPart(HubInvitesMixin, HubTailcatMixin, HubReconnectMixin):
    PART_DEPENDENCIES = ("projects", "settings")
    tunnel = tailcat

    def __init__(self, core, parts):
        self.core = core
        self.parts = parts
        self._lock = asyncio.Lock()
        self._connections = {}
        self._branches = HubBranches(core, self._connections, self._schedule, self._changed, self._text)
        self._forwards = {}
        self._host = None
        self._server = None
        self._attempted = set()
        self._address_changed = set()
        self._errors = {}
        self._transfers = {}
        self._reconnect_failed = set()
        self._background = set()
        self._retries = {}
        self._watcher = None
        self._progress = None
        self._tailcat_blocked_notified = False
        self._closing = False

    def hub_host(self, payload):
        return self.core.call(self._host_room(payload), timeout=240)

    def hub_connect(self, payload):
        return self.core.call(self._connect_room(payload), timeout=900)

    def hub_reconnect(self, room_id, updated_invite=None):
        return self.core.call(self._reconnect(room_id, updated_invite), timeout=240)

    def hub_disconnect(self, room_id):
        return self.core.call(self._disable(room_id, "client"))

    def hub_stop_host(self, room_id):
        return self.core.call(self._disable(room_id, "host"))

    def hub_get_state(self):
        return self.core.call(self._get_state())

    def _text(self, key, **values):
        return server_text(state_settings(self.core.snapshot()), key, **values)

    def _changed(self):
        self.core.publish()
        self.core.events.put({"type": "PROJECT_CHATS_CHANGED"})

    def view(self):
        rooms = {}
        for room_id in self._connections.keys() | self._errors.keys() | self._address_changed | self._retries.keys():
            connection = self._connections.get(room_id)
            rooms[room_id] = dict(
                connected=self.connected(room_id), address_changed=room_id in self._address_changed,
                participants=deepcopy(connection.participants) if connection else [],
                path=connection.path if connection else "unknown",
                error=self._errors.get(room_id),
                reconnect_failed=room_id in self._reconnect_failed, reconnecting=room_id in self._retries,
                base_update=deepcopy(connection.base_update) if connection else None,
                attachments=dict(self._transfers.get(room_id, {})),
            )
        return dict(rooms=rooms, progress=self._progress)

    def prompt_state(self, state, room_id):
        connection = self._connections.get(room_id)
        return dict(state, hub_participants=deepcopy(connection.participants) if connection else [])

    async def _get_state(self):
        return dict(ok=True, **self.view(),
                    last_clone_parent=self.core.store.load_settings()["hub_last_clone_parent"])

    def connected(self, room_id):
        connection = self._connections.get(room_id)
        return connection is not None and connection.client.connected

    def assert_input_allowed(self, room):
        hub = room.get("hub")
        if not hub:
            return
        if not self.connected(room["id"]):
            raise ValueError(self._text("hub_reconnecting" if room["id"] in self._retries else "hub_disconnected"))
        if not Path(hub["worktree"]).is_dir():
            raise ValueError(self._text("hub_worktree_missing"))

    def prepare_message_commit(self, previous, candidate, room_id):
        hub_sync.mark_pending(previous, candidate, room_id)

    def messages_saved(self, room_id):
        connection = self._connections.get(room_id)
        if (connection and connection.client.connected and connection.history_end is None
                and not connection.sync_failed and not connection.sending and not self._closing):
            connection.sending = True
            self._schedule(hub_sync.send_pending(self.core, connection, room_id))

    def card_changed(self):
        own_pc = self.core.store.records.pc_id()
        for connection in self._connections.values():
            if connection.client.connected:
                self._schedule(hub_sync.send_card(self.core, connection, own_pc))

    def participant_branch(self, room_id, pc_id):
        return self._branches.participant_branch(room_id, pc_id)

    def branch_changed(self, root):
        self._branches.branch_changed(root)

    async def base_pushed(self, root, room, commit):
        return await self._branches.base_pushed(root, room, commit)

    def retains_project(self, root):
        return any(connection.root == root for connection in self._connections.values())

    def room_badge(self, room):
        connection = self._connections.get(room["id"])
        return dict(role=room["hub"]["role"], base=room["hub"]["base"], connected=self.connected(room["id"]),
                    participants=sum(member["online"] for member in connection.participants) if connection else 0)

    def _identity(self):
        settings = state_settings(self.core.snapshot())
        records = self.core.store.records
        name = settings.get("worker") or self._text("default_user_name")
        return dict(pc_id=records.pc_id(), name=name[:40],
                    ai=[dict(name=agent["name"], identity=agent["identity"])
                        for agent in settings.get("agents", []) if agent.get("identity")],
                    card=hub_sync.own_card(settings), settings=settings)

    def _check_project(self, root):
        if is_computer_project(root, self.core.store.data_dir):
            raise ValueError(self._text("hub_local_project"))
        self.core.assert_ready()
        room = hub_room(self.core.snapshot())
        if room:
            raise ValueError(self._text("hub_room_exists", name=room["title"]))

    def _check_open(self):
        if self._closing:
            raise RuntimeError(self._text("core_closed"))

    async def _load_slot(self, root):
        if not self.parts.projects.slot_busy(root) and not self.core.is_active_slot(root):
            loaded = await asyncio.to_thread(self.core.store.load_state, root, recover=False)
            self.core.restore_slot_state(root, loaded)

    def _root(self, payload):
        root = payload.get("root") or self.core.root
        if not root:
            raise ValueError(self._text("project_root_required"))
        return self.core.project_path(root)

    async def _room(self, room_id):
        loaded = set()
        for slot in self.core.open_slots():
            root = slot.root
            if root and (self.core.is_active_slot(root) or self.parts.projects.slot_busy(root)):
                loaded.add(root)
                room = hub_room(self.core.slot_state(root))
                if room and room["id"] == room_id:
                    return root, deepcopy(room)
        for root in self.parts.projects.recent_project_roots():
            if root in loaded:
                continue
            try:
                listing = await asyncio.to_thread(self.core.store.read_project_listing, root)
            except (OSError, ValueError, RuntimeError):
                continue
            room = hub_room(listing)
            if room and room["id"] == room_id:
                return root, room
        raise ValueError(self._text("project_room_not_found", room_id=room_id))

    def _save_hub(self, room_id, **changes):
        state_edit.edit(self.core, lambda state: update_hub_room(state, room_id, **changes), rooms=[room_id])

    def _save_room(self, room):
        state_edit.edit(self.core, lambda state: insert_room(state, room), project=True, rooms=[room["id"]])

    @staticmethod
    def _repo_name(url):
        path = urlsplit(url).path if "://" in url else url.replace("\\", "/")
        return unquote(path.rstrip("/").rsplit("/", 1)[-1].rsplit(":", 1)[-1]).removesuffix(".git")

    def _new_room(self, root, url, **hub):
        return dict(id=uuid4().hex, title=self._repo_name(url) or Path(root).name, project_root=root,
                    participants=[], mode="mention", max_turns=1, executor_auto=False,
                    task_session_auto_reset=False, created_at=now_iso(),
                    hub=dict(last_seq=0, auto_connect=True, **hub))

    @staticmethod
    def _repository(root, *, remote=None, base=None):
        remote = remote or branch_ops.remote_name(root)
        base = base or branch_ops.base_branch(root, remote)
        return remote, base, branch_ops.remote_url(root, remote), branch_ops.root_commit(root)

    @staticmethod
    def _worktree(root, remote, base, path=None):
        target = Path(path) if path else branch_ops.worktree_path(root, base)
        if target.exists():
            warning = branch_ops.refresh_worktree(root, target, remote, base)
        else:
            branch_ops.add_worktree(root, target, remote, base)
            warning = None
        return str(target), git_checked(target, "rev-parse", "HEAD").strip(), warning

    async def _host_room(self, payload):
        async with self._lock, self.parts.projects.switch_lock:
            self._check_open()
            root = self._root(payload)
            with project_access(self.core, root, retain=True), self.core.project_context(root):
                await self._load_slot(root)
                self._check_project(root)
                remote, base, url, first = await asyncio.to_thread(self._repository, root)
                await asyncio.to_thread(branch_ops.ensure_personal_branch, root, base, payload.get("branch", ""))
                worktree, commit, warning = await asyncio.to_thread(self._worktree, root, remote, base)
                room = self._new_room(root, url, role="host", code=invite.new_code(), remote=remote,
                                      base=base, worktree=worktree, base_commit=commit)
                await self._start_host(root, room, url, first, commit, new=True)
                return self._result(room["id"], warning)

    async def _start_host(self, root, room, url, first, commit, *, new=False):
        room_id, hub = room["id"], room["hub"]
        self._attempted.add((root, room_id))
        if self._host is None:
            settings = self.core.store.load_settings()
            self._host = HubHost(self._identity()["name"], port=settings["hub_port"], settings=settings)
        try:
            port = await self._host.add_room(
                room_id, code=hub["code"], base=hub["base"], remote_url=url,
                root_commit=first, base_commit=commit,
                read_attachment=hub_sync.attachment_reader(self.core, root, room_id),
                **hub_sync.restore_history(self.core.snapshot(), room_id, self._identity()),
            )
        except BaseException:
            await self._release_unused()
            raise
        try:
            if self._server is None:
                binary = await self._binary()
                self._server = await self._start_tailcat(self.tunnel.start_server, binary, port, "adesk-hub")
                self._watch(self._server)
            address = self._server.address
            await self._join(root, room, port, first)
            if new:
                hub["address"] = address
                self._save_room(room)
            else:
                self._save_hub(room_id, auto_connect=True, address=address, base_commit=commit)
                if hub.get("address") and hub["address"] != address:
                    self._address_changed.add(room_id)
            self._changed()
        except BaseException:
            await self._drop(room_id, "host")
            raise

    async def _forward(self, endpoint):
        address, port = endpoint
        if address in self._forwards and not self._forwards[address][1].alive():
            _, dead, _ = self._forwards.pop(address)
            await asyncio.to_thread(dead.stop)
        if address not in self._forwards:
            binary = await self._binary()
            process = await self._start_tailcat(self.tunnel.start_forward, binary, *endpoint)
            self._forwards[address] = port, process, binary
        remote_port, process, binary = self._forwards[address]
        if port != remote_port:
            raise RuntimeError(self._text("hub_disconnected"))
        return process, binary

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
        async with self._lock, self.parts.projects.switch_lock:
            self._check_open()
            root = self._root(payload) if mode == "project" else None
            if root and is_computer_project(root, self.core.store.data_dir):
                raise ValueError(self._text("hub_local_project"))
            try:
                process, binary = await self._forward(endpoint)
                info = await HubClient(**self._identity()).repo_info(process.local_port, code)
                if mode == "clone":
                    root = await self._clone(payload, info)
                with project_access(self.core, root, retain=True), self.core.project_context(root):
                    await self._load_slot(root)
                    self._check_project(root)
                    remote, base, _, first = await asyncio.to_thread(self._repository, root, base=info["base"])
                    if first != info["root_commit"]:
                        raise ValueError(self._text("hub_repo_mismatch"))
                    await asyncio.to_thread(branch_ops.ensure_personal_branch, root, base, payload.get("branch", ""))
                    worktree, _, warning = await asyncio.to_thread(self._worktree, root, remote, base)
                    room = self._new_room(root, info["remote_url"], role="client", code=code, remote=remote, base=base,
                                          worktree=worktree, invite=dict(address=address, port=port))
                    room_id = room["id"]
                    self._attempted.add((root, room_id))
                    try:
                        await self._join(root, room, process.local_port, first, endpoint)
                        self._save_room(room)
                    except BaseException:
                        await self._drop(room_id, "client")
                        raise
                await self._probe(room_id, binary, address)
                return self._result(room_id, warning)
            finally:
                await self._release_unused()

    async def _clone(self, payload, info):
        raw_parent = payload.get("parent_folder")
        if not isinstance(raw_parent, str) or not Path(raw_parent).is_absolute():
            raise ValueError(self._text("project_root_absolute_required"))
        parent = self.core.project_path(raw_parent)
        folder = payload.get("folder_name")
        if (not isinstance(folder, str) or not folder.strip() or folder.endswith((".", " "))
                or any(char in folder for char in '/\\:\x00') or Path(folder).name != folder):
            raise ValueError(self._text("hub_clone_folder_invalid"))
        root = await asyncio.to_thread(branch_ops.clone, info["remote_url"], Path(parent) / folder, info["base"])
        await self.parts.settings.save_settings_locked(dict(project_root=str(root), hub_last_clone_parent=parent))
        return self.core.project_path(root)

    async def _join(self, root, room, port, first, endpoint=None):
        room_id, hub = room["id"], room["hub"]
        identity = self._identity()

        def receive(packet):
            kind = packet["type"]
            if connection.sync_failed or self._connections.get(room_id) is not connection:
                return
            if kind in ("attachment_chunk", "attachment_missing"):
                transfers = self._transfers.setdefault(room_id, {})
                if hub_sync.receive_attachment(self.core, connection, room_id, transfers, packet):
                    self._changed()
                return
            try:
                if kind == "welcome":
                    connection.history_end = packet["last_seq"]
                    if packet["deleted_ids"]:
                        save(packet)
                elif kind in ("message", "delete"):
                    save(packet)
                    if packet["pc_id"] == identity["pc_id"]:
                        identifier = packet["message"]["id"] if kind == "message" else packet["message_id"]
                        connection.sent.discard((kind, identifier))
                elif kind == "participants" and connection.history_end is not None:
                    if connection.history_end:
                        save(dict(type="history_complete", seq=connection.history_end))
                    connection.history_end = None
                    self._branches.connected(room_id, connection)
                    self._schedule(self._request_attachments(room_id, connection))
                elif kind == "base_updated":
                    self._branches.base_received(room_id, connection, hub, identity["pc_id"], packet)
            except (StoreError, OSError, ValueError) as exc:
                connection.sync_failed = True
                self._errors[room_id] = str(exc)
                self._schedule(self._lost(room_id, connection))
                return
            if kind in ("welcome", "participants"):
                connection.participants = packet["participants"]
                self._changed()
            self.messages_saved(room_id)

        def save(packet):
            hub_sync.save_packet(self.core, root, room_id, identity["pc_id"], packet)

        def state_changed(connected):
            if not connected and self._connections.get(room_id) is connection:
                self._schedule(self._lost(room_id, connection))

        client = HubClient(**identity, on_event=receive, on_state=state_changed)
        connection = _Connection(root, client, hub["role"], endpoint, path="direct" if endpoint is None else "unknown",
                                 card=identity["card"])
        welcome = await client.connect(port, hub["code"], root_commit=first, last_seq=hub["last_seq"])
        connection.history_end = welcome["last_seq"]
        connection.participants = welcome["participants"]
        self._connections[room_id] = connection
        self._errors.pop(room_id, None)
        self._reconnect_failed.discard(room_id)

    async def _probe(self, room_id, binary, address):
        connection = self._connections[room_id]
        try:
            connection.path = await asyncio.to_thread(self.tunnel.probe_path, binary, address)
        except (OSError, RuntimeError):
            connection.path = "unknown"
        self._changed()

    def _result(self, room_id, warning=None):
        result = dict(ok=True, room_id=room_id)
        if warning and warning["status"] == "dirty":
            result["warning"] = self._text("hub_worktree_dirty", path=warning["path"])
        return result

    async def _reconnect_locked(self, root, room, replacement=None, *, retrying=False):
        room_id, hub = room["id"], room["hub"]
        self._attempted.add((root, room_id))
        if self.connected(room_id):
            return self._result(room_id)
        if room_id in self._connections:
            await self._drop(room_id, hub["role"])
        try:
            remote, base, url, first = await asyncio.to_thread(
                self._repository, root, remote=hub["remote"], base=hub["base"],
            )
            _, commit, warning = await asyncio.to_thread(self._worktree, root, remote, base, hub["worktree"])
            if hub["role"] == "host":
                await self._start_host(root, room, url, first, commit)
            else:
                address, port, code = replacement or (hub["invite"]["address"], hub["invite"]["port"], hub["code"])
                endpoint = address, port
                process, binary = await self._forward(endpoint)
                if replacement:
                    info = await HubClient(**self._identity()).repo_info(process.local_port, code)
                    if info["root_commit"] != first or info["base"] != base:
                        raise ValueError(self._text("hub_repo_mismatch"))
                    room = deepcopy(room)
                    room["hub"].update(code=code, invite=dict(address=address, port=port))
                await self._join(root, room, process.local_port, first, endpoint)
                self._save_hub(room_id, auto_connect=True, code=code, invite=dict(address=address, port=port))
                await self._probe(room_id, binary, endpoint[0])
            return self._result(room_id, warning)
        except (OSError, ValueError, RuntimeError) as exc:
            await self._drop(room_id, hub["role"])
            if retrying and not self._permanent(exc):
                return dict(ok=False, room_id=room_id, retry=True)
            if hub["role"] == "client":
                self._reconnect_failed.add(room_id)
            error = str(exc)
            if hub["role"] == "client" and not replacement and not isinstance(exc, TailcatBlockedError):
                error = self._text("hub_reconnect_failed")
            self._errors[room_id] = error
            self._changed()
            return dict(ok=False, room_id=room_id, error=error)

    async def _reconnect(self, room_id, updated_invite=None):
        async with self._lock, self.parts.projects.switch_lock:
            self._check_open()
            self._cancel_retry(room_id)
            root, _ = await self._room(room_id)
            with project_access(self.core, root, retain=True), self.core.project_context(root):
                await self._load_slot(root)
                room = find_room(self.core.snapshot(), room_id)
                if not room or room.get("deleted_at") or not room.get("hub"):
                    raise ValueError(self._text("project_room_not_found", room_id=room_id))
                if updated_invite is not None and room["hub"]["role"] != "client":
                    raise ValueError(self._text("hub_role_required"))
                replacement = self._parse_invite(updated_invite) if updated_invite is not None else None
                return await self._reconnect_locked(root, room, replacement)

    async def _disable(self, room_id, role):
        async with self._lock, self.parts.projects.switch_lock:
            root, _ = await self._room(room_id)
            with project_access(self.core, root, retain=True), self.core.project_context(root):
                await self._load_slot(root)
                state = self.core.snapshot()
                room = find_room(state, room_id)
                if not room or room.get("deleted_at") or room.get("hub", {}).get("role") != role:
                    raise ValueError(self._text("hub_role_required"))
                if any(item.get("room_id") == room_id and item.get("status") in ("queued", "running")
                       for item in (*all_runs(state), *all_requests(state))):
                    raise RuntimeError(self._text("hub_ai_running"))
                self._save_hub(room_id, auto_connect=False)
                self._cancel_retry(room_id)
                await self._drop(room_id, role)
                self._errors.pop(room_id, None)
                self._reconnect_failed.discard(room_id)
                self._address_changed.discard(room_id)
            self.core.release_idle_project_lock(root)
            self._changed()
            return self._result(room_id)

    async def _request_attachments(self, room_id, connection):
        transfers = self._transfers.setdefault(room_id, {})
        if await hub_sync.request_attachments(self.core, connection, room_id, transfers):
            self._changed()

    def _forget(self, room_id):
        connection = self._connections.pop(room_id, None)
        if connection:
            hub_sync.discard_incoming(self.core, connection, room_id, self._transfers.get(room_id, {}))
        return connection

    async def _drop(self, room_id, role):
        connection = self._forget(room_id)
        if connection:
            await connection.client.close()
        if role == "host" and self._host:
            await self._host.remove_room(room_id)
        await self._release_unused()

    async def _release_unused(self):
        if self._host and self._host.port is None:
            self._host = None
            if self._server:
                server, self._server = self._server, None
                await asyncio.to_thread(server.stop)
        used = {connection.endpoint[0] for connection in self._connections.values() if connection.endpoint}
        for address in self._forwards.keys() - used:
            _, process, _ = self._forwards.pop(address)
            await asyncio.to_thread(process.stop)

    def _schedule(self, coroutine):
        if self._closing:
            coroutine.close()
            return
        task = asyncio.create_task(coroutine)
        self._background.add(task)
        task.add_done_callback(self._background_done)

    def _background_done(self, task):
        self._background.discard(task)
        if not task.cancelled() and (exc := task.exception()) is not None:
            self.core.events.put({"type": "ERROR", "error": str(exc)})

    async def shutdown(self):
        self._closing = True
        self._cancel_retries()
        self._cancel_watch()
        async with self._lock:
            for room_id, connection in tuple(self._connections.items()):
                await self._drop(room_id, connection.role)
        if self._background:
            await asyncio.gather(*tuple(self._background), return_exceptions=True)
