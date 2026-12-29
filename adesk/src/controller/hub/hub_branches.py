from __future__ import annotations

import asyncio

from ...git import branch_ops
from ...git.host_commit import GitError
from ...hub.client import HubClientError
from ...project.rooms_state import find_room
from ...storage.store import store_records
from . import hub_sync


class HubBranches:
    def __init__(self, core, connections, schedule, changed, text):
        self.core = core
        self._connections = connections
        self._schedule = schedule
        self._changed = changed
        self._text = text

    def connected(self, room_id, connection):
        self._schedule(self._send_branch(room_id, connection))

    def participant_branch(self, room_id, pc_id):
        connection = self._connections.get(room_id)
        if connection:
            for member in connection.participants:
                if member["pc_id"] == pc_id:
                    return (member.get("branch") or {}).get("branch")
        return None

    def branch_changed(self, root):
        for room_id, connection in self._connections.items():
            if connection.root == root and connection.client.connected:
                self._schedule(self._send_branch(room_id, connection))

    async def _send_branch(self, room_id, connection):
        async with connection.branch_lock:
            if self._connections.get(room_id) is not connection or not connection.client.connected:
                return
            room = find_room(self.core.slot_state(connection.root), room_id)
            if not room or room.get("deleted_at"):
                return
            hub = room["hub"]
            try:
                branch = await asyncio.to_thread(branch_ops.branch_status, connection.root, hub["remote"], hub["base"])
                if self._connections.get(room_id) is connection:
                    await connection.client.send(dict(type="branch_status", branch=branch))
            except (GitError, HubClientError) as exc:
                store_records(self.core.store).error("hub_branch_status_failed", str(exc), project_root=connection.root)
                return
            if connection.base_update is not None:
                connection.base_update["behind"] = branch["behind"]
                self._changed(check_badges=True)

    async def _refresh_base(self, root, hub):
        try:
            result = await asyncio.to_thread(
                branch_ops.refresh_worktree, root, hub["worktree"], hub["remote"], hub["base"],
            )
        except (GitError, OSError) as exc:
            return dict(status="failed", path=hub["worktree"], error=str(exc))
        if result["status"] == "dirty":
            result["warning"] = self._text("hub_worktree_dirty", path=result["path"])
        return result

    async def base_pushed(self, root, room, commit):
        room_id, hub = room["id"], room["hub"]
        connection = self._connections.get(room_id)
        notice_error = None
        if connection and connection.client.connected:
            try:
                await connection.client.send(dict(type="base_updated", commit=commit))
            except HubClientError as exc:
                notice_error = str(exc)
        else:
            notice_error = self._text("hub_disconnected")
        if connection:
            async with connection.base_lock:
                worktree = await self._refresh_base(root, hub)
        else:
            worktree = await self._refresh_base(root, hub)
        result = dict(worktree=worktree)
        if notice_error:
            result["notice_error"] = notice_error
        return result

    async def base_received(self, room_id, connection, hub, own_pc, packet):
        if hub["role"] == "host":
            await hub_sync.save_packet(self.core, connection.root, room_id, own_pc, packet)
        if packet["pc_id"] != own_pc:
            self._schedule(self._refresh_received_base(room_id, connection, hub, packet))

    async def _refresh_received_base(self, room_id, connection, hub, packet):
        async with connection.base_lock:
            if self._connections.get(room_id) is not connection:
                return
            worktree = await self._refresh_base(connection.root, hub)
            if self._connections.get(room_id) is not connection:
                return
            connection.base_update = dict(commit=packet["commit"], name=packet["name"],
                                          behind=None, worktree=worktree)
            self._changed()
            await self._send_branch(room_id, connection)
