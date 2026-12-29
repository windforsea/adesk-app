from __future__ import annotations

import logging
import platform
import threading
import uuid

from ...remote import client
from ...remote.devices import clean_name, parse_pairing
from ...texts import server_text

TARGETS_KEY = "remote_targets"
NAME_KEY = "remote_client_name"
FAILURES = dict(revoked="remote_target_revoked", refused="remote_code_refused",
                unreachable="remote_unreachable", failed="remote_target_failed")
OPEN_ERRORS = (OSError, ValueError, RuntimeError)

logger = logging.getLogger(__name__)


def _failure(key, **values):
    return dict(ok=False, error=server_text(None, key, **values))


class _Session:
    def __init__(self, target, forward, generation):
        self.target_id = target["id"]
        self.title = target["name"]
        self.token = target["token"]
        self.address = target["address"]
        self.forward = forward
        self.generation = generation
        self.closed = threading.Event()
        self.version = None


class RemoteTargets:
    check_seconds = 10

    def __init__(self, core, open_forward, own_address):
        self.core = core
        self._open_forward = open_forward
        self._own_address = own_address
        self._operation = threading.Lock()
        self._lock = threading.RLock()
        self._host = None
        self._session = None
        self._generation = 0

    def bind_window_host(self, host):
        self._host = host

    def _rows(self):
        return [dict(row) for row in self.core.store.records.pc().get(TARGETS_KEY, [])]

    def _save(self, rows):
        self.core.store.records.save_pc({TARGETS_KEY: rows})

    def _find(self, target_id):
        return next((row for row in self._rows() if row["id"] == target_id), None)

    def _update(self, target_id, **changes):
        with self._lock:
            rows = self._rows()
            for row in rows:
                if row["id"] == target_id and any(row.get(key) != value for key, value in changes.items()):
                    row.update(changes)
                    self._save(rows)

    def name(self):
        saved = self.core.store.records.pc().get(NAME_KEY)
        return clean_name(saved) or clean_name(platform.node()) or "PC"

    def snapshot(self):
        with self._lock:
            session = self._session
            targets = [dict(id=row["id"], name=row["name"], revoked=row.get("revoked") is True,
                            connected=session is not None and session.target_id == row["id"])
                       for row in self._rows()]
            return dict(name=self.name(), targets=targets)

    def set_name(self, name):
        name = clean_name(name)
        if not name:
            return _failure("remote_name_required")
        with self._lock:
            self.core.store.records.save_pc({NAME_KEY: name})
            session = self._session
        if session is not None:
            status, _ = client.rename(session.forward.local_port, session.token, name)
            if status != "ok":
                return _failure(FAILURES[status])
            self._update(session.target_id, my_name=name)
        return None

    def _drop(self):
        with self._lock:
            self._generation += 1
            session, self._session = self._session, None
            generation = self._generation
        if session is not None:
            session.closed.set()
            session.forward.stop()
        return generation

    def close(self):
        self._drop()
        if self._host is not None:
            self._host.close()

    def _closed_by_user(self, generation):
        with self._lock:
            if generation != self._generation:
                return
        self._drop()

    def _window_failed(self, detail):
        self.core.events.put({"type": "ERROR", "error": server_text(None, "remote_window_failed", detail=detail)})

    def remove(self, target_id):
        with self._lock:
            session = self._session
        if session is not None and session.target_id == target_id:
            self.close()
        with self._lock:
            self._save([row for row in self._rows() if row["id"] != target_id])
        return None

    def _dial(self, address):
        if self._host is None:
            return None, None, _failure("remote_window_unavailable")
        self.close()
        generation = self._generation
        try:
            forward = self._open_forward(address)
        except OPEN_ERRORS as exc:
            return None, None, dict(ok=False, error=str(exc))
        return forward, generation, None

    def pair(self, invite):
        try:
            address, code = parse_pairing(invite)
        except ValueError as exc:
            return dict(ok=False, error=str(exc))
        if address == self._own_address():
            return _failure("remote_self")
        with self._operation:
            forward, generation, failure = self._dial(address)
            if failure:
                return failure
            mine = self.name()
            status, reply = client.pair(forward.local_port, code, mine, self.core.store.records.pc_id())
            token = reply.get("token")
            if status != "ok" or not isinstance(token, str) or not token:
                forward.stop()
                return _failure(FAILURES.get(status, "remote_target_failed"))
            with self._lock:
                rows = self._rows()
                previous = next((row for row in rows if row["address"] == address), None)
                target = dict(id=previous["id"] if previous else uuid.uuid4().hex, address=address, token=token,
                              name=clean_name(reply.get("host")) or "PC", my_name=mine)
                self._save([target, *(row for row in rows if row["address"] != address)])
            return self._enter(_Session(target, forward, generation))

    def open(self, target_id):
        with self._operation:
            target = self._find(target_id)
            if target is None:
                return _failure("remote_target_missing")
            if target["address"] == self._own_address():
                return _failure("remote_self")
            forward, generation, failure = self._dial(target["address"])
            if failure:
                return failure
            return self._enter(_Session(target, forward, generation))

    def _check(self, session):
        status, reply = client.device(session.forward.local_port, session.token)
        if status == "ok":
            session.title = clean_name(reply.get("host")) or session.title
            self._update(session.target_id, name=session.title, revoked=False)
            self._sync_name(session, clean_name(reply.get("name")))
        elif status == "revoked":
            self._update(session.target_id, revoked=True)
        version = reply.get("version")
        return status, version if isinstance(version, str) and version else None

    def _sync_name(self, session, remote_name):
        row = self._find(session.target_id)
        if row is None or not remote_name:
            return
        synced, mine = row.get("my_name"), self.name()
        if remote_name != synced:
            self.core.store.records.save_pc({NAME_KEY: remote_name})
        elif mine != synced:
            if client.rename(session.forward.local_port, session.token, mine)[0] != "ok":
                return
            remote_name = mine
        self._update(session.target_id, my_name=remote_name)

    def _enter_url(self, session):
        status, reply = client.ticket(session.forward.local_port, session.token)
        value = reply.get("ticket")
        if status != "ok" or not isinstance(value, str) or not value:
            return None
        return client.enter_url(session.forward.local_port, value)

    def _enter(self, session):
        status, session.version = self._check(session)
        url = self._enter_url(session) if status == "ok" else None
        if url is None:
            session.forward.stop()
            return _failure(FAILURES.get(status if status != "ok" else "failed", "remote_target_failed"))
        with self._lock:
            if session.generation != self._generation:
                session.forward.stop()
                return None
            self._session = session
        try:
            self._host.open(url, session.title, lambda: self._closed_by_user(session.generation),
                            self._window_failed)
        except OPEN_ERRORS as exc:
            self._drop()
            return _failure("remote_window_failed", detail=exc)
        threading.Thread(target=self._watch, args=(session,), daemon=True, name="remote-target-watch").start()
        return None

    def _watch(self, session):
        moved = False
        while not session.closed.wait(self.check_seconds):
            try:
                if not session.forward.alive():
                    moved = self._reforward(session) or moved
                    if not session.forward.alive():
                        continue
                status, version = self._check(session)
                if status == "revoked":
                    self._host.set_title(server_text(None, "remote_window_revoked", name=session.title))
                    return
                if status != "ok":
                    continue
                changed = version is not None and session.version not in (None, version)
                if moved or changed or self._host.failed():
                    url = self._enter_url(session)
                    if url is None or session.closed.is_set():
                        continue
                    self._host.navigate(url)
                    moved = False
                if version is not None:
                    session.version = version
            except OPEN_ERRORS as exc:
                logger.warning("Remote target check failed: %s", type(exc).__name__)

    def _reforward(self, session):
        forward = self._open_forward(session.address)
        with self._lock:
            if session.generation != self._generation:
                forward.stop()
                return False
            dead, session.forward = session.forward, forward
        dead.stop()
        return True
