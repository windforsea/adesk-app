from __future__ import annotations

import asyncio
from copy import deepcopy
from itertools import chain
import time

from ...hub.client import HubClientError
from ...hub.tailcat import TailcatBlockedError
from ...project.rooms_state import find_room, hub_room

_PERMANENT_CODES = {"auth", "version", "repo"}
_RECONNECT_REASONS = {"closed", "timeout", "bye:queue_full"}
_RESPONDING = {"direct", "relay"}
_WATCH_POLL = 1


class HubReconnectMixin:
    reconnect_delays = (5, 10, 20, 40)
    reconnect_interval = 60
    reconnect_period = 600

    @staticmethod
    def _permanent(exc):
        return isinstance(exc, TailcatBlockedError) or (
            isinstance(exc, HubClientError) and exc.code in _PERMANENT_CODES)

    def _waits(self):
        deadline = time.monotonic() + self.reconnect_period
        delays = iter(self.reconnect_delays)
        while (delay := next(delays, self.reconnect_interval)) <= deadline - time.monotonic():
            yield delay

    def _record(self, root, role, reason, **details):
        summary = " ".join(f"{key}={value}" for key, value in dict(role=role, reason=reason, **details).items())
        self.core.store.records.error("hub_disconnect", summary, project_root=root)

    @staticmethod
    def _process_details(process):
        if process is None or process.alive():
            return {}
        return dict(tailcat_exit=process.exit_code, tailcat_lines=" | ".join(process.last_lines[-5:]))

    def schedule_startup(self):
        self._schedule(self._auto_connect(self.parts.projects.recent_project_roots()))

    def schedule_project(self, root):
        self._schedule(self._auto_connect([root]))

    def resume_after_shutdown(self):
        if not self._closing:
            return
        self._closing = False
        lost = {item for item in self._attempted if item[1] in self._interrupted}
        self._interrupted.clear()
        self._attempted -= lost
        roots = [root for root, _ in lost] + list(self.parts.projects.recent_project_roots())
        self._schedule(self._auto_connect(list(dict.fromkeys(roots))))

    async def _auto_connect(self, roots):
        try:
            registered = await asyncio.to_thread(self._links.registered_roots)
        except (OSError, ValueError, RuntimeError):
            return
        for root in roots:
            if str(root) not in registered:
                continue
            async with self._lock, self.parts.projects.switch_lock:
                if self._closing:
                    return
                try:
                    room = await self._project_hub_room(root)
                    if not room or (root, room["id"]) in self._attempted:
                        continue
                    if not await asyncio.to_thread(self._links.allows, root, room):
                        continue
                    self._attempted.add((root, room["id"]))
                    async with self._open_project(root):
                        current = hub_room(self.core.state)
                        if current and current["id"] == room["id"]:
                            await self._reconnect_locked(root, deepcopy(current))
                except (OSError, ValueError, RuntimeError):
                    continue

    async def _lost(self, room_id, connection):
        async with self._lock, self.parts.projects.switch_lock:
            if self._connections.get(room_id) is not connection:
                return
            forward = self._forwards.get(connection.endpoint[0]) if connection.endpoint else None
            details = self._process_details(forward[1] if forward else None)
            await self._drop(room_id, connection.role)
            self.core.release_idle_project_lock(connection.root)
            reason = "sync_failed" if connection.sync_failed else connection.client.close_reason
            self._record(connection.root, connection.role, reason, path=connection.path,
                         seconds=round(time.monotonic() - connection.connected_at), **details)
            if reason in _RECONNECT_REASONS and not self._closing:
                self._start_retry(connection.root, room_id, connection.role)
            self._changed()

    def _start_retry(self, root, room_id, role):
        self._cancel_retry(room_id)
        task = asyncio.create_task(self._retry(root, room_id, role))
        self._retries[room_id] = task
        task.add_done_callback(lambda done: self._retry_done(room_id, done))

    def _retry_done(self, room_id, task):
        if self._retries.get(room_id) is task:
            del self._retries[room_id]
            self._changed()
        if not task.cancelled() and (exc := task.exception()) is not None:
            self.core.events.put({"type": "ERROR", "error": str(exc)})

    def _cancel_retry(self, room_id):
        task = self._retries.pop(room_id, None)
        if task is not None:
            task.cancel()

    def _cancel_retries(self):
        for room_id in tuple(self._retries):
            self._cancel_retry(room_id)

    async def _retry(self, root, room_id, role):
        error = self._text("hub_reconnect_failed" if role == "client" else "hub_disconnected")
        for delay in self._waits():
            await asyncio.sleep(delay)
            try:
                room = await self._project_hub_room(root)
                if not room or room["id"] != room_id or not await asyncio.to_thread(self._links.allows, root, room):
                    return
                binary = await self._binary() if role == "client" else None
            except (OSError, ValueError, RuntimeError):
                continue
            if role == "client":
                path = await asyncio.to_thread(self.tunnel.probe_path, binary, room["hub"]["invite"]["address"])
                if path not in _RESPONDING:
                    continue
            async with self._lock, self.parts.projects.switch_lock:
                if self._closing or self.connected(room_id):
                    return
                async with self._open_project(root):
                    current = find_room(self.core.state, room_id)
                    if not current or current.get("deleted_at") or not current.get("hub"):
                        return
                    result = await self._reconnect_locked(root, deepcopy(current), retrying=True)
                if not result["ok"]:
                    self.core.release_idle_project_lock(root)
                if not result.get("retry"):
                    return
                if role == "host":
                    error = result["error"]
        async with self._lock:
            if self._closing or self.connected(room_id):
                return
            if role == "client":
                self._reconnect_failed.add(room_id)
            self._errors[room_id] = error
            self._record(root, role, "reconnect_gave_up", seconds=self.reconnect_period)

    def _watch(self, server):
        if self._closing:
            return
        task = asyncio.create_task(self._watch_server(server, self._host.port))
        self._watcher = task
        task.add_done_callback(self._watch_done)

    def _watch_done(self, task):
        if self._watcher is task:
            self._watcher = None
        if not task.cancelled() and (exc := task.exception()) is not None:
            self.core.events.put({"type": "ERROR", "error": str(exc)})

    def _cancel_watch(self):
        task, self._watcher = self._watcher, None
        if task is not None:
            task.cancel()

    async def _watch_server(self, server, port):
        started = time.monotonic()
        while not await asyncio.to_thread(server.wait, _WATCH_POLL):
            if self._server is not server or self._closing:
                return
        if self._server is not server or self._closing:
            return
        rooms = [room_id for room_id, connection in self._connections.items() if connection.role == "host"]
        root = next((self._connections[room_id].root for room_id in rooms), None)
        self._record(root, "host", "tailcat_exit", seconds=round(time.monotonic() - started),
                     **self._process_details(server))
        error = None
        for delay in chain((0,), self._waits()):
            await asyncio.sleep(delay)
            async with self._lock, self.parts.projects.switch_lock:
                if self._server is not server or self._closing:
                    return
                try:
                    self._server = await self._start_host_tunnel(port)
                except (OSError, RuntimeError) as exc:
                    error = str(exc)
                    if isinstance(exc, TailcatBlockedError):
                        break
                    continue
                self._watch(self._server)
                await self._refresh_host_addresses(self._server.address)
                self._changed()
                return
        async with self._lock:
            if self._server is not server or self._closing:
                return
            self._server = None
            for room_id in rooms:
                self._errors[room_id] = error
            self._record(root, "host", "tailcat_restart_failed", error=error)
            self._changed()
