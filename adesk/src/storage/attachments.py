from __future__ import annotations

from .attachment_usage import AttachmentUsage
from .attachment_cleanup import AttachmentCleanup, PENDING_TTL
from . import runtime_paths
from ..texts import server_text
import base64
import binascii
import os
from mimetypes import MimeTypes
from pathlib import Path
import re
import shutil
import stat
import struct
import uuid

from .. import fileio
from ..conversation.basics import all_messages
from ..identity import validate_uuid_hex
from .runtime_retention import backup_dir, backup_stamp, contains_link, ensure_backup_dir


MAX_ATTACHMENTS = 10
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_TEXT_BYTES = 1024 * 1024
MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_PENDING_BYTES = 50 * 1024 * 1024
MAX_THUMB_BYTES = 24 * 1024
MAX_IMAGE_SIDE = 8000
IMAGE_MIMES = {"image/png", "image/jpeg", "image/gif", "image/webp"}
FILE_MIME_PATTERN = r"[a-zA-Z0-9!#$%&'*+.^_`|~-]+/[a-zA-Z0-9!#$%&'*+.^_`|~-]+"
FILE_MIME_TYPES = MimeTypes()
INCOMING_NAME = ".incoming"


def validate_id(value):
    return validate_uuid_hex(value, "첨부·방 ID")


def safe_name(name):
    if not isinstance(name, str) or not name:
        raise ValueError(server_text(None, "attachment_name_required"))
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f-\x9f]', "", name).strip().strip(".").rstrip()
    if not name:
        name = "attachment.txt"
    suffix = Path(name).suffix[:20]
    stem = name[:-len(suffix)] if suffix else name
    if re.fullmatch(r"CON|CONIN\$|CONOUT\$|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]", stem.split(".")[0].rstrip(" ."), re.I):
        stem = "_" + stem
    return stem[:100 - len(suffix)] + suffix


def _decode(value, limit, size_key="attachment_size_limit"):
    if not isinstance(value, str) or len(value) > ((limit + 2) // 3) * 4:
        raise ValueError(server_text(None, size_key))
    try:
        data = base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError(server_text(None, "attachment_base64_invalid")) from exc
    if len(data) > limit:
        raise ValueError(server_text(None, size_key))
    return data


def validate_metadata(item):
    if not isinstance(item, dict):
        raise ValueError(server_text(None, "attachment_object"))
    validate_id(item.get("id"))
    name = item.get("name")
    if not isinstance(name, str) or name != safe_name(name):
        raise ValueError(server_text(None, "attachment_name_unsafe"))
    kind, mime = item.get("kind"), item.get("mime")
    if not isinstance(mime, str):
        raise ValueError(server_text(None, "attachment_kind_invalid"))
    if kind == "image" and mime in IMAGE_MIMES:
        limit = MAX_IMAGE_BYTES
    elif kind == "text" and mime == "text/plain":
        limit = MAX_TEXT_BYTES
    elif kind == "file" and re.fullmatch(FILE_MIME_PATTERN, mime):
        limit = MAX_FILE_BYTES
    else:
        raise ValueError(server_text(None, "attachment_kind_invalid"))
    if type(item.get("size")) is not int or not 0 <= item["size"] <= limit:
        raise ValueError(server_text(None, "attachment_size_invalid"))
    thumb = item.get("thumb", "")
    if not isinstance(thumb, str) or len(thumb.encode("utf-8")) > MAX_THUMB_BYTES:
        raise ValueError(server_text(None, "attachment_thumbnail_size"))
    if kind == "file" and "thumb" in item:
        raise ValueError(server_text(None, "attachment_thumbnail_jpeg_url"))
    if thumb:
        if kind != "image" or not thumb.startswith("data:image/jpeg;base64,"):
            raise ValueError(server_text(None, "attachment_thumbnail_jpeg_url"))
        if not _decode(thumb.split(",", 1)[1], MAX_THUMB_BYTES).startswith(b"\xff\xd8\xff"):
            raise ValueError(server_text(None, "attachment_thumbnail_jpeg_invalid"))
    if "text_chars" in item and (kind != "text" or type(item["text_chars"]) is not int
                                  or not 0 <= item["text_chars"] <= MAX_TEXT_BYTES):
        raise ValueError(server_text(None, "attachment_text_length_invalid"))
    if "resized" in item and type(item["resized"]) is not bool:
        raise ValueError(server_text(None, "attachment_collapsed_bool"))


def classify(data, name=""):
    mime = None
    width = height = 0
    try:
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            mime = "image/png"
            if data[12:16] != b"IHDR":
                raise ValueError(server_text(None, "attachment_png_header"))
            width, height = struct.unpack(">II", data[16:24])
        elif data.startswith((b"GIF87a", b"GIF89a")):
            mime = "image/gif"
            width, height = struct.unpack("<HH", data[6:10])
        elif data.startswith(b"\xff\xd8\xff"):
            mime = "image/jpeg"
            offset = 2
            while offset < len(data):
                if data[offset] != 255:
                    raise ValueError(server_text(None, "attachment_jpeg_header"))
                while offset < len(data) and data[offset] == 255:
                    offset += 1
                marker = data[offset]
                offset += 1
                if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                    continue
                length = int.from_bytes(data[offset:offset + 2], "big")
                if length < 2 or offset + length > len(data):
                    raise ValueError(server_text(None, "attachment_jpeg_header"))
                if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    height, width = struct.unpack(">HH", data[offset + 3:offset + 7])
                    break
                offset += length
        elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            mime = "image/webp"
            chunk = data[12:16]
            if chunk == b"VP8X":
                if len(data) < 30:
                    raise ValueError(server_text(None, "attachment_webp_header"))
                width = int.from_bytes(data[24:27], "little") + 1
                height = int.from_bytes(data[27:30], "little") + 1
            elif chunk == b"VP8L" and data[20:21] == b"\x2f":
                if len(data) < 25:
                    raise ValueError(server_text(None, "attachment_webp_header"))
                bits = int.from_bytes(data[21:25], "little")
                width, height = (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
            elif chunk == b"VP8 " and data[23:26] == b"\x9d\x01\x2a":
                width, height = struct.unpack("<HH", data[26:30])
                width, height = width & 0x3FFF, height & 0x3FFF
    except (IndexError, struct.error) as exc:
        raise ValueError(server_text(None, "attachment_image_header")) from exc
    if mime:
        if not 0 < width <= MAX_IMAGE_SIDE or not 0 < height <= MAX_IMAGE_SIDE:
            raise ValueError(server_text(None, "attachment_image_side"))
        if len(data) > MAX_IMAGE_BYTES:
            raise ValueError(server_text(None, "attachment_image_size"))
        return "image", mime, None
    if data.startswith((b"BM", b"II\x2a\x00", b"MM\x00\x2a", b"%PDF", b"PK\x03\x04")):
        return _classify_file(data, name)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return _classify_file(data, name)
    svg = re.match(r"\s*(?:<\?xml[\s\S]*?\?>\s*)?(?:<!--[\s\S]*?-->\s*)*<svg(?:\s|/?>)",
                   text.lstrip("\ufeff"), re.I)
    if "\x00" in text or svg or len(data) > MAX_TEXT_BYTES:
        return _classify_file(data, name)
    return "text", "text/plain", len(text)


def _classify_file(data, name):
    if len(data) > MAX_FILE_BYTES:
        raise ValueError(server_text(None, "attachment_file_size"))
    mime, _ = FILE_MIME_TYPES.guess_type("attachment" + Path(name).suffix)
    return "file", mime or "application/octet-stream", None


class AttachmentStore(AttachmentCleanup):
    def __init__(self, project_dir, usage=None):
        self.usage = usage or AttachmentUsage()
        self.project_dir = Path(project_dir).resolve()
        self.base = self.project_dir / "attachments"

    def _path(self, *parts):
        raw = self.base.joinpath(*parts)
        path = raw.resolve()
        if path != raw or not path.is_relative_to(self.base):
            raise ValueError(server_text(None, "attachment_path_escape"))
        return path

    def room_dir(self, room_id):
        return self._path(runtime_paths.short_id(validate_id(room_id)))

    def attachment_dir(self, room_id, attachment_id):
        directory = runtime_paths.attachment_dir(self.base, validate_id(room_id), validate_id(attachment_id))
        directory = self._path(directory)
        if runtime_paths.is_short_id(directory.name):
            meta = self._path(directory, ".metadata.json")
            if os.path.lexists(meta):
                item = fileio.load_json(meta)
                if not isinstance(item, dict) or item.get("id") != attachment_id:
                    raise ValueError(server_text(None, "attachment_id_mismatch"))
        return directory

    def path(self, room_id, item):
        validate_metadata(item)
        return self._path(self.attachment_dir(room_id, item["id"]), item["name"])

    @staticmethod
    def _references(state, room_id, *, live_only=False):
        return {a["id"] for m in all_messages(state) if m.get("room_id") == room_id
                and (not live_only or not m.get("deleted_at")) for a in m.get("attachments", [])}

    def metadata(self, room_id, attachment_id, cache=None):
        try:
            directory = runtime_paths.attachment_dir(self.base, validate_id(room_id), validate_id(attachment_id))
            item = self._directory_metadata(directory, cache)
        except (OSError, ValueError):
            return None
        return item if item and item.get("id") == attachment_id else None

    def _directory_metadata(self, directory, cache=None):
        try:
            meta = self._path(directory, ".metadata.json")
            current = meta.stat()
            if not stat.S_ISREG(current.st_mode):
                return None
            if cache is not None and meta in cache:
                previous, item = cache[meta]
                if (os.path.samestat(previous, current) and current.st_ino
                        and previous.st_size == current.st_size
                        and previous.st_mtime_ns == current.st_mtime_ns
                        and previous.st_ctime_ns == current.st_ctime_ns):
                    return item
            item = fileio.load_json(meta)
        except (OSError, ValueError):
            return None
        if not isinstance(item, dict):
            return None
        if cache is not None:
            cache[meta] = current, item
        return item

    def _write_metadata(self, room_id, attachment_id, item):
        fileio.atomic_json(self._path(self.attachment_dir(room_id, attachment_id), ".metadata.json"), item)

    def received(self, room_id, attachment_id):
        return self.metadata(room_id, attachment_id) is not None

    def _incoming(self, room_id, attachment_id):
        return self._path(self.attachment_dir(room_id, attachment_id), INCOMING_NAME)

    def write_incoming(self, room_id, item, index, data):
        validate_metadata(item)
        path = self._incoming(room_id, item["id"])
        try:
            if index == 0:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.unlink(missing_ok=True)
            elif not path.is_file():
                raise ValueError(server_text(None, "attachment_size_invalid"))
            if (path.stat().st_size if index else 0) + len(data) > item["size"]:
                raise ValueError(server_text(None, "attachment_size_invalid"))
            with path.open("ab") as target:
                target.write(data)
        except (OSError, ValueError):
            self.discard_incoming(room_id, item["id"])
            raise

    def finish_incoming(self, room_id, item, sent_at):
        path = self._incoming(room_id, item["id"])
        try:
            target = self.path(room_id, item)
            data = path.read_bytes()
            if len(data) != item["size"]:
                raise ValueError(server_text(None, "attachment_size_invalid"))
            kind, mime, text_chars = classify(data, item["name"])
            if kind != item["kind"] or mime != item["mime"] or item.get("text_chars", text_chars) != text_chars:
                raise ValueError(server_text(None, "attachment_kind_invalid"))
            path.replace(target)
            self._write_metadata(room_id, item["id"], dict(item, sent_at=sent_at))
        except (OSError, ValueError):
            self.discard_incoming(room_id, item["id"])
            raise

    def discard_incoming(self, room_id, attachment_id):
        try:
            self._incoming(room_id, attachment_id).unlink(missing_ok=True)
            if not self.received(room_id, attachment_id):
                self.delete_attachment(room_id, attachment_id)
        except (OSError, ValueError):
            pass

    def _record_first_sent(self, room_id, attachment_id, sent_at):
        item = self.metadata(room_id, attachment_id)
        if item is None or item.get("sent_at"):
            return False
        item["sent_at"] = sent_at
        try:
            self._write_metadata(room_id, attachment_id, item)
        except (OSError, ValueError):
            return False
        return True

    def mark_sent(self, room_id, attachment_ids, sent_at):
        if not attachment_ids or not isinstance(sent_at, str) or not sent_at:
            return
        for attachment_id in attachment_ids:
            self._record_first_sent(room_id, attachment_id, sent_at)

    def backfill_sent_at(self, state):
        base = self._path()
        if not base.is_dir():
            return 0
        updated = 0
        for message in all_messages(state):
            if message.get("deleted_at"):
                continue
            sent_at = message.get("created_at")
            room_id = message.get("room_id")
            if not isinstance(sent_at, str) or not sent_at or not isinstance(room_id, str):
                continue
            for attachment in message.get("attachments", []):
                attachment_id = attachment.get("id") if isinstance(attachment, dict) else None
                if not isinstance(attachment_id, str):
                    continue
                if self._record_first_sent(room_id, attachment_id, sent_at):
                    updated += 1
        return updated

    def pending(self, state, room_id):
        linked = self._references(state, room_id)
        items = []
        for folder in runtime_paths.attachment_rooms(self.base, validate_id(room_id)):
            if not self._path(folder).is_dir():
                continue
            for directory in folder.iterdir():
                if not runtime_paths.is_hex_id(directory.name) or len(directory.name) != len(folder.name):
                    continue
                item = self._directory_metadata(directory)
                if item is None:
                    continue
                ident = item.get("id")
                if not runtime_paths.is_full_id(ident) or not ident.startswith(directory.name):
                    raise ValueError(server_text(None, "attachment_id_mismatch"))
                if ident in linked or item.get("sent_at"):
                    continue
                try:
                    path = self.path(room_id, item)
                    if path.parent == directory and path.is_file() and path.stat().st_size == item["size"]:
                        items.append(item)
                except (OSError, ValueError):
                    continue
        return sorted(items, key=lambda item: item["id"])

    def add(self, state, room_id, payload):
        pending = self.pending(state, room_id)
        if len(pending) >= MAX_ATTACHMENTS:
            raise ValueError(server_text(None, "attachment_message_limit"))
        data = _decode(payload.get("data_base64"), MAX_FILE_BYTES, "attachment_file_size")
        name = safe_name(payload.get("name"))
        if len(name) > 60:
            suffix = Path(name).suffix
            if len(suffix) >= 60:
                suffix = ""
            name = safe_name(name[:60 - len(suffix)] + suffix)
        kind, mime, text_chars = classify(data, name)
        if sum(a["size"] for a in pending) + len(data) > MAX_PENDING_BYTES:
            raise ValueError(server_text(None, "attachment_room_total"))
        item = dict(id=uuid.uuid4().hex, name=name, kind=kind, mime=mime, size=len(data))
        if kind != "file" or payload.get("thumb"):
            item["thumb"] = payload.get("thumb") or ""
        if text_chars is not None:
            item["text_chars"] = text_chars
        if "resized" in payload:
            item["resized"] = payload["resized"]
        validate_metadata(item)
        path = self.path(room_id, item)
        path.parent.mkdir(parents=True)
        try:
            path.write_bytes(data)
            self._write_metadata(room_id, item["id"], item)
        except OSError:
            self.delete_attachment(room_id, item["id"])
            raise
        return item

    def resolve_pending(self, state, room_id, ids):
        if not isinstance(ids, list) or len(ids) > MAX_ATTACHMENTS:
            raise ValueError(server_text(None, "attachment_ids_array"))
        for ident in ids:
            validate_id(ident)
        if len(set(ids)) != len(ids):
            raise ValueError(server_text(None, "attachment_ids_duplicate"))
        pending = {a["id"]: a for a in self.pending(state, room_id)}
        if any(ident not in pending for ident in ids):
            raise ValueError(server_text(None, "attachment_send_pending_only"))
        return [pending[ident] for ident in ids]

    def delete_attachment(self, room_id, attachment_id):
        self._delete(self.attachment_dir(room_id, attachment_id))

    def retire_attachment(self, room_id, attachment_id):
        try:
            source = self.attachment_dir(room_id, attachment_id)
            if not source.exists():
                return None
            target = ensure_backup_dir(self.project_dir) / runtime_paths.deleted_backup_name(backup_stamp(), room_id, attachment_id)
            shutil.move(source, target)
            return target
        except (OSError, ValueError):
            return None

    def delete_room(self, room_id):
        for folder in runtime_paths.attachment_rooms(self.base, validate_id(room_id)):
            self._delete_room_folder(folder)

    def _delete_room_folder(self, folder):
        self._delete(self._path(folder))
        backups = backup_dir(self.project_dir)
        if fileio.is_link(backups.parent) or fileio.is_link(backups):
            return
        for backup in runtime_paths.deleted_backups(backups, folder.name):
            if not contains_link(backup):
                self._delete(backup)

    def delete_project(self):
        self._delete(self._path())

    @staticmethod
    def _delete(path):
        try:
            if path.exists():
                shutil.rmtree(path)
        except OSError:
            pass
