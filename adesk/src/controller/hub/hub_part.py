from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from copy import deepcopy
from pathlib import Path
from urllib.parse import unquote, urlsplit
from uuid import uuid4

from ...conversation.basics import all_requests, all_runs, is_active
from ...git import branch_ops
from ...git.host_commit import GIT_TIMEOUT, PUSH_TIMEOUT, git_checked
from ...hub import invite, tailcat
from ...hub.client import HubClient
from ...hub.host import HubHost
from ...hub.tailcat import TailcatBlockedError
from ...project.computer_project import is_computer_project
from ...project.project_lock import project_access
from ...project.rooms_state import find_room, hub_room, insert_room, update_hub_room
from ...storage.store_settings import state_settings
from ...storage.worktree_links import HubLinks
from ...texts import server_text
from .. import state_edit
from ..core import now_iso
from . import hub_sync
from .hub_branches import HubBranches
from .hub_invites import HubInvitesMixin
from .hub_join import HubJoinMixin
from .hub_reconnect import HubReconnectMixin
from .hub_tailcat import HubTailcatMixin

WORKTREE_CALL_TIMEOUT = PUSH_TIMEOUT + branch_ops.CLONE_TIMEOUT
CLONE_CHECK_TIMEOUT = 6 * GIT_TIMEOUT


class HubPart(HubInvitesMixin, HubTailcatMixin, HubReconnectMixin, HubJoinMixin):
    PART_DEPENDENCIES = ("projects", "settings", "usage")
    tunnel = tailcat

    def __init__(self, core, parts):
        self.core = core
        self.parts = parts
        self._links = HubLinks(core.store.records)
        self._lock = asyncio.Lock()
        self._connect_lock = asyncio.Lock()
        self._forward_lock = asyncio.Lock()
        self._connecting_root = None
        self._connecting_address = None
        self._cloned = {}
        self._connections = {}
        self._last_badges = {}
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
        self._interrupted = set()

    def hub_host(self, payload):
        return self.core.call(self._host_room(payload), timeout=240 + WORKTREE_CALL_TIMEOUT)

    def hub_connect(self, payload):
        return self.core.call(self._connect_room(payload),
                              timeout=900 + CLONE_CHECK_TIMEOUT + WORKTREE_CALL_TIMEOUT)

    def hub_reconnect(self, room_id, updated_invite=None):
        return self.core.call(self._reconnect(room_id, updated_invite), timeout=240 + WORKTREE_CALL_TIMEOUT)

    def hub_disconnect(self, room_id):
        return self.core.call(self._disable(room_id, "client"))

    def hub_stop_host(self, room_id):
        return self.core.call(self._disable(room_id, "host"))

    def hub_get_state(self):
        return self.core.call(self._get_state())

    def _text(self, key, **values):
        return server_text(state_settings(self.core.state), key, **values)

    def _changed(self, *, check_badges=False):
        self.core.publish()
        badges = {}
        for room_id, connection in self._connections.items():
            room = find_room(self.core.slot_state(connection.root) or {}, room_id)
            if room and room.get("hub"):
                badges[room_id] = self.room_badge(room)
        if check_badges and badges == self._last_badges and len(badges) == len(self._connections):
            return
        self.core.events.put({"type": "PROJECT_CHATS_CHANGED"})
        self._last_badges = badges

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
        return (root is not None and root == self._connecting_root) or any(
            connection.root == root for connection in self._connections.values())

    def room_badge(self, room):
        connection = self._connections.get(room["id"])
        return dict(role=room["hub"]["role"], base=room["hub"]["base"], connected=self.connected(room["id"]),
                    participants=sum(member["online"] for member in connection.participants) if connection else 0)

    def _identity(self):
        settings = deepcopy(state_settings(self.core.state))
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
        room = hub_room(self.core.state)
        if room:
            raise ValueError(self._text("hub_room_exists", name=room["title"]))

    def _check_open(self):
        if self._closing:
            raise RuntimeError(self._text("core_closed"))

    async def _load_slot(self, root):
        async with self.core.project_write_lock(root):
            if not self.parts.projects.slot_busy(root) and not self.core.is_active_slot(root):
                loaded = await asyncio.to_thread(self.core.store.load_state, root, recover=False)
                self.core.restore_slot_state(root, loaded)

    @asynccontextmanager
    async def _open_project(self, root):
        with project_access(self.core, root, retain=True), self.core.project_context(root):
            await self._load_slot(root)
            yield

    def _root(self, payload):
        root = payload.get("root") or self.core.root
        if not root:
            raise ValueError(self._text("project_root_required"))
        return self.core.project_path(root)

    def _is_loaded_slot(self, root):
        return bool(root) and (self.core.is_active_slot(root) or self.parts.projects.slot_busy(root))

    async def _project_hub_room(self, root):
        if self._is_loaded_slot(root):
            with self.core.project_context(root):
                room = hub_room(self.core.state)
                return deepcopy(room) if room else None
        listing = await asyncio.to_thread(self.core.store.read_project_listing, root)
        return hub_room(listing)

    async def _room(self, room_id):
        loaded = set()
        for slot in self.core.open_slots():
            root = slot.root
            if self._is_loaded_slot(root):
                loaded.add(root)
                room = hub_room(self.core.slot_state(root))
                if room and room["id"] == room_id:
                    return root, deepcopy(room)
        for root in self.parts.projects.recent_project_roots():
            if root in loaded:
                continue
            try:
                room = await self._project_hub_room(root)
            except (OSError, ValueError, RuntimeError):
                continue
            if room and room["id"] == room_id:
                return root, room
        raise ValueError(self._text("project_room_not_found", room_id=room_id))

    async def _save_hub(self, room_id, **changes):
        await state_edit.edit_async(self.core, lambda state: update_hub_room(state, room_id, **changes), rooms=[room_id])
        if "auto_connect" in changes or "code" in changes:
            room = deepcopy(find_room(self.core.state, room_id))
            await asyncio.to_thread(self._links.save, self.core.root, room)

    async def _save_room(self, room):
        await state_edit.edit_async(self.core, lambda state: insert_room(state, room), project=True, rooms=[room["id"]])
        await asyncio.to_thread(self._links.save, self.core.root, room)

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
        if path and branch_ops.is_unfinished_worktree(root, path):
            path = None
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
            async with self._open_project(root):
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
        identity = self._identity()
        if self._host is None:
            settings = self.core.store.load_settings()
            self._host = HubHost(identity["name"], port=settings["hub_port"], settings=settings)
        try:
            port = await self._host.add_room(
                room_id, code=hub["code"], base=hub["base"], remote_url=url,
                root_commit=first, base_commit=commit,
                read_attachment=hub_sync.attachment_reader(self.core, root, room_id),
                **hub_sync.restore_history(self.core.snapshot(), room_id, identity),
            )
        except BaseException:
            await self._release_unused()
            raise
        try:
            if self._server is None:
                self._server = await self._start_host_tunnel(port)
                self._watch(self._server)
            address = self._server.address
            connection, activate = await self._prepare_join(root, room, port, first, None, identity)
            try:
                if new:
                    hub["address"] = address
                    await self._save_room(room)
                else:
                    await self._save_hub(room_id, auto_connect=True, address=address, base_commit=commit,
                                         worktree=hub["worktree"])
                    if hub.get("address") and hub["address"] != address:
                        self._address_changed.add(room_id)
            except BaseException:
                await connection.client.close()
                raise
            await self._register(room_id, connection, activate)
            self._changed()
        except BaseException:
            await self._drop(room_id, "host")
            raise

    async def _register(self, room_id, connection, activate):
        self._connections[room_id] = connection
        self._errors.pop(room_id, None)
        self._reconnect_failed.discard(room_id)
        await activate()

    def _result(self, room_id, warning=None):
        result = dict(ok=True, room_id=room_id)
        if warning and warning["status"] == "dirty":
            result["warning"] = self._text("hub_worktree_dirty", path=warning["path"])
        return result

    async def _reconnect_locked(self, root, room, replacement=None, *, retrying=False, manual=False):
        room_id, hub = room["id"], room["hub"]
        trusted = await asyncio.to_thread(self._links.allows, root, room)
        if not trusted and not manual:
            return dict(ok=False, room_id=room_id)
        self._attempted.add((root, room_id))
        if self.connected(room_id):
            return self._result(room_id)
        if room_id in self._connections:
            await self._drop(room_id, hub["role"])
        try:
            remote, base, url, first = await asyncio.to_thread(
                self._repository, root, remote=hub["remote"], base=hub["base"],
            )
            path = hub["worktree"] if trusted else None
            worktree, commit, warning = await asyncio.to_thread(self._worktree, root, remote, base, path)
            hub["worktree"] = worktree
            if hub["role"] == "host":
                await self._start_host(root, room, url, first, commit)
            else:
                address, port, code = replacement or (hub["invite"]["address"], hub["invite"]["port"], hub["code"])
                endpoint = address, port
                process, binary = await self._forward(endpoint)
                identity = self._identity()
                if replacement:
                    info = await HubClient(**identity).repo_info(process.local_port, code)
                    if info["root_commit"] != first or info["base"] != base:
                        raise ValueError(self._text("hub_repo_mismatch"))
                    room = deepcopy(room)
                    room["hub"].update(code=code, invite=dict(address=address, port=port))
                await self._join(root, room, process.local_port, first, endpoint, identity)
                await self._save_hub(room_id, auto_connect=True, code=code, worktree=worktree,
                                     invite=dict(address=address, port=port))
                await self._probe(room_id, binary, endpoint[0])
            return self._result(room_id, warning)
        except (OSError, ValueError, RuntimeError) as exc:
            await self._drop(room_id, hub["role"])
            if retrying and not self._permanent(exc):
                return dict(ok=False, room_id=room_id, retry=True, error=str(exc))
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
            async with self._open_project(root):
                room = find_room(self.core.state, room_id)
                if not room or room.get("deleted_at") or not room.get("hub"):
                    raise ValueError(self._text("project_room_not_found", room_id=room_id))
                if updated_invite is not None and room["hub"]["role"] != "client":
                    raise ValueError(self._text("hub_role_required"))
                replacement = self._parse_invite(updated_invite) if updated_invite is not None else None
                return await self._reconnect_locked(root, deepcopy(room), replacement, manual=True)

    async def _disable(self, room_id, role):
        async with self._lock, self.parts.projects.switch_lock:
            root, _ = await self._room(room_id)
            async with self._open_project(root):
                state = self.core.snapshot()
                room = find_room(state, room_id)
                if not room or room.get("deleted_at") or room.get("hub", {}).get("role") != role:
                    raise ValueError(self._text("hub_role_required"))
                if any(item.get("room_id") == room_id and is_active(item)
                       for item in (*all_runs(state), *all_requests(state))):
                    raise RuntimeError(self._text("hub_ai_running"))
                await self._save_hub(room_id, auto_connect=False)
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
            self._changed(check_badges=True)

    async def _forget(self, room_id):
        connection = self._connections.pop(room_id, None)
        if connection:
            async with connection.incoming_lock:
                await hub_sync.discard_incoming(self.core, connection, room_id, self._transfers.get(room_id, {}))
        return connection

    async def _drop(self, room_id, role):
        connection = await self._forget(room_id)
        if connection:
            await connection.client.close()
        if role == "host" and self._host:
            await self._host.remove_room(room_id)
        await self._release_unused()

    def _schedule(self, coroutine):
        if self._closing:
            coroutine.close()
            return
        task = asyncio.create_task(coroutine)
        self._background.add(task)
        task.add_done_callback(self._background_done)
        return task

    def _background_done(self, task):
        self._background.discard(task)
        if not task.cancelled() and (exc := task.exception()) is not None:
            self.core.events.put({"type": "ERROR", "error": str(exc)})

    async def shutdown(self):
        self._closing = True
        self._interrupted.update(self._retries)
        self._cancel_retries()
        self._cancel_watch()
        async with self._connect_lock, self._lock:
            self._interrupted.update(self._connections)
            for room_id, connection in tuple(self._connections.items()):
                await self._drop(room_id, connection.role)
        if self._background:
            await asyncio.gather(*tuple(self._background), return_exceptions=True)
