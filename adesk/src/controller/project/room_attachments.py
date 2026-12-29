# -*- coding: utf-8 -*-
from __future__ import annotations

from ...texts import server_text
import base64

from ...conversation.basics import all_messages
from ...storage.attachments import AttachmentStore, MAX_IMAGE_BYTES, classify, validate_id
from ...storage.store_settings import setting_value


class RoomAttachmentsMixin:
    def attachment_store(self):
        self.core.assert_ready()
        if not self.core.root or setting_value(self.core.state, "deleted_at"):
            raise ValueError(server_text(None, "project_active_required"))
        return self.run_attachments()

    def run_attachments(self):
        return AttachmentStore(self.core.store.state_path(self.core.root).parent, self.core.store.attachment_usage)

    def _attachment_room(self, room_id):
        validate_id(room_id)
        if not any(r["id"] == room_id and not r.get("deleted_at") for r in self.core.state["rooms"]):
            raise ValueError(server_text(None, "attachment_room_unavailable"))

    def add_attachment(self, payload):
        return self.core.call(self._add_attachment(payload))

    async def _add_attachment(self, payload):
        if not isinstance(payload, dict):
            raise ValueError(server_text(None, "attachment_payload_object"))
        storage = self.attachment_store()
        self._attachment_room(payload.get("room_id"))
        item = storage.add(self.core.state, payload["room_id"], payload)
        return {"ok": True, "attachment": item}

    def list_pending_attachments(self, room_id):
        return self.core.call(self._list_pending_attachments(room_id))

    async def _list_pending_attachments(self, room_id):
        storage = self.attachment_store()
        self._attachment_room(room_id)
        return {"ok": True, "attachments": storage.pending(self.core.state, room_id)}

    def read_attachment(self, room_id, attachment_id):
        return self.core.call(self._read_attachment(room_id, attachment_id))

    def attachment_path(self, room_id, attachment_id):
        return self.core.call(self._attachment_path(room_id, attachment_id))

    async def _attachment_path(self, room_id, attachment_id):
        storage, item = self._attachment_item(room_id, attachment_id)
        path = storage.path(room_id, item)
        return {"ok": True, "path": path.relative_to(storage.project_dir.parent.parent).as_posix()}

    def _attachment_item(self, room_id, attachment_id):
        storage = self.attachment_store()
        self._attachment_room(room_id)
        validate_id(attachment_id)
        item = None
        removed = False
        for message in all_messages(self.core.state):
            if message.get("room_id") != room_id:
                continue
            for attachment in message.get("attachments", []):
                if attachment["id"] != attachment_id:
                    continue
                if message.get("deleted_at") or attachment.get("deleted"):
                    removed = True
                else:
                    item = attachment
                    break
            if item is not None:
                break
        if item is None:
            if removed:
                raise ValueError(server_text(None, "attachment_deleted_read"))
            item = storage.metadata(room_id, attachment_id)
            if item is None:
                raise ValueError(server_text(None, "attachment_not_in_room"))
        return storage, item

    async def _read_attachment(self, room_id, attachment_id):
        storage, item = self._attachment_item(room_id, attachment_id)
        if item.get("kind") != "image":
            raise ValueError(server_text(None, "attachment_room_image_only"))
        path = storage.path(room_id, item)
        try:
            with path.open("rb") as source:
                data = source.read(MAX_IMAGE_BYTES + 1)
        except FileNotFoundError:
            return {"ok": True, "expired": True, "data_url": ""}
        if len(data) > MAX_IMAGE_BYTES or len(data) != item["size"]:
            raise ValueError(server_text(None, "attachment_size_or_changed"))
        kind, mime, _ = classify(data)
        if kind != "image" or mime != item["mime"]:
            raise ValueError(server_text(None, "attachment_image_format_changed"))
        return {"ok": True, "expired": False,
                "data_url": f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"}

    def remove_attachment(self, attachment_id):
        return self.core.call(self._remove_attachment(attachment_id))

    async def _remove_attachment(self, attachment_id):
        storage = self.attachment_store()
        validate_id(attachment_id)
        if any(a["id"] == attachment_id for m in all_messages(self.core.state) for a in m.get("attachments", [])):
            raise ValueError(server_text(None, "attachment_linked_delete"))
        for room in self.core.state["rooms"]:
            if room.get("deleted_at") or not storage.received(room["id"], attachment_id):
                continue
            if any(a["id"] == attachment_id for a in storage.pending(self.core.state, room["id"])):
                storage.delete_attachment(room["id"], attachment_id)
                if any(a["id"] == attachment_id for a in storage.pending(self.core.state, room["id"])):
                    raise OSError(server_text(None, "attachment_pending_delete_failed"))
                return {"ok": True}
        raise ValueError(server_text(None, "attachment_pending_missing"))
