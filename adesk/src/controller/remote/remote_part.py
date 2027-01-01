from __future__ import annotations

import logging
from pathlib import Path
import threading

from ...conversation.basics import now_iso
from ...project.rooms_state import find_room
from ...remote.devices import DeviceRegistry, format_pairing
from ...remote.qr import qr_image
from ...remote.server import RemoteServer
from ...shell import app_resources
from ...texts import server_text
from .peer_messages import PeerMessages, host_id
from .remote_client import RemoteTargets
from .remote_tunnel import REGION_KEY, RemoteTunnel

ENABLED_KEY = "remote_enabled"
DEVICES_KEY = "remote_devices"
PC_KEY_KEY = "remote_pc_key"
NOTICE_KINDS = ("decision", "reply", "all_done", "failure")

logger = logging.getLogger(__name__)


class RemotePart:
    PART_DEPENDENCIES = ("hub",)

    def __init__(self, core, parts, receive):
        self.core = core
        self.parts = parts
        self._lock = threading.RLock()
        self._server = None
        self._surfaces = None
        self.tunnel = RemoteTunnel(core, self._open_tunnel)
        self.devices = DeviceRegistry(
            lambda: [dict(row) for row in core.store.records.pc().get(DEVICES_KEY, [])],
            lambda rows: core.store.records.save_pc({DEVICES_KEY: rows}),
            lambda: core.store.records.pc().get(PC_KEY_KEY),
            lambda key: core.store.records.save_pc({PC_KEY_KEY: key}),
            on_name=self._sync_target_name,
        )

        self.peers = PeerMessages(core, self.devices, receive)
        self.targets = RemoteTargets(core, self._open_forward, lambda: self.tunnel.address, self.peers)

    def _sync_target_name(self, device_id, name):
        self.targets.rename_host(host_id(device_id), name)

    def _open_tunnel(self, port_spec, region, new_key):
        return self.parts.hub.open_remote_tunnel(port_spec, region=region, new_key=new_key)

    def _host_id(self):
        return host_id(self.core.store.records.pc_id())

    def _open_forward(self, address):
        return self.core.call(self.parts.hub.open_remote_forward(address), timeout=900)

    def bind_window_host(self, host):
        self.targets.bind_window_host(host)

    def keeps_awake(self):
        return self._server is not None

    def bind_screen(self, surfaces):
        self._surfaces = {
            kind: ({name: self._mirrored(name, method) for name, method in api.items()}, render)
            for kind, (api, render) in surfaces.items()
        }
        self.resume()

    def _mirrored(self, _name, method):
        def mirror(*args):
            with self.core.events.recording() as sent:
                result = method(*args)
            if isinstance(result, dict):
                state = result.get("state")
                if state and "STATE_CHANGED" not in sent:
                    self.core.events.put({"type": "STATE_CHANGED", "state": state})
            return result

        return mirror

    def _enabled(self):
        return self.core.store.records.pc().get(ENABLED_KEY) is True

    def resume(self):
        with self._lock:
            if self._surfaces is None or self._server is not None or not self._enabled():
                return
            server = RemoteServer(self.devices, self._surfaces, host_name=self.targets.name,
                                  host_id=self._host_id, peers=self.peers,
                                  app_version=lambda: app_resources.app_version(app_resources.resource_dir()))
            try:
                server.start()
            except OSError as exc:
                self.core.events.put({"type": "ERROR", "error": server_text(None, "remote_start_failed", detail=exc)})
                return
            self._server = server
            self.tunnel.start(server.port)

    def close(self):
        self.targets.close()
        self._stop_server()

    def _stop_server(self):
        with self._lock:
            server, self._server = self._server, None
            self.tunnel.stop()
        if server is not None:
            server.stop()

    def connected_pc_names(self):
        title = self.targets.connected_title()
        names = [title] if title else []
        server = self._server
        if server:
            connected = server.streams.connected_ids()
            names.extend(row["name"] for row in self.devices.devices()
                         if row["kind"] == "pc" and row["id"] in connected)
        return names

    def offer_events(self, events):
        server = self._server
        if server is not None:
            server.streams.offer(events)

    def offer_state(self, state):
        try:
            self.offer_events([{"type": "STATE_CHANGED", "state": state}])
        except Exception:
            logger.warning("Failed to offer state to remote screens", exc_info=True)

    def notify_attention(self, kind, room, root, make_line=None):
        server = self._server
        if server is None or room is None or kind not in NOTICE_KINDS:
            return
        root = str(root or "")
        notice = dict(kind=kind, room_id=room["id"], room_name=room.get("title") or "",
                      project_root=root, project_name=Path(root).name, at=now_iso())
        try:
            line = make_line() if make_line else ""
        except Exception:
            logger.warning("Failed to build a notice line: %s", kind)
            line = ""
        if line:
            notice["line"] = line
        server.notices.publish(notice)

    def remote_mark_seen(self, room_id):
        server = self._server
        if server is not None and find_room(self.core.state, room_id) is not None:
            server.notices.mark_seen(room_id)
        return dict(ok=True)

    def remote_get_state(self):
        with self._lock:
            server = self._server
            status, error = self.tunnel.status()
            connected = server.streams.connected_ids() if server else set()
            targets = self.targets.target_ids()
            devices = self.devices.devices()
            for row in devices:
                row["connected"] = row["id"] in connected
                matched = targets.get(host_id(row["id"])) if row["kind"] == "pc" else None
                row["target_id"] = matched[0] if matched else None
                if matched and matched[1]:
                    row["name"] = matched[1]
            return dict(ok=True, enabled=self._enabled(), running=server is not None,
                        port=server.port if server else None, status=status, error=error,
                        code_active=self.devices.code_active(), pc_key_expires_at=self.devices.pc_key_expires(),
                        devices=devices, client=self.targets.snapshot())

    def remote_set_enabled(self, enabled):
        with self._lock:
            self.core.store.records.save_pc({ENABLED_KEY: enabled is True})
        if enabled is True:
            self.resume()
        else:
            self._stop_server()
            self.devices.discard_code()
            self.devices.discard_pc_key()
        return self.remote_get_state()

    def _issue(self, create):
        with self._lock:
            if self._server is None:
                return dict(ok=False, error=server_text(None, "remote_not_running")), None
            address = self.tunnel.address
            if not address:
                return dict(ok=False, error=server_text(None, "remote_not_ready")), None
            code, lifetime = create()
        return dict(ok=True, invite=format_pairing(address, code)), (code, lifetime)

    def remote_new_code(self):
        result, issued = self._issue(self.devices.new_code)
        if issued is None:
            return result
        code, seconds = issued
        return dict(result, code=code, qr=qr_image(result["invite"]), expires_in=seconds)

    def remote_new_pc_key(self):
        result, issued = self._issue(self.devices.new_pc_key)
        return result if issued is None else dict(result, expires_at=issued[1])

    def remote_discard_pc_key(self):
        self.devices.discard_pc_key()
        return self.remote_get_state()

    def _close_streams(self, device_id):
        server = self._server
        if server is not None:
            server.close_device(device_id)

    def remote_revoke_device(self, device_id):
        pc = any(row["id"] == device_id and row["kind"] == "pc" for row in self.devices.devices())
        removed = self.devices.revoke(device_id)
        self._close_streams(device_id)
        if not removed:
            return dict(ok=False, error=server_text(None, "remote_device_missing"))
        if pc:
            self.targets.remove_host(host_id(device_id))
        return self.remote_get_state()

    def _revoke_all(self, saved=None):
        with self._lock:
            self.devices.revoke_all()
            server = self._server
            if server is not None:
                server.close_streams()
            self.tunnel.rotate(server.port if server else None, saved)

    def remote_revoke_all(self):
        self._revoke_all()
        return self.remote_get_state()

    def _region_details(self, address):
        saved = self.core.store.records.pc().get(REGION_KEY, "")
        return self.core.call(self.parts.hub.region_details(address, saved), timeout=900)

    def remote_get_region(self):
        return dict(ok=True, **self._region_details(self.tunnel.address))

    def remote_set_region(self, region):
        not_running = dict(ok=False, error=server_text(None, "remote_not_running"))
        if self._server is None:
            return not_running
        codes = [entry["code"] for entry in self._region_details("")["regions"]]
        if not codes or region not in ["auto", *codes]:
            return dict(ok=False, error=server_text(None, "hub_tailcat_region_change_failed"))
        with self._lock:
            if self._server is None:
                return not_running
            self._revoke_all({REGION_KEY: "" if region == "auto" else region})
        return self.remote_get_state()

    def _client_state(self, result):
        return self.remote_get_state() if result is None else result

    def remote_connect(self, invite):
        return self._client_state(self.targets.pair(invite))

    def remote_open_target(self, target_id):
        return self._client_state(self.targets.open(target_id))

    def remote_remove_target(self, target_id):
        return self._client_state(self.targets.remove(target_id))

    def remote_set_client_name(self, name):
        return self._client_state(self.targets.set_name(name))
