from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
import time

from ..hub import invite
from ..texts import server_text

CODE_SECONDS = 600
CODE_ATTEMPTS = 5
PC_KEY_SECONDS = 7 * 24 * 60 * 60
SEEN_SAVE_SECONDS = 60
NAME_LIMIT = 60
TUNNEL_PORT = 7480
INVITE_PREFIX = "adesk-remote"
KINDS = ("phone", "pc")
DEVICE_ID = re.compile(r"[A-Za-z0-9-]{8,64}")
PAIRING = re.compile(rf"{INVITE_PREFIX}:([^:\s]+):{TUNNEL_PORT}:([A-Za-z0-9]{{4}}-[A-Za-z0-9]{{4}})")


def _digest(token):
    return hashlib.sha256(token.encode("utf-8", errors="replace")).hexdigest()


def clean_name(name):
    return name.strip()[:NAME_LIMIT].strip() if isinstance(name, str) else ""


def valid_identity(device_id, kind, name):
    return (isinstance(device_id, str) and DEVICE_ID.fullmatch(device_id) is not None
            and kind in KINDS and isinstance(name, str))


def format_pairing(address, code):
    if not invite.TAILCAT_ADDRESS.fullmatch(address):
        raise ValueError(server_text(None, "remote_bad_request"))
    normalized = invite.normalize_code(code)
    return f"{INVITE_PREFIX}:{address}:{TUNNEL_PORT}:{normalized[:4]}-{normalized[4:]}"


def parse_pairing(text):
    match = PAIRING.fullmatch(text.strip()) if isinstance(text, str) else None
    if match is None or not invite.TAILCAT_ADDRESS.fullmatch(match[1]):
        raise ValueError(server_text(None, "remote_invalid_invite"))
    return match[1], invite.normalize_code(match[2])


class DeviceRegistry:
    def __init__(self, load, save, load_key, save_key, clock=time.time, on_name=None):
        self._load = load
        self._save = save
        self._load_key = load_key
        self._save_key = save_key
        self._key_failures = 0
        self._clock = clock
        self._on_name = on_name
        self._lock = threading.RLock()
        self._code = None
        self._expires = 0.0
        self._failures = 0

    def new_code(self):
        with self._lock:
            self._code = invite.new_code()
            self._expires = self._clock() + CODE_SECONDS
            self._failures = 0
            return self._code, CODE_SECONDS

    def discard_code(self):
        with self._lock:
            self._code = None

    def code_active(self):
        with self._lock:
            return self._code is not None and self._clock() < self._expires

    def new_pc_key(self):
        with self._lock:
            code = invite.new_code()
            expires = self._clock() + PC_KEY_SECONDS
            self._save_key(dict(sha256=_digest(code), expires_at=expires))
            self._key_failures = 0
            return code, expires

    def discard_pc_key(self):
        with self._lock:
            self._save_key(None)

    def pc_key_expires(self):
        with self._lock:
            key = self._pc_key()
            return key["expires_at"] if key else None

    def _pc_key(self):
        key = self._load_key()
        return key if key and self._clock() < key["expires_at"] else None

    def _spend(self, code, kind):
        if self._code is not None and self._clock() >= self._expires:
            self._code = None
        key = self._pc_key() if kind == "pc" else None
        try:
            given = invite.normalize_code(code if isinstance(code, str) else "")
        except ValueError:
            given = ""
        if self._code is not None and hmac.compare_digest(given.encode("ascii"), self._code.encode("ascii")):
            self._code = None
            return True
        if key and hmac.compare_digest(_digest(given), key["sha256"]):
            self._save_key(None)
            return True
        if self._code is not None:
            self._failures += 1
            if self._failures >= CODE_ATTEMPTS:
                self._code = None
        if key:
            self._key_failures += 1
            if self._key_failures >= CODE_ATTEMPTS:
                self._save_key(None)
        return False

    def _rows(self):
        rows = self._load()
        kept = [row for row in rows if row.get("id")]
        if len(kept) != len(rows):
            self._save(kept)
        return kept

    def pair(self, code, name, device_id, kind):
        cleaned = clean_name(name)
        with self._lock:
            if not self._spend(code, kind):
                return None
            token = secrets.token_urlsafe(32)
            now = self._clock()
            row = dict(id=device_id, kind=kind, token_sha256=_digest(token), name=cleaned,
                       registered_at=now, last_seen_at=now)
            rows = self._rows()
            for index, previous in enumerate(rows):
                if previous["id"] == device_id:
                    rows[index] = row
                    break
            else:
                rows.append(row)
            self._save(rows)
        if cleaned and self._on_name is not None:
            self._on_name(device_id, cleaned)
        return token, device_id

    def _match_token(self, token):
        if not token:
            return None
        digest = _digest(token)
        rows = self._rows()
        for row in rows:
            if hmac.compare_digest(row["token_sha256"], digest):
                now = self._clock()
                if now - row.get("last_seen_at", 0) >= SEEN_SAVE_SECONDS:
                    row["last_seen_at"] = now
                    self._save(rows)
                return row
        return None

    def verify(self, token):
        with self._lock:
            row = self._match_token(token)
            return row["id"] if row else None

    def verify_device(self, token):
        with self._lock:
            row = self._match_token(token)
            if row is None:
                return None
            return row["id"], ("pc" if row.get("kind") == "pc" else "phone")

    def name_of(self, device_id):
        with self._lock:
            return next((row.get("name", "") for row in self._rows() if row["id"] == device_id), None)

    def rename(self, device_id, name):
        name = clean_name(name)
        if not name:
            return False
        updated = False
        with self._lock:
            rows = self._rows()
            for row in rows:
                if row["id"] == device_id:
                    row["name"] = name
                    self._save(rows)
                    updated = True
                    break
        if updated and self._on_name is not None:
            self._on_name(device_id, name)
        return updated

    def revoke(self, device_id):
        with self._lock:
            rows = self._rows()
            kept = [row for row in rows if row["id"] != device_id]
            if len(kept) == len(rows):
                return False
            self._save(kept)
            return True

    def revoke_all(self):
        with self._lock:
            self._code = None
            self._save_key(None)
            self._save([])

    def devices(self):
        with self._lock:
            return [dict(id=row["id"], kind=row.get("kind"), name=row.get("name", ""),
                         registered_at=row.get("registered_at"), last_seen_at=row.get("last_seen_at"))
                    for row in self._rows()]
