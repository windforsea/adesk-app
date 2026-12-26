from __future__ import annotations

import asyncio

from ...git import branch_ops
from ...git.host_commit import git_checked
from ...hub import invite
from ...hub.client import HubClient
from ...project.computer_project import is_computer_project
from ...storage.store_settings import state_settings


class HubInvitesMixin:
    def hub_prepare(self, payload):
        return self.core.call(self._prepare(payload), timeout=240)

    def hub_invite(self, room_id):
        return self.core.call(self._read_invite(room_id), timeout=120)

    def hub_new_code(self, room_id):
        return self.core.call(self._new_code(room_id), timeout=120)

    def hub_set_region(self, room_id, region):
        return self.core.call(self._set_region(room_id, region), timeout=300)

    async def _read_invite(self, room_id):
        async with self._lock:
            return await self._invite(room_id)

    async def _prepare(self, payload):
        mode = payload.get("mode")
        if mode not in ("host", "project", "clone"):
            raise ValueError(self._text("hub_join_mode_invalid"))
        root = self._root(payload) if mode != "clone" else None
        if root and is_computer_project(root, self.core.store.data_dir):
            raise ValueError(self._text("hub_local_project"))
        async with self._lock:
            self._check_open()
            if mode == "host":
                remote = await asyncio.to_thread(branch_ops.remote_name, root)
                base = await asyncio.to_thread(branch_ops.base_branch, root, remote)
            else:
                address, port, code = self._parse_invite(payload.get("invite"))
                try:
                    process, _ = await self._forward((address, port))
                    info = await HubClient(**self._identity()).repo_info(process.local_port, code)
                finally:
                    await self._release_unused()
                base = info["base"]
                if root and await asyncio.to_thread(branch_ops.root_commit, root) != info["root_commit"]:
                    raise ValueError(self._text("hub_repo_mismatch"))
            current = await asyncio.to_thread(git_checked, root, "branch", "--show-current") if root else base
            settings = state_settings(self.core.state)
            name = settings.get("worker") or self._text("default_user_name")
            return dict(ok=True, needs_branch=current.rstrip("\r\n") == base,
                        branch="-".join(name.split()),
                        folder_name=self._repo_name(info["remote_url"]) if mode == "clone" else "")

    def _require_host_role(self, room):
        if room["hub"]["role"] != "host":
            raise ValueError(self._text("hub_role_required"))

    def _require_host_connected(self, room_id):
        if not self._host or not self.connected(room_id):
            raise RuntimeError(self._text("hub_disconnected"))

    async def _invite(self, room_id):
        _, room = await self._room(room_id)
        hub = room["hub"]
        relay = {}
        if hub["role"] == "host":
            self._require_host_connected(room_id)
            address, port = hub["address"], self._host.port
            relay = await self.region_details(address, self.core.store.load_settings()["hub_region"])
        else:
            address, port = hub["invite"]["address"], hub["invite"]["port"]
        connection = self._connections.get(room_id)
        return dict(ok=True, invite=invite.format_invite(address, port, hub["code"]),
                    path=connection.path if connection else "unknown", address_changed=room_id in self._address_changed,
                    **relay)

    async def _set_region(self, room_id, region):
        async with self._lock, self.parts.projects.switch_lock:
            self._check_open()
            _, room = await self._room(room_id)
            self._require_host_role(room)
            self._require_host_connected(room_id)
            if not isinstance(region, str) or not region.strip():
                raise ValueError(self._text("hub_tailcat_region_change_failed"))
            try:
                await self._change_host_region(region.strip())
            except (OSError, RuntimeError) as exc:
                raise RuntimeError(self._text("hub_tailcat_region_change_failed")) from exc
            self._changed()
            return await self._invite(room_id)

    async def _new_code(self, room_id):
        async with self._lock, self.parts.projects.switch_lock:
            root, room = await self._room(room_id)
            self._require_host_role(room)
            self._require_host_connected(room_id)
            with self.core.project_context(root):
                hub = room["hub"]
                first = await asyncio.to_thread(branch_ops.root_commit, root)
                code = await self._host.rotate_code(room_id)
                await self._forget(room_id)
                try:
                    await self._save_hub(room_id, code=code)
                    hub["code"] = code
                    await self._join(root, room, self._host.port, first)
                except BaseException:
                    await self._drop(room_id, "host")
                    self.core.release_idle_project_lock(root)
                    self._changed()
                    raise
            self._changed()
            return await self._invite(room_id)
