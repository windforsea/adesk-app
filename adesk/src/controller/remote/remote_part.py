from __future__ import annotations

import hashlib
import logging
import os
from pathlib import Path
import platform
import threading

from ...conversation.basics import now_iso
from ...project.computer_project import is_computer_project
from ...project.rooms_state import find_room
from ...remote.devices import DeviceRegistry, clean_name, format_pairing
from ...remote.qr import qr_image
from ...remote.server import RemoteServer
from ...shell import app_resources
from ...storage.store_settings import normalize_project_root
from ...texts import server_text
from .remote_client import RemoteTargets
from .remote_tunnel import REGION_KEY, RemoteTunnel

ENABLED_KEY = "remote_enabled"
DEVICES_KEY = "remote_devices"
SELECTION_METHODS = ("select_room", "select_project_chat", "create_project_chat")
PROJECT_METHODS = ("select_project_chat", "create_project_chat")
GIT_METHODS = ("push_project", "pull_project")
HOST_ID_PREFIX = "adesk-remote-host:"
NOTICE_KINDS = ("decision", "reply", "all_done", "failure")

logger = logging.getLogger(__name__)


class RemotePart:
    PART_DEPENDENCIES = ("hub",)

    def __init__(self, core, parts):
        self.core = core
        self.parts = parts
        self._lock = threading.RLock()
        self._server = None
        self._api = None
        self._render = None
        self.tunnel = RemoteTunnel(core, self._open_tunnel)
        self.targets = RemoteTargets(core, self._open_forward, lambda: self.tunnel.address)
        self.devices = DeviceRegistry(
            lambda: [dict(row) for row in core.store.records.pc().get(DEVICES_KEY, [])],
            lambda rows: core.store.records.save_pc({DEVICES_KEY: rows}),
        )

    def _open_tunnel(self, port_spec, region, new_key):
        return self.parts.hub.open_remote_tunnel(port_spec, region=region, new_key=new_key)

    def _host_id(self):
        seed = HOST_ID_PREFIX + self.core.store.records.pc_id()
        return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]

    def _open_forward(self, address):
        return self.core.call(self.parts.hub.open_remote_forward(address), timeout=900)

    def bind_window_host(self, host):
        self.targets.bind_window_host(host)

    def keeps_awake(self):
        return self._server is not None

    def bind_screen(self, api, render):
        self._api = {name: self._mirrored(name, method) for name, method in api.items()}
        self._render = render
        self.resume()

    def _mirrored(self, name, method):
        if name in GIT_METHODS:
            return self._announce_git(method)
        if name not in SELECTION_METHODS:
            return method

        def select(*args):
            if name in PROJECT_METHODS:
                self._require_registered(args[0] if args else None)
            result = method(*args)
            if isinstance(result, dict) and result.get("ok"):
                if result.get("state"):
                    self.core.events.put({"type": "STATE_CHANGED", "state": result["state"]})
                self.core.events.put({"type": "PROJECT_CHATS_CHANGED"})
            return result

        return select

    def _announce_git(self, method):
        def transfer(*args):
            try:
                return method(*args)
            finally:
                self.core.events.put({"type": "GIT_STATUS_CHANGED"})

        return transfer

    def _require_registered(self, payload):
        raw = payload.get("project_root") if isinstance(payload, dict) else None
        if not raw:
            return
        root = normalize_project_root(raw)
        known = [self.core.root or "", *self.core.store.records.pc().get("recent_projects", [])]
        if (os.path.normcase(root) not in {os.path.normcase(item) for item in known}
                and not is_computer_project(root, self.core.store.data_dir)):
            raise ValueError(server_text(None, "project_registered_required"))

    def _enabled(self):
        return self.core.store.records.pc().get(ENABLED_KEY) is True

    def resume(self):
        with self._lock:
            if self._api is None or self._server is not None or not self._enabled():
                return
            server = RemoteServer(self.devices, self._api, self._render, host_name=platform.node,
                                  host_id=self._host_id,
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
            devices = [dict(row, connected=row["id"] in connected) for row in self.devices.devices()]
            return dict(ok=True, enabled=self._enabled(), running=server is not None,
                        port=server.port if server else None, status=status, error=error,
                        code_active=self.devices.code_active(), devices=devices, client=self.targets.snapshot())

    def remote_set_enabled(self, enabled):
        with self._lock:
            self.core.store.records.save_pc({ENABLED_KEY: enabled is True})
        if enabled is True:
            self.resume()
        else:
            self.devices.discard_code()
            self._stop_server()
        return self.remote_get_state()

    def remote_new_code(self):
        with self._lock:
            if self._server is None:
                return dict(ok=False, error=server_text(None, "remote_not_running"))
            address = self.tunnel.address
            if not address:
                return dict(ok=False, error=server_text(None, "remote_not_ready"))
            code, seconds = self.devices.new_code()
        invite = format_pairing(address, code)
        return dict(ok=True, code=code, invite=invite, qr=qr_image(invite), expires_in=seconds)

    def _close_streams(self, device_id):
        server = self._server
        if server is not None:
            server.close_device(device_id)

    def remote_revoke_device(self, device_id):
        removed = self.devices.revoke(device_id)
        self._close_streams(device_id)
        if not removed:
            return dict(ok=False, error=server_text(None, "remote_device_missing"))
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

    def remote_rename_device(self, device_id, name):
        if not clean_name(name):
            return dict(ok=False, error=server_text(None, "remote_name_required"))
        if not self.devices.rename(device_id, name, on_pc=True):
            return dict(ok=False, error=server_text(None, "remote_device_missing"))
        return self.remote_get_state()
