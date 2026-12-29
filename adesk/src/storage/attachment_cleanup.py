import time

from ..conversation.basics import all_messages
from ..project.rooms_state import all_rooms
from . import runtime_paths
from .attachment_usage import AttachmentRetirement, protected_attachments
from .runtime_retention import retention_expired, validate_retention_days

PENDING_TTL = 24 * 60 * 60


class AttachmentCleanup(AttachmentRetirement):
    def cleanup_sent_originals(self, state, *, retention_days=14, now=None):
        days = validate_retention_days(retention_days)
        now = time.time() if now is None else now
        protected = protected_attachments(state, self.project_dir)
        retained = self.retire_deleted(state, protected=protected)
        expired = {}
        metadata = {}

        for message in all_messages(state):
            if message.get("deleted_at"):
                continue
            for item in message.get("attachments", []):
                key = (message["room_id"], item["id"])
                meta = self.metadata(*key, metadata)
                sent_at = meta.get("sent_at") if isinstance(meta, dict) else None
                expired_flag = retention_expired(sent_at or message.get("created_at", ""), days, now)
                if not expired_flag:
                    retained.add(key)
                else:
                    expired[key] = meta if isinstance(meta, dict) else item

        for room_id, directory in self._stored_directories(state):
            meta = self._directory_metadata(directory, metadata)
            if not meta or not meta.get("sent_at"):
                continue
            ident = meta.get("id")
            if not runtime_paths.is_full_id(ident) or not ident.startswith(directory.name):
                continue
            key = room_id, ident
            if key in retained or runtime_paths.attachment_dir(self.base, *key) != directory:
                continue
            if retention_expired(meta["sent_at"], days, now):
                expired[key] = meta
            else:
                retained.add(key)

        removed = []
        for (room_id, attachment_id), item in expired.items():
            if (room_id, attachment_id) in retained:
                continue
            try:
                path = self.path(room_id, item)
                with self.usage.lock:
                    if self.can_retire(room_id, attachment_id, protected) and path.is_file():
                        path.unlink()
                        removed.append(path)
            except (OSError, ValueError):
                continue
        return removed

    def _stored_directories(self, state):
        base = self._path()
        if not base.is_dir():
            return
        rooms = {runtime_paths.short_id(r["id"]): r["id"] for r in all_rooms(state)}
        for folder in base.iterdir():
            room_id = rooms.get(folder.name, folder.name)
            if not runtime_paths.is_full_id(room_id):
                continue
            try:
                for directory in self._path(folder).iterdir():
                    if runtime_paths.is_hex_id(directory.name) and len(directory.name) == len(folder.name):
                        yield room_id, directory
            except (OSError, ValueError):
                continue

    def cleanup(self, state, now=None, *, records=None):
        base = self._path()
        if not base.is_dir():
            return
        now = time.time() if now is None else now
        live = {}
        if not state.get("settings", {}).get("deleted_at"):
            for room in all_rooms(state):
                if not room.get("deleted_at"):
                    for folder in runtime_paths.attachment_rooms(base, room["id"]):
                        live[folder.name] = room["id"]
        protected = protected_attachments(state, self.project_dir)
        deleted = set()
        linked = {}
        for message in all_messages(state):
            rid = message.get("room_id")
            if rid not in live:
                continue
            for item in message.get("attachments", []):
                linked.setdefault(rid, set()).add(item["id"])
                if message.get("deleted_at") and not message.get("remote"):
                    deleted.add((rid, item["id"]))
        if deleted:
            self.retire_deleted(state, protected=protected, targets=deleted)
        for folder in base.iterdir():
            if not runtime_paths.is_hex_id(folder.name):
                continue
            try:
                rid = live.get(folder.name)
                if rid is None:
                    self._delete_room_folder(folder)
                    continue
                self._cleanup_pending(self._path(folder), rid, linked.get(rid, set()), protected, now, records)
            except (OSError, ValueError) as exc:
                if records is not None:
                    records.error("attachment_cleanup", f"room={folder.name} {exc}")

    def _cleanup_pending(self, folder, room_id, linked, protected, now, records):
        short = runtime_paths.is_short_id(folder.name)
        prefixes = {runtime_paths.short_id(ident) for ident in linked} if short else linked
        for directory in folder.iterdir():
            if not runtime_paths.is_hex_id(directory.name) or len(directory.name) != len(folder.name):
                continue
            try:
                directory = self._path(directory)
                meta = self._directory_metadata(directory)
                if meta and meta.get("sent_at"):
                    continue
                ident = meta.get("id") if meta else None
                if runtime_paths.is_full_id(ident) and ident.startswith(directory.name):
                    if ident in linked or not self.can_retire(room_id, ident, protected):
                        continue
                elif directory.name in prefixes or directory in protected or any(
                        isinstance(key, tuple) and key[0] == room_id and key[1].startswith(directory.name)
                        for key in protected):
                    continue
                with self.usage.lock:
                    if not self.usage.busy(directory) and now - directory.stat().st_mtime >= PENDING_TTL:
                        self._delete(directory)
            except (OSError, ValueError) as exc:
                if records is not None:
                    records.error("attachment_cleanup", f"room={room_id} attachment={directory.name} {exc}")
