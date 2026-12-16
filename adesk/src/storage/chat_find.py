from __future__ import annotations

from pathlib import Path

from ..conversation import message_search
from . import chat_archive, chat_meta, chat_storage, room_state_files
from .room_state_files import MESSAGE_STATES
from .store_validation import LEGACY_SCHEMA_VERSION

CURRENT = "chat.md"
DEFAULT_LIMIT = 8
MAX_LIMIT = 30


def _project(base):
    try:
        value = room_state_files.json_object(Path(base) / "state.json", "state.json")
    except (OSError, ValueError):
        return None
    return value


def _setting(folder):
    try:
        value = room_state_files.json_object(folder / "setting.json", "setting.json") or {}
    except (OSError, ValueError):
        return {}
    return value


def _read(path, scan, *, transaction=None, meta_path=None):
    try:
        messages, info = chat_storage.read_chat(path, transaction, meta_path=meta_path, lines=True)
        exists = path.is_file()
    except (OSError, ValueError, KeyError, TypeError):
        scan["files_skipped"] += 1
        return None
    if not exists:
        scan["files_skipped"] += 1
        return None
    scan["files_read"] += 1
    commits, incomplete = info if info else (set(), None)
    kept = []
    for message in messages:
        if message.get("storage_incomplete") or "_lines" not in message:
            scan["uncertain"] += 1
            continue
        message["_file"] = path.name
        kept.append(message)
    return kept, commits


def _deleted_ids(states):
    if not isinstance(states, dict):
        return set()
    return {key for key, patch in states.items() if isinstance(patch, dict) and patch.get("deleted_at")}


def _current(folder, project, scan):
    legacy = project is not None and project.get("schema_version") == LEGACY_SCHEMA_VERSION
    project_tx = project.get("storage_commit") if project is not None else None
    try:
        record, room_tx, pending = room_state_files.room_record(folder, project_tx, legacy)
    except (OSError, ValueError):
        scan["files_skipped"] += 1
        return [], {}, set()
    found = _read(folder / CURRENT, scan, transaction=None if pending else room_tx)
    if found is None:
        return [], {}, set()
    messages, commits = found
    committed = not pending or room_tx in commits
    effective = record if committed else record.get("previous") or {}
    other = record.get("previous") or {} if committed else record
    states = effective.get(MESSAGE_STATES) if isinstance(effective, dict) else None
    extra = _deleted_ids(other.get(MESSAGE_STATES)) if pending and isinstance(other, dict) else set()
    return messages, states if isinstance(states, dict) else {}, extra


def room_messages(folder, project, scan):
    folder = Path(folder)
    latest = {}
    for name in chat_archive.archive_names(folder):
        found = _read(folder / name, scan, meta_path=chat_meta.meta_path(folder, name))
        if found is not None:
            latest.update((message["id"], message) for message in found[0])
    current, states, extra = _current(folder, project, scan)
    latest.update((message["id"], message) for message in current)
    messages = list(latest.values())
    try:
        chat_storage.apply_states(messages, states)
    except (ValueError, TypeError):
        scan["uncertain"] += len(messages)
        return []
    return [message for message in messages if message["id"] not in extra]


def _rooms(folder, scope, scan):
    folder = Path(folder).absolute()
    project = _project(folder.parent)

    def current():
        return folder, [dict(folder=folder, title=_setting(folder).get("title") or "")], project

    if scope != "all":
        return current()
    if project is None:
        scan["note"] = "프로젝트 방 목록(state.json)을 읽을 수 없어 이 방만 찾았습니다."
        return current()
    try:
        ids = room_state_files.room_ids(project, folder.parent)
    except (OSError, ValueError):
        scan["note"] = "프로젝트 방 목록을 확인할 수 없어 이 방만 찾았습니다."
        return current()
    if folder.name not in ids:
        scan["note"] = "이 방이 프로젝트 방 목록에 없어 이 방만 찾았습니다."
        return current()
    folders = []
    for room_id in ids:
        try:
            path = room_state_files.room_dir(folder.parent, room_id)
        except ValueError:
            scan["rooms_skipped"] += 1
            continue
        setting = _setting(path)
        if setting.get("_removed") or setting.get("deleted_at") is not None:
            continue
        folders.append(dict(folder=path, title=setting.get("title") or ""))
    return folder.parent, folders, project


def _matches_filters(message, after, before, sender):
    if after is not None or before is not None:
        created = message_search.created_time(message)
        if created == message_search.created_time({}):
            return False
        day = created.astimezone().date()
        if after is not None and day < after or before is not None and day > before:
            return False
    if sender:
        return sender.casefold() in str(message.get("sender") or "").casefold()
    return True


def _entry(message, room, base, score=None, excerpt=""):
    folder = room["folder"]
    file = (folder / message["_file"]).relative_to(base).as_posix()
    start, end = message["_lines"]
    return dict(room_id=folder.name, title=room["title"], file=file, start=start, end=end,
                id=message["id"], created_at=message.get("created_at"), sender=message.get("sender"),
                score=score, excerpt=excerpt)


def find(folder, query="", *, ids=(), rooms="current", after=None, before=None, sender=None,
         limit=DEFAULT_LIMIT):
    limit = max(1, min(int(limit), MAX_LIMIT))
    scan = dict(files_read=0, files_skipped=0, uncertain=0, rooms_skipped=0, messages=0, note=None)
    base, room_list, project = _rooms(folder, rooms, scan)
    candidates = []
    for room in room_list:
        for message in room_messages(room["folder"], project, scan):
            if not message_search.searchable(message):
                continue
            if not _matches_filters(message, after, before, sender):
                continue
            candidates.append((room, message))
    scan["messages"] = len(candidates)
    scope = "all" if rooms == "all" and not scan["note"] else "current"
    result = dict(base=base, scope=scope, rooms=len(room_list), widened=False, **scan)
    if ids:
        order = {mid: index for index, mid in enumerate(dict.fromkeys(ids))}
        found = [_entry(message, room, base) for room, message in candidates if message["id"] in order]
        found.sort(key=lambda entry: (order[entry["id"]], entry["room_id"]))
        found_ids = {entry["id"] for entry in found}
        result.update(total=len(found), results=found[:limit], missing=[mid for mid in order if mid not in found_ids])
        return result
    terms = message_search.query_terms(query)
    ranked = message_search.search([message for _, message in candidates], terms)
    rooms_by_message = {id(message): room for room, message in candidates}
    entries = [_entry(item["message"], rooms_by_message[id(item["message"])], base, item["score"], item["excerpt"])
               for item in ranked["results"][:limit]]
    result.update(total=len(ranked["results"]), results=entries, widened=ranked["widened"], terms=terms, missing=[])
    return result
