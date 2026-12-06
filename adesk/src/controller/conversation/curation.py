from copy import deepcopy

from ...texts import server_text

from ...conversation import session_resume
from ...conversation.basics import find_message, require_message
from ...project.rooms_state import require_room
from ...storage.chat_record import deliveries
from ...storage.store import StoreError
from ...storage.store_settings import state_settings
from .. import state_edit
from ..core import now_iso
from .screen_messages import ScreenMessagesMixin


def _unseen_by_sessions(state, message):
    items = deliveries(message)
    runs = {item.get("run_id", message.get("run_id")) for item in items}
    return bool(items) and all(item.get("status") == "queued" for item in items) and not any(
        request.get("run_id") in runs and request["created_at"] > message["created_at"]
        for request in state["requests"])


class ChatHistoryPart(ScreenMessagesMixin):
    PART_DEPENDENCIES = ("rooms",)

    def __init__(self, core, parts):
        self.core = core
        self.parts = parts

    def delete_message(self, message_id):
        return self.core.call(self._delete_message(message_id))

    async def _delete_message(self, message_id):
        if not isinstance(message_id, str) or not message_id.strip():
            raise ValueError(server_text(None, "chat_message_id_invalid"))
        self.core.flush_owners()
        if self.core.storage_error:
            raise StoreError(server_text(None, "chat_delete_save_failed"))
        message = find_message(self.core.state, message_id)
        if message is None:
            raise ValueError(server_text(None, "chat_message_missing", message_id=message_id))
        if message.get("remote"):
            raise ValueError(server_text(state_settings(self.core.state), "hub_delete_forbidden"))
        if message.get("deleted_at") is not None:
            return {"ok": True, "message_id": message_id}

        room_id = message["room_id"]
        self.parts.rooms.assert_deletion_allowed(room_id, server_text(None, "chat_message_reference", message_id=message_id))
        candidate = deepcopy(self.core.state)
        target = require_message(candidate, message_id)
        target["deleted_at"] = now_iso()
        if not _unseen_by_sessions(candidate, target):
            session_resume.reset_room(require_room(candidate, room_id))
        for attachment in target.get("attachments", []):
            attachment["thumb"] = ""

        state_edit.put(self.core, candidate, rooms=[room_id])
        if message.get("attachments"):
            storage = self.parts.rooms.attachment_store()
            for attachment in message["attachments"]:
                storage.delete_attachment(room_id, attachment["id"])
        return {"ok": True, "message_id": message_id}
