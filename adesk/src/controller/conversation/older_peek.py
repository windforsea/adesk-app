from __future__ import annotations

import asyncio

from ...conversation.basics import all_messages
from ...plan.proposals_state import all_proposals
from ...project.rooms_state import active_room_id as state_active_room_id
from . import screen_messages


class OlderPeekMixin:
    def peek_older_messages(self, scope):
        return self.core.call(self._read_peek_older(scope))

    async def _read_peek_older(self, scope):
        root = self.core.root
        room = state_active_room_id(self.core.state)
        if not self._matches_feed(scope, room):
            return {"ok": False, "room_id": room}
        cursor = screen_messages.archive_cursor(scope)
        after_file = cursor.get("file")
        if not after_file:
            chunk = self._peek_live(root, room, cursor.get("before_id"))
            if chunk is not None:
                return chunk
        if not root:
            return screen_messages.empty_archive_result(room)
        result, _ = await asyncio.to_thread(
            screen_messages.read_archive_chunk, self.core.store.state_path(root).parent, room, after_file)
        return result

    def _peek_live(self, root, room, before_id):
        messages = all_messages(self.core.snapshot() if self.core.pending_results else self.core.state)
        live = [m for m in messages if m.get("room_id") == room and not m.get("deleted_at")]
        if before_id:
            end = next((i for i, m in enumerate(live) if m.get("id") == before_id), 0)
        else:
            anchor = self.core.feed_window
            start_id = anchor[2] if anchor and anchor[:2] == (root, room) else None
            default = max(0, len(live) - screen_messages.FEED_MESSAGE_WINDOW)
            end = next((i for i, m in enumerate(live) if m.get("id") == start_id), default)
        if end <= 0:
            return None
        start = max(0, end - screen_messages.FEED_MESSAGE_WINDOW)
        since, until = live[start].get("created_at"), live[end].get("created_at")
        proposals = [
            p for p in all_proposals(self.core.state)
            if p.get("room_id") == room and not p.get("deleted_at")
            and (start == 0 or str(p.get("created_at")) >= str(since)) and str(p.get("created_at")) < str(until)
        ]
        first_id = live[start].get("id")
        return {
            "ok": True, "room_id": room, "archive_file": f"live:{first_id}",
            "archive_messages": [screen_messages.screen_message(m) for m in live[start:end]],
            "archive_proposals": proposals, "has_more_archive": True,
            "cursor": {"before_id": first_id},
        }
