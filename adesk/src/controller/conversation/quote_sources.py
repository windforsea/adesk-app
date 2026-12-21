# -*- coding: utf-8 -*-
from __future__ import annotations

import asyncio
from copy import deepcopy
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from ...conversation.basics import all_messages
from ...conversation.prompting import history_line
from ...project.computer_project import is_computer_project
from ...project.rooms_state import find_room
from ...storage import chat_archive, chat_storage, room_state_files
from ...storage.store_settings import get_settings, normalize_project_root
from ...texts import server_text


def _project_name(data_dir, norm_root: str) -> str:
    if is_computer_project(norm_root, data_dir):
        return server_text(None, "project_this_computer")
    return Path(norm_root).name or norm_root


def _is_registered_project(core, target_root: str) -> bool:
    if core.root and normalize_project_root(core.root) == target_root:
        return True
    if is_computer_project(target_root, core.store.data_dir):
        return True
    recent = core.store.records.pc().get("recent_projects", [])
    return any(isinstance(r, str) and r.strip() and normalize_project_root(r) == target_root for r in recent)


def _find_live_message(state: Dict[str, Any], message_id: str, room_id: Optional[str]) -> Optional[Dict[str, Any]]:
    for message in all_messages(state):
        if message.get("id") != message_id or message.get("deleted_at"):
            continue
        if room_id is not None and message.get("room_id") != room_id:
            continue
        return message
    return None


def _make_copy(message: Dict[str, Any], *, project_root: str, project_name: str,
               room_title: str, state: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": message["id"],
        "project_root": project_root,
        "project_name": project_name,
        "room_id": message.get("room_id") or "",
        "room_title": room_title,
        "line": history_line(message, state),
        "attachments": deepcopy(message.get("attachments", [])),
    }


def _read_room_title(folder: Path, known_title: Optional[str]) -> str:
    if known_title is not None:
        return known_title
    try:
        setting = room_state_files.json_object(folder / "setting.json",
                                               server_text(None, "storage_room_setting_label"))
    except (OSError, ValueError):
        return ""
    if isinstance(setting, dict) and isinstance(setting.get("title"), str):
        return setting["title"]
    return ""


def _read_disk_quotes(store, requests: List[Dict[str, Any]], known_room_titles: Dict[tuple, str],
                      settings: Dict[str, Any], hub_states: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    grouped: Dict[tuple, List[str]] = {}
    for req in requests:
        key = (req["project_root"], req["room_id"], req["archive_file"])
        grouped.setdefault(key, []).append(req["id"])

    resolved: Dict[str, Dict[str, Any]] = {}
    for (target_root, room_id, archive_file), mids in grouped.items():
        chat_base = store.state_path(target_root).parent
        try:
            folder = room_state_files.room_dir(chat_base, room_id)
        except ValueError:
            raise ValueError(server_text(None, "chat_quote_sources_invalid")) from None
        if archive_file:
            try:
                messages, _, _ = chat_archive.read_archive(folder, archive_file)
            except FileNotFoundError:
                raise ValueError(server_text(None, "chat_quote_not_found")) from None
            except ValueError:
                raise ValueError(server_text(None, "chat_quote_sources_invalid")) from None
            except OSError:
                raise ValueError(server_text(None, "chat_quote_not_found")) from None
        else:
            log_path = folder / "chat.md"
            if not log_path.is_file():
                raise ValueError(server_text(None, "chat_quote_not_found"))
            try:
                messages, _ = chat_storage.read_chat(log_path)
                room_state = room_state_files.json_object(
                    folder / "state.json", server_text(None, "storage_room_state_label"),
                )
                if room_state:
                    chat_storage.apply_states(messages, room_state.get(room_state_files.MESSAGE_STATES))
            except (OSError, ValueError):
                raise ValueError(server_text(None, "chat_quote_not_found")) from None

        live = {m["id"]: m for m in messages if m.get("room_id") == room_id and not m.get("deleted_at")}
        title = _read_room_title(folder, known_room_titles.get((target_root, room_id)))
        proj_name = _project_name(store.data_dir, target_root)
        for mid in mids:
            message = live.get(mid)
            if message is None:
                raise ValueError(server_text(None, "chat_quote_not_found"))
            resolved[mid] = _make_copy(
                message,
                project_root=target_root,
                project_name=proj_name,
                room_title=title,
                state=dict(hub_states.get(message.get("room_id"), {}), settings=settings, messages=messages),
            )
    return resolved


async def resolve_quote_sources(core, payload: Dict[str, Any], prompt_state: Callable) -> List[Dict[str, Any]]:
    quoted_ids = payload.get("quoted_message_ids")
    if (not isinstance(quoted_ids, list)
            or any(not isinstance(mid, str) or not mid for mid in quoted_ids)
            or len(set(quoted_ids)) != len(quoted_ids)):
        raise ValueError(server_text(None, "chat_quote_ids_invalid"))
    if not quoted_ids:
        return []

    raw_sources = payload.get("quoted_sources")
    if raw_sources is not None and not isinstance(raw_sources, dict):
        raise ValueError(server_text(None, "chat_quote_sources_invalid"))
    sources = raw_sources or {}

    current_root = normalize_project_root(core.root) if core.root else ""
    data_dir = core.store.data_dir

    open_slot_map = {}
    known_room_titles: Dict[tuple, str] = {}
    if core.root and isinstance(core.state, dict):
        open_slot_map[current_root] = core.state
    for slot in core.open_slots():
        if not slot.root or not isinstance(slot.state, dict):
            continue
        slot_root = normalize_project_root(slot.root)
        open_slot_map.setdefault(slot_root, slot.state)

    found: Dict[str, Dict[str, Any]] = {}
    disk_requests: List[Dict[str, Any]] = []

    for mid in quoted_ids:
        has_hint = mid in sources
        hint = sources.get(mid) if has_hint else None
        if has_hint and not isinstance(hint, dict):
            raise ValueError(server_text(None, "chat_quote_sources_invalid"))
        hint = hint or {}

        raw_root = hint.get("project_root")
        if raw_root is not None:
            if not isinstance(raw_root, str) or not raw_root.strip():
                raise ValueError(server_text(None, "chat_quote_sources_invalid"))
            target_root = normalize_project_root(raw_root)
            if not _is_registered_project(core, target_root):
                raise ValueError(server_text(None, "chat_quote_project_unregistered"))
        else:
            target_root = current_root

        room_id = hint.get("room_id")
        if room_id is not None and (not isinstance(room_id, str) or not room_id.strip()):
            raise ValueError(server_text(None, "chat_quote_sources_invalid"))

        archive_file = hint.get("archive_file")
        if archive_file is not None and (not isinstance(archive_file, str) or not archive_file.strip()):
            raise ValueError(server_text(None, "chat_quote_sources_invalid"))

        message = None
        source_state = None
        if not archive_file and target_root == current_root:
            message = _find_live_message(core.state, mid, room_id)
            if message is not None:
                source_state = core.state

        if message is None and not archive_file and has_hint and target_root in open_slot_map:
            slot_state = open_slot_map[target_root]
            message = _find_live_message(slot_state, mid, room_id)
            if message is not None:
                source_state = slot_state

        if message is not None and source_state is not None:
            msg_room_id = message.get("room_id") or room_id or ""
            room = find_room(source_state, msg_room_id) if msg_room_id else None
            room_title = (room.get("title") or "") if isinstance(room, dict) else ""
            found[mid] = _make_copy(
                message,
                project_root=target_root,
                project_name=_project_name(data_dir, target_root),
                room_title=room_title,
                state=prompt_state(source_state, msg_room_id),
            )
            continue

        if not has_hint or not room_id or not target_root:
            raise ValueError(server_text(None, "chat_quote_not_found"))

        if target_root in open_slot_map:
            slot_state = open_slot_map[target_root]
            room = find_room(slot_state, room_id)
            if isinstance(room, dict) and isinstance(room.get("title"), str):
                known_room_titles[(target_root, room_id)] = room["title"]

        disk_requests.append({
            "id": mid,
            "project_root": target_root,
            "room_id": room_id,
            "archive_file": archive_file,
        })

    if disk_requests:
        hub_states = {req["room_id"]: prompt_state({}, req["room_id"]) for req in disk_requests}
        disk_found = await asyncio.to_thread(_read_disk_quotes, core.store, disk_requests, known_room_titles,
                                             dict(get_settings(core.state)), hub_states)
        found.update(disk_found)

    return [found[mid] for mid in quoted_ids]


async def reuse_or_resolve_quotes(core, payload: Dict[str, Any], existing: Optional[Dict[str, Any]],
                                  prompt_state: Callable) -> List[Dict[str, Any]]:
    if existing is not None:
        saved = existing.get("input_payload", {})
        if payload.get("quoted_message_ids") == saved.get("quoted_message_ids") and "quoted_messages" in saved:
            return deepcopy(saved["quoted_messages"])
    return await resolve_quote_sources(core, payload, prompt_state)
