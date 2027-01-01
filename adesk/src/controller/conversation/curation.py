from ...texts import server_text

from ...conversation.basics import find_message, require_message
from ...storage.store import StoreError
from ...storage.store_settings import state_settings
from .. import state_edit
from ..core import now_iso
from .find_messages import FindMessagesMixin
from .older_peek import OlderPeekMixin
from .screen_messages import ScreenMessagesMixin


class ChatHistoryPart(ScreenMessagesMixin, OlderPeekMixin, FindMessagesMixin):
    PART_DEPENDENCIES = ("rooms",)

    def __init__(self, core, parts):
        self.core = core
        self.parts = parts

    def delete_message(self, message_id):
        return self.core.call(self._delete_message(message_id))

    async def _delete_message(self, message_id):
        if not isinstance(message_id, str) or not message_id.strip():
            raise ValueError(server_text(None, "chat_message_id_invalid"))
        await self.core.flush_owners_async()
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

        def delete(candidate):
            target = require_message(candidate, message_id)
            if target.get("deleted_at") is not None:
                return state_edit.SKIP
            target["deleted_at"] = now_iso()
            for attachment in target.get("attachments", []):
                attachment["thumb"] = ""

        saved = await state_edit.edit_async(self.core, delete, rooms=[room_id])
        if saved is not None and message.get("attachments"):
            storage = self.parts.rooms.attachment_store()
            targets = {(room_id, item["id"]) for item in message["attachments"]}
            storage.retire_deleted(self.core.state, targets=targets)
        return {"ok": True, "message_id": message_id}
