from __future__ import annotations

import asyncio

from ...conversation import message_search
from ...conversation.basics import all_messages
from ...project.rooms_state import active_room_id as state_active_room_id
from ...storage import chat_archive
from ...storage.room_state_files import room_dir


def _is_findable(message):
    return message.get("purpose") != "context_clear" and message_search.searchable(message)


def _read_archived_messages(chat_base, room_id):
    if not chat_base or not room_id:
        return [], 0
    folder = room_dir(chat_base, room_id)
    try:
        file_name = chat_archive.read_previous(folder / "chat.md")
    except FileNotFoundError:
        return [], 0
    except (OSError, ValueError):
        return [], 1
    seen = set()
    messages = []
    unreadable = 0
    while file_name and file_name not in seen:
        seen.add(file_name)
        try:
            chunk, _, previous = chat_archive.read_archive(folder, file_name)
        except FileNotFoundError:
            unreadable += 1
            break
        except (OSError, ValueError, KeyError, TypeError):
            unreadable += 1
            try:
                previous = chat_archive.read_previous(folder / file_name)
            except (OSError, ValueError):
                break
        else:
            messages.extend(chunk)
        file_name = previous
    return messages, unreadable


def _find_in_room(room_id, memory_messages, chat_base, terms):
    archived_messages, unreadable = _read_archived_messages(chat_base, room_id)
    by_id = {}
    for message in memory_messages:
        msg_id = message.get("id")
        if msg_id and msg_id not in by_id:
            by_id[msg_id] = message
    for message in archived_messages:
        msg_id = message.get("id")
        if msg_id and msg_id not in by_id:
            by_id[msg_id] = message
    candidates = [message for message in by_id.values() if _is_findable(message)]
    ranked = message_search.search(candidates, terms)
    if ranked["widened"]:
        ids = []
    else:
        hits = [item["message"] for item in ranked["results"]]
        hits.sort(key=message_search.created_time, reverse=True)
        ids = [message["id"] for message in hits]
    return {
        "ok": True,
        "room_id": room_id,
        "ids": ids,
        "terms": terms,
        "unreadable_archives": unreadable,
    }


def _copy_memory_messages(messages, room_id):
    return [
        {
            "id": message.get("id"),
            "text": message.get("text"),
            "created_at": message.get("created_at"),
            "deleted_at": message.get("deleted_at"),
            "progress": message.get("progress"),
            "purpose": message.get("purpose"),
        }
        for message in messages
        if message.get("room_id") == room_id and message.get("id")
    ]


class FindMessagesMixin:

    def find_messages(self, scope, query=""):
        return self.core.call(self._find_messages(scope, query))

    async def _find_messages(self, scope, query):
        root = self.core.root
        room = state_active_room_id(self.core.state)
        if not self._matches_feed(scope, room):
            return {"ok": False, "room_id": room}
        terms = message_search.query_terms(query if isinstance(query, str) else "")
        if not terms:
            return {"ok": True, "room_id": room, "ids": [], "terms": [], "unreadable_archives": 0}
        source_state = self.core.snapshot() if self.core.pending_results else self.core.state
        memory_messages = _copy_memory_messages(all_messages(source_state), room)
        chat_base = self.core.store.state_path(root).parent if root else None
        return await asyncio.to_thread(_find_in_room, room, memory_messages, chat_base, terms)
