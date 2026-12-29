from ..texts import server_text
from copy import deepcopy
import shutil
import uuid

from . import chat_record, chat_storage, runtime_retention
from .chat_record import deliveries
from .room_state_files import (
    MESSAGE_STATES, RECORD_KEYS, RECORD_NAMES, clear_revision_marker, disk_revision, json_object, plan_summaries,
    record_revision, room_dir, room_ids, room_record, room_records, write_revision_marker,
)
from .store_settings import PROJECT_SETTING_KEYS, PROJECT_STATE_KEYS
from .store_validation import ROOM_FILE_VERSIONS, SCHEMA_VERSION
from ..conversation.basics import all_messages, set_messages
from .. import fileio
from ..fileio import atomic_json
from ..project.rooms_state import active_room_id, all_rooms
from ..task.locks_state import all_locks


def _project_part(state):
    settings = state.get("settings") or {}
    return (active_room_id(state), all_locks(state), state.get("path_format"),
            plan_summaries(state),
            [room["id"] for room in all_rooms(state)], {key: settings.get(key) for key in PROJECT_SETTING_KEYS},
            {key: state.get(key) for key in PROJECT_STATE_KEYS})


def _parts(record):
    return None if record is None else tuple(record.get(name, []) for name in RECORD_NAMES)


def _append_abort(log, record_id):
    fileio.append_line(log, f"\n<!-- adesk:abort:{record_id} -->\n")


def _disk_room(base, rid, previous):
    folder = room_dir(base, rid)
    legacy = previous is not None and previous.get("schema_version") not in ROOM_FILE_VERSIONS
    project_tx = (previous or {}).get("storage_commit")
    record, room_tx, pending = room_record(folder, project_tx, legacy)
    log = folder / "chat.md"
    log_ver = chat_storage.log_version(log)
    existing, info = chat_storage.read_chat(log, None if pending else room_tx)
    commits, incomplete = info if info else (set(), None)
    committed = not pending or room_tx in commits
    current = room_tx if committed else None
    old = json_object(folder / "setting.json", server_text(None, "storage_room_setting_label")) or {}
    storage = old.pop("_storage", {})
    tx = storage.get("transaction")
    aborted = False
    if current and current not in commits and (tx == current or not legacy):
        if incomplete:
            _append_abort(log, incomplete)
            aborted = True
        fileio.append_line(log, f"<!-- adesk:commit:{current} -->\n")
        log_ver = chat_storage.log_version(log)
    stale = not legacy and (not committed or tx is not None and tx not in commits and tx != current)
    if tx not in commits and tx != current:
        old = storage.get("previous") or {}
    old.pop("_order", None)
    effective = None if legacy else (record if committed else record["previous"])
    states = {} if effective is None else effective.get(MESSAGE_STATES) or {}
    originals = {m["id"]: dict(m) for m in existing if m["id"] in states}
    chat_storage.apply_states(existing, states)
    setting_tx = tx if not stale and isinstance(tx, str) and tx else None
    return dict(setting=old, setting_tx=setting_tx, incomplete=incomplete, aborted=aborted, stale=stale, states=states,
                record=None if effective is None else {key: effective.get(key, []) for key in RECORD_KEYS},
                messages={m["id"]: {k: v for k, v in m.items() if k != "_order"} for m in existing},
                orders={m["id"]: m.get("_order") for m in existing},
                originals=originals, cached_log_version=log_ver, room_tx=current)


def _prune_patch(patch, original):
    if not original or original.get("storage_incomplete"):
        return patch
    result = {key: value for key, value in patch.items()
              if key != "_unset" and (key not in original or original[key] != value)}
    unset = [key for key in patch.get("_unset", ()) if key in original]
    if unset:
        result["_unset"] = unset
    return result


def _message_changes(info, items, folder, originals_out=None):
    updates, states = [], {}
    log_path = folder / "chat.md"
    cached_originals = info.get("originals")
    cached_log_version = info.get("cached_log_version")
    originals = None
    first_originals = {}
    checked_log = False
    read_raw = False
    for index, (order, message) in enumerate(items):
        stored = info["messages"].get(message["id"])
        if (stored is None or chat_record.text_changed(stored, message)
                or message["id"] == info.get("incomplete")
                or stored.get("storage_incomplete") and stored != message):
            previous_message_id = items[index - 1][1]["id"] if index else None
            updates.append((order, message, previous_message_id))
            continue
        patch = info["states"].get(message["id"], {})
        if stored != message:
            patch = chat_record.message_patch(stored, message, patch)
        reordered = info["orders"].get(message["id"]) != order
        if reordered:
            patch = dict(patch, _order=order)
        if patch and message["id"] in info["states"] and (stored != message or reordered):
            if not checked_log:
                checked_log = True
                if cached_originals is not None and cached_log_version is not None:
                    if chat_storage.log_version(log_path) == cached_log_version:
                        originals = cached_originals
            if not read_raw and (originals is None or message["id"] not in originals
                                 or "_order" in patch and "_order" not in originals[message["id"]]):
                raw, _ = chat_storage.read_chat(log_path, info["room_tx"])
                originals = {m["id"]: m for m in raw}
                read_raw = True
            patch = _prune_patch(patch, originals.get(message["id"]))
        if patch:
            states[message["id"]] = patch
            if (originals_out is not None and message["id"] not in info["states"]
                    and not stored.get("storage_incomplete") and not message.get("storage_incomplete")):
                first_originals[message["id"]] = stored
    if originals_out is not None:
        if not checked_log and cached_originals is not None and cached_log_version is not None:
            if chat_storage.log_version(log_path) == cached_log_version:
                originals = cached_originals
        if cached_log_version is None or chat_storage.log_version(log_path) == cached_log_version:
            originals_out.update({mid: deepcopy(msg) for mid, msg in first_originals.items()})
        if originals is not None:
            updated_ids = {message["id"] for _, message, _ in updates}
            originals_out.update({
                mid: msg for mid, msg in originals.items()
                if mid in states and mid not in updated_ids
            })
    return updates, states


def _work_message(message):
    copy = dict(message)
    if isinstance(copy.get("deliveries"), list):
        copy["deliveries"] = [dict(item) if isinstance(item, dict) else item for item in copy["deliveries"]]
    return copy


def _written(state, touched):
    work = dict(state)
    set_messages(work, [_work_message(m) if touched is None or m.get("room_id") in touched else m
                        for m in all_messages(state)])
    chat_storage.archive_calls(work, touched)
    for message in all_messages(work):
        if touched is not None and message.get("room_id") not in touched:
            continue
        for item in deliveries(message):
            fields = {key: value for key, value in item.items() if key in (
                "agent_id", "run_id", "kind", "status", "reason", "delivery_id", "request_id",
                "reply_request_id", "call")}
            item.clear()
            item.update(fields)
    return work


def write_state(path, state, *, writer=atomic_json, reset=False, baseline=None, touched=None,
                project_revision=None, project_commit=None, room_cache=None, deleted_room_ids=()):
    transaction = uuid.uuid4().hex
    base = path.parent
    base_state = baseline if not reset else None
    previous = (json_object(path, server_text(None, "storage_room_state_label"))
                if base_state is None and not reset else None)
    records = room_records(state)
    if base_state is None:
        touched = None
    else:
        base_records = room_records(base_state)
        if touched is not None:
            touched = set(touched) | {rid for rid, record in records.items()
                                      if _parts(record) != _parts(base_records.get(rid))}
            touched |= {proposal["room_id"] for proposal in chat_storage.unreported_proposals(state)}
        base_state = _written(base_state, touched)
    state = _written(state, touched)
    rooms = {r["id"]: dict(r, project_root=".") for r in all_rooms(state)}
    empty = dict(setting={}, setting_tx=None, incomplete=None, stale=False, record=None, messages={}, orders={}, states={})
    old = {}
    compacted = None
    if base_state is not None:
        for room in all_rooms(base_state):
            old[room["id"]] = dict(empty, setting=dict(room, project_root="."), record=base_records[room["id"]],
                                   messages={}, orders={}, states=None)
        for order, item in enumerate(all_messages(base_state)):
            if item.get("room_id") not in old or touched is not None and item["room_id"] not in touched:
                continue
            cleaned = {k: v for k, v in item.items() if k not in ("_order", "storage_incomplete")}
            if "text" in cleaned:
                cleaned["text"] = str(cleaned["text"])
            old[item["room_id"]]["messages"][item["id"]] = cleaned
            old[item["room_id"]]["orders"][item["id"]] = order
        old_ids = list(old)
        persisted_project = (
            json_object(path, server_text(None, "storage_room_state_label"))
            if type(project_revision) is not int or project_commit is None
            else None
        )
        old_revision = base_state["revision"]
        if type(project_revision) is int:
            old_project = project_revision
        elif persisted_project is not None:
            old_project = record_revision(persisted_project)
        else:
            old_project = 0
        if project_commit is None and persisted_project is not None:
            project_commit = persisted_project.get("storage_commit")
        project_changed = _project_part(state) != _project_part(base_state)
    else:
        if reset or previous is not None and previous.get("schema_version") not in ROOM_FILE_VERSIONS:
            old_ids = [setting.parent.name for setting in base.glob("*/setting.json")]
        else:
            old_ids = room_ids(previous, base) if previous is not None else []
        for rid in rooms:
            old[rid] = _disk_room(base, rid, None if reset else previous)
        known = previous is not None and previous.get("schema_version") in ROOM_FILE_VERSIONS
        old_revision = disk_revision(previous, base) if known else 0
        old_revision = old_revision if type(old_revision) is int else 0
        old_project = record_revision(previous) if known else 0
        strip = lambda value: {k: v for k, v in value.items() if k not in ("revision", "storage_commit")}
        project_changed = not known or previous.get("schema_version") != SCHEMA_VERSION
        if not project_changed:
            compacted = chat_storage.compact(state)
            project_changed = strip(previous) != strip(compacted)
    removed = [rid for rid in old_ids if rid not in rooms]
    changed = []
    by_room = {}
    for i, m in enumerate(all_messages(state)):
        by_room.setdefault(m.get("room_id"), []).append((i, m))
    for rid, room in rooms.items():
        if touched is not None and rid not in touched:
            continue
        info = old.get(rid, empty)
        items = by_room.get(rid, [])
        dirty = any(info["messages"].get(m["id"]) != m or info["orders"].get(m["id"]) != i for i, m in items)
        if room != info["setting"] or dirty or info["stale"] or info.get("aborted") or _parts(records[rid]) != _parts(info["record"]):
            folder = room_dir(base, rid)
            if info["states"] is None:
                cached = room_cache.get(folder) if room_cache is not None and not reset else None
                state_version = chat_storage.log_version(folder / "state.json") if cached is not None else None
                if cached is not None and state_version is not None and cached.get("state_version") == state_version:
                    info = dict(
                        info,
                        states=cached["states"],
                        room_tx=cached["room_tx"],
                        setting_tx=cached["setting_tx"],
                        cached_log_version=cached.get("log_version"),
                        originals=cached.get("originals"),
                    )
                else:
                    prev_record = room_record(folder, None, False)[0]
                    prev_setting_tx = prev_record.get("setting_commit", prev_record.get("storage_commit"))
                    info = dict(
                        info,
                        states=prev_record.get(MESSAGE_STATES) or {},
                        room_tx=prev_record.get("storage_commit"),
                        setting_tx=prev_setting_tx if isinstance(prev_setting_tx, str) and prev_setting_tx else None,
                    )
            kept_originals = {} if room_cache is not None and not reset else None
            updates, states = _message_changes(info, items, folder, originals_out=kept_originals)
            changed.append((rid, room, info, updates, states, kept_originals))
    whole = project_changed or bool(removed) or len(changed) != 1
    logs = []
    cache_updates = []
    clear_revision_marker(base)
    for rid, room, info, updates, states, kept_originals in changed:
        folder = room_dir(base, rid)
        if room_cache is not None:
            room_cache.pop(folder, None)
        log = folder / "chat.md"
        if info["incomplete"] and not info.get("aborted"):
            _append_abort(log, info["incomplete"])
        for order, message, previous_message_id in updates:
            chat_storage.append_message(log, message, order=order, transaction=transaction,
                                        previous_message_id=previous_message_id)
        setting_path = folder / "setting.json"
        setting_tx = info.get("setting_tx")
        write_setting = (
            room != info["setting"]
            or info["stale"]
            or not setting_tx
            or not setting_path.is_file()
        )
        if write_setting:
            writer(setting_path, dict(room, _storage=dict(transaction=transaction, previous=info["setting"])))
        value = dict(schema_version=SCHEMA_VERSION, revision=state["revision"], storage_commit=transaction,
                     project_seen=state["revision"] if whole else old_project, **records[rid])
        if not write_setting:
            value["setting_commit"] = setting_tx
        if states:
            value[MESSAGE_STATES] = states
        if whole:
            value["previous"] = dict(revision=old_revision, project_seen=old_project,
                                     **(info["record"] or {key: [] for key in RECORD_KEYS}))
            if info["states"]:
                value["previous"][MESSAGE_STATES] = info["states"]
        writer(folder / "state.json", value)
        logs.append(log)
        if room_cache is not None and not reset:
            cache_updates.append((folder, log, states, transaction if write_setting else setting_tx, kept_originals))
    if whole:
        value = compacted if compacted is not None else chat_storage.compact(state)
        value["storage_commit"] = transaction
        writer(path, value)
        write_revision_marker(base, revision=state["revision"], project_revision=state["revision"],
                              project_commit=transaction, room_id=None)
    else:
        commit_id = project_commit if project_commit is not None else (
            previous.get("storage_commit") if previous is not None else None)
        if commit_id is not None:
            write_revision_marker(base, revision=state["revision"], project_revision=old_project,
                                  project_commit=commit_id, room_id=changed[0][0])
    for log in logs:
        fileio.append_line(log, f"<!-- adesk:commit:{transaction} -->\n")
    if room_cache is not None and not reset:
        for folder, log, states, new_setting_tx, kept_originals in cache_updates:
            room_cache[folder] = dict(
                state_version=chat_storage.log_version(folder / "state.json"),
                states=states,
                room_tx=transaction,
                setting_tx=new_setting_tx,
                log_version=chat_storage.log_version(log),
                originals=kept_originals,
            )
    if room_cache is not None and reset:
        for key in [key for key in room_cache if key.parent == base]:
            room_cache.pop(key, None)
    for rid in () if reset else removed:
        folder = room_dir(base, rid)
        if room_cache is not None:
            room_cache.pop(folder, None)
        if rid not in deleted_room_ids:
            continue
        try:
            if not runtime_retention.contains_link(folder):
                shutil.rmtree(folder)
        except OSError:
            pass
