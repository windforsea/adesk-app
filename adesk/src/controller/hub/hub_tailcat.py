from __future__ import annotations

import asyncio

from ...hub.tailcat import TailcatBlockedError
from ...project.rooms_state import find_room
from ...remote.devices import TUNNEL_PORT

_HOST_KEY = "adesk-hub"
_REMOTE_KEY = "adesk-remote"


class HubTailcatMixin:
    async def _probe(self, room_id, binary, address):
        connection = self._connections[room_id]
        try:
            connection.path = await asyncio.to_thread(self.tunnel.probe_path, binary, address)
        except (OSError, RuntimeError):
            connection.path = "unknown"
        self._changed()

    async def _forward(self, endpoint):
        address, port = endpoint
        async with self._forward_lock:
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

    async def _release_forwards(self):
        used = {connection.endpoint[0] for connection in self._connections.values() if connection.endpoint}
        used.add(self._connecting_address)
        for address in self._forwards.keys() - used:
            _, process, _ = self._forwards.pop(address)
            await asyncio.to_thread(process.stop)

    async def _release_unused(self):
        if self._host and self._host.port is None:
            self._host = None
            if self._server:
                server, self._server = self._server, None
                await asyncio.to_thread(server.stop)
        await self._release_forwards()

    def _progress_changed(self, percent):
        self._progress = percent
        self.core.publish()

    def _tailcat_notice(self, message, *, warning=False):
        self.tunnel.show_notice(self._text("hub_tailcat_notice_title"), self._text(message), warning=warning)

    async def _binary(self):
        loop = asyncio.get_running_loop()
        self._progress_changed(0)
        try:
            return await asyncio.to_thread(
                self.tunnel.ensure_binary, self.core.store.data_dir / "tools",
                lambda percent: loop.call_soon_threadsafe(self._progress_changed, percent),
                first_run=lambda: loop.call_soon_threadsafe(self._tailcat_notice, "hub_tailcat_first_run"),
            )
        finally:
            self._progress_changed(None)

    async def _start_tailcat(self, start, *args, **kwargs):
        try:
            return await asyncio.to_thread(start, *args, **kwargs)
        except TailcatBlockedError as exc:
            if not self._tailcat_blocked_notified:
                self._tailcat_blocked_notified = True
                self._tailcat_notice("hub_tailcat_blocked_notice", warning=True)
            exc.args = (self._text("hub_tailcat_blocked"),)
            raise

    def _save_region(self, settings, region):
        settings = dict(settings, hub_region=region)
        self.core.store.save_settings(settings)
        self.parts.settings.sync_open_slots_settings(settings)

    async def _start_host_tunnel(self, port, *, binary=None):
        binary = binary or await self._binary()
        settings = self.core.store.load_settings()
        region = settings["hub_region"].strip()
        server = await self._start_tailcat(self.tunnel.start_server, binary, port, _HOST_KEY,
                                           region=region or None, force_key=not region)
        if not region:
            try:
                region_id = await asyncio.to_thread(self.tunnel.parse_region, binary, server.address)
                self._save_region(settings, str(region_id))
            except BaseException:
                await asyncio.to_thread(server.stop)
                raise
        return server

    async def open_remote_tunnel(self, port_spec, *, region="", new_key=False):
        binary = await self._binary()
        return await self._start_tailcat(self.tunnel.start_server, binary, port_spec, _REMOTE_KEY,
                                         region=region or None, force_key=new_key)

    async def open_remote_forward(self, address):
        binary = await self._binary()
        return await self._start_tailcat(self.tunnel.start_forward, binary, address, TUNNEL_PORT)

    async def region_details(self, address, saved):
        try:
            binary = await self._binary()
            if not address:
                return dict(region=saved, regions=await asyncio.to_thread(self.tunnel.list_regions, binary))
            region_id, regions = await asyncio.gather(
                asyncio.to_thread(self.tunnel.parse_region, binary, address),
                asyncio.to_thread(self.tunnel.list_regions, binary),
            )
        except (OSError, RuntimeError):
            return dict(region=saved, regions=[])
        return dict(region=next((entry for entry in regions if entry["id"] == region_id), str(region_id)),
                    regions=regions)

    async def _change_host_region(self, region):
        binary = await self._binary()
        settings = self.core.store.load_settings()
        selected = await self._start_tailcat(self.tunnel.set_region_key, binary, _HOST_KEY, region)
        self._save_region(settings, selected)
        previous = self._server
        self._cancel_watch()
        try:
            if previous is not None:
                await asyncio.to_thread(previous.stop)
            server = await self._start_host_tunnel(self._host.port, binary=binary)
        except (OSError, RuntimeError):
            if previous is not None:
                self._watch(previous)
            raise
        self._server = server
        self._watch(server)
        await self._refresh_host_addresses(server.address)

    async def _refresh_host_addresses(self, address):
        for room_id, connection in self._connections.items():
            if connection.role != "host":
                continue
            with self.core.project_context(connection.root):
                room = find_room(self.core.snapshot(), room_id)
                if room["hub"]["address"] != address:
                    await self._save_hub(room_id, address=address)
                    self._address_changed.add(room_id)
