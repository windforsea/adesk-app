from copy import deepcopy
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from .. import fileio
from ..fileio import atomic_json, atomic_text, load_json, resolve_in_root
from ..project.rooms_state import all_rooms
from ..texts import server_text
from . import chat_meta, chat_split_plan, chat_storage, room_state_files, runtime_retention, split_snapshot
from .room_state_files import MESSAGE_STATES, stored_proposal
from .store_validation import ROOM_FILE_VERSIONS, SCHEMA_VERSION


_NAME = r"chat\.([0-9]{3,})\.md"
_PREVIOUS = re.compile(r"<!-- previous: (" + _NAME + r") -->")
COMPACT_COMMIT_LIMIT = 100


def _archive_names(folder):
    return ((int(match[1]), path.name) for path in Path(folder).glob("chat.*.md")
            if (match := re.fullmatch(_NAME, path.name)) and path.is_file())


def archive_names(folder):
    return [name for _, name in sorted(_archive_names(folder))]


def next_name(folder):
    numbers = (number for number, _ in _archive_names(folder))
    return f"chat.{max(numbers, default=0) + 1:03d}.md"


def _latest_name(folder):
    return max(_archive_names(folder), default=(0, None))[1]


def previous_line(name):
    if name is None:
        return ""
    if not re.fullmatch(_NAME, name):
        raise ValueError(name)
    return f"<!-- previous: {name} -->\n"


def read_previous(path):
    with Path(path).open(encoding="utf-8", errors="replace") as stream:
        return _previous_name(stream.readline().removesuffix("\n"))


def _previous_name(line):
    match = _PREVIOUS.fullmatch(line)
    return match[1] if match else None


def _paths(folder, name):
    if not re.fullmatch(_NAME, name):
        raise ValueError(name)
    folder = Path(folder).absolute()
    log = folder / name
    return tuple(resolve_in_root(folder.parent, path) for path in
                 (log, chat_meta.meta_path(folder, name), log.with_suffix(".state.json")))


def write_archive(folder, name, messages, *, proposals=(), requests=(), runs=(),
                  message_states=None, previous=None):
    log, meta, state = _paths(folder, name)
    if log.exists():
        raise FileExistsError(log)
    latest = {message["id"]: message for message in messages}
    items = chat_storage.apply_states(deepcopy(list(latest.values())), message_states)
    pairs = ((message.get("_order", order), message) for order, message in enumerate(items))
    encoded = chat_split_plan.encode_records(pairs, log.parent.name)
    _write_archive(log, meta, state, encoded, previous, proposals, requests, runs)


def _write_archive(log, meta, state, encoded, previous, proposals, requests, runs):
    if log.exists():
        raise FileExistsError(log)
    records, entries = encoded
    records = [previous_line(previous), *records]
    value = dict(proposals=[stored_proposal(proposal) for proposal in proposals],
                 requests=list(requests), runs=list(runs))
    log.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".archive-", dir=log.parent) as directory:
        temp = Path(directory)
        atomic_text(temp / log.name, "".join(records))
        atomic_text(temp / meta.name, "".join(entries))
        fileio.atomic_json(temp / state.name, value)
        for path in (meta, state, log):
            fileio.replace_file(temp / path.name, path)


def read_archive(folder, name):
    log, meta, state = _paths(folder, name)
    previous = read_previous(log)
    records = load_json(state)
    messages, _ = chat_storage.read_chat(log, meta_path=meta)
    messages.sort(key=lambda message: message["_order"])
    for message in messages:
        message.pop("_order")
    return messages, records, previous


def _room_tx_info(folder, project_tx, *, scan=None):
    record, room_tx, pending = room_state_files.room_record(folder, project_tx, False)
    log = folder / "chat.md"
    messages, info = chat_storage.read_chat(log, None if pending else room_tx, scan=scan)
    commits, incomplete = info if info else (set(), None)
    setting = room_state_files.json_object(folder / "setting.json",
                                           server_text(None, "storage_room_setting_label")) or {}
    storage = setting.get("_storage") if isinstance(setting.get("_storage"), dict) else {}
    setting_tx = storage.get("transaction")
    room_committed = not pending or room_tx in commits
    setting_committed = setting_tx is None or setting_tx in commits
    can_clear_previous = isinstance(room_tx, str) and bool(room_tx) and room_tx in commits
    clean = room_committed and setting_committed and incomplete is None
    return dict(
        record=record,
        messages=messages,
        room_tx=room_tx,
        setting_tx=setting_tx,
        pending=pending,
        commits=commits,
        incomplete=incomplete,
        can_clear_previous=can_clear_previous,
        clean=clean,
    )


def _trim_room_state(folder, *, removed_msg_ids, removed_proposal_ids, removed_run_ids, removed_req_ids,
                     drop_all_message_states=False, clear_previous=False):
    state_file = folder / "state.json"
    record = room_state_files.json_object(state_file, server_text(None, "storage_room_state_label"))
    if record is None:
        return False
    changed = False
    updated = dict(record)
    for name, order_key, removed in (
        ("proposals", "proposal_order", removed_proposal_ids),
        ("runs", "run_order", removed_run_ids),
        ("requests", "request_order", removed_req_ids),
    ):
        items = updated.get(name)
        if not isinstance(items, list):
            continue
        orders = updated.get(order_key)
        has_orders = isinstance(orders, list) and len(orders) == len(items)
        kept_items, kept_orders = [], []
        for idx, item in enumerate(items):
            if isinstance(item, dict) and item.get("id") in removed:
                changed = True
                continue
            kept_items.append(item)
            if has_orders:
                kept_orders.append(orders[idx])
        updated[name] = kept_items
        if has_orders:
            updated[order_key] = kept_orders
    if MESSAGE_STATES in updated:
        if drop_all_message_states:
            updated.pop(MESSAGE_STATES, None)
            changed = True
        elif isinstance(updated[MESSAGE_STATES], dict) and removed_msg_ids:
            filtered = {mid: patch for mid, patch in updated[MESSAGE_STATES].items() if mid not in removed_msg_ids}
            if len(filtered) != len(updated[MESSAGE_STATES]):
                changed = True
                if filtered:
                    updated[MESSAGE_STATES] = filtered
                else:
                    updated.pop(MESSAGE_STATES, None)
    if clear_previous and "previous" in updated:
        updated.pop("previous", None)
        changed = True
    if not changed:
        return False
    fileio.atomic_json(state_file, updated)
    return True


def _rewrite_active_room(folder, kept_pairs, *, previous_archive, removed_msg_ids,
                         removed_proposal_ids, removed_run_ids, removed_req_ids, project_tx=None, tx_info=None,
                         encoded=None):
    if tx_info is None:
        tx_info = _room_tx_info(folder, project_tx)
    commits = tx_info["commits"]
    records, entries = encoded if encoded is not None else chat_split_plan.encode_records(kept_pairs, folder.name)
    records = [previous_line(previous_archive), *records]
    for tx in dict.fromkeys(tx for tx in (tx_info["room_tx"], tx_info["setting_tx"])
                            if isinstance(tx, str) and tx and tx in commits):
        records.append(f"<!-- adesk:commit:{tx} -->\n")
    log = folder / "chat.md"
    meta = chat_meta.meta_path(folder)
    with TemporaryDirectory(prefix=".split-", dir=folder) as directory:
        temp = Path(directory)
        atomic_text(temp / meta.name, "".join(entries))
        atomic_text(temp / log.name, "".join(records))
        fileio.replace_file(temp / meta.name, meta)
        fileio.replace_file(temp / log.name, log)
    _trim_room_state(folder, removed_msg_ids=removed_msg_ids, removed_proposal_ids=removed_proposal_ids,
                     removed_run_ids=removed_run_ids, removed_req_ids=removed_req_ids,
                     drop_all_message_states=True, clear_previous=tx_info["can_clear_previous"])


def _record_ids(records, key):
    return {item["id"] for item in records.get(key, []) if isinstance(item, dict) and item.get("id")}


def _has_stale_records(record, removed_prop_ids, removed_run_ids, removed_req_ids):
    return any(
        isinstance(item, dict) and item.get("id") in removed
        for name, removed in (
            ("proposals", removed_prop_ids),
            ("runs", removed_run_ids),
            ("requests", removed_req_ids),
        )
        for item in (record.get(name) if isinstance(record.get(name), list) else ())
    )


def recover_interrupted(base):
    base = Path(base)
    project_file = base / "state.json"
    if not project_file.is_file():
        return False
    try:
        project = load_json(project_file)
    except (OSError, ValueError):
        return False
    if not isinstance(project, dict) or project.get("schema_version") not in ROOM_FILE_VERSIONS:
        return False
    try:
        rids = room_state_files.room_ids(project, base)
    except ValueError:
        return False
    project_tx = project.get("storage_commit")
    recovered = False
    for rid in rids:
        try:
            folder = room_state_files.room_dir(base, rid)
        except ValueError:
            continue
        log = folder / "chat.md"
        if not log.is_file():
            continue
        latest = _latest_name(folder)
        if latest is None:
            continue
        try:
            current_prev = read_previous(log)
        except OSError:
            continue
        if current_prev != latest:
            try:
                archived_msgs, archived_records, _ = read_archive(folder, latest)
            except (OSError, ValueError):
                continue
            if not archived_msgs:
                continue
            try:
                existing, _ = chat_storage.read_chat(log)
                existing_ids = {m["id"] for m in existing}
                if archived_msgs[-1]["id"] not in existing_ids:
                    continue
                room_state = room_state_files.json_object(folder / "state.json",
                                                          server_text(None, "storage_room_state_label")) or {}
                chat_storage.apply_states(existing, room_state.get(MESSAGE_STATES))
                existing.sort(key=lambda m: m.get("_order", 0))
                archived_msg_ids = {m["id"] for m in archived_msgs}
                kept_pairs = [(m.get("_order", idx), {k: v for k, v in m.items() if k != "_order"})
                              for idx, m in enumerate(existing) if m["id"] not in archived_msg_ids]
                removed_prop_ids = _record_ids(archived_records, "proposals")
                removed_run_ids = _record_ids(archived_records, "runs")
                removed_req_ids = _record_ids(archived_records, "requests")
                _rewrite_active_room(folder, kept_pairs, previous_archive=latest,
                                     removed_msg_ids=archived_msg_ids, removed_proposal_ids=removed_prop_ids,
                                     removed_run_ids=removed_run_ids, removed_req_ids=removed_req_ids,
                                     project_tx=project_tx)
            except (OSError, ValueError):
                continue
            recovered = True
        else:
            try:
                _, _, arch_state_path = _paths(folder, latest)
                archived_records = load_json(arch_state_path)
            except (OSError, ValueError):
                continue
            if not isinstance(archived_records, dict):
                continue
            removed_prop_ids = _record_ids(archived_records, "proposals")
            removed_run_ids = _record_ids(archived_records, "runs")
            removed_req_ids = _record_ids(archived_records, "requests")
            if not (removed_prop_ids or removed_run_ids or removed_req_ids):
                continue
            try:
                record, _, pending = room_state_files.room_record(folder, project_tx, False)
            except (OSError, ValueError):
                continue
            if pending or not _has_stale_records(record, removed_prop_ids, removed_run_ids, removed_req_ids):
                continue
            try:
                tx_info = _room_tx_info(folder, project_tx)
            except (OSError, ValueError):
                continue
            if tx_info["pending"]:
                continue
            if not _has_stale_records(tx_info["record"], removed_prop_ids, removed_run_ids, removed_req_ids):
                continue
            try:
                if _trim_room_state(folder, removed_msg_ids=set(), removed_proposal_ids=removed_prop_ids,
                                    removed_run_ids=removed_run_ids, removed_req_ids=removed_req_ids,
                                    clear_previous=tx_info["can_clear_previous"]):
                    recovered = True
            except (OSError, ValueError):
                continue
    if recovered:
        room_state_files.clear_revision_marker(base)
    return recovered


def _active_meta_keys(scan, committed):
    stored = scan.get("stored") or {}
    latest_by_msg = {}
    for record in scan.get("records", ()):
        if record["abort"] or record["end"] is None:
            continue
        metadata = record["metadata"]
        tx = metadata.get("transaction")
        if tx is not None and tx not in committed:
            continue
        if "message" in metadata:
            msg_id = metadata["message"].get("id") or record["id"]
            latest_by_msg[msg_id] = None
            continue
        key = (record["id"], tx)
        entry = stored.get(key)
        msg_id = (entry["message"].get("id") if entry is not None else None) or record["id"]
        latest_by_msg[msg_id] = key if entry is not None else None
    return {key for key in latest_by_msg.values() if key is not None}


def _compact_room_log(folder, project_tx, log_counts):
    log = folder / "chat.md"
    if not log.is_file():
        return False
    cached = log_counts.get(log) if log_counts is not None else None
    if cached and cached[0] == chat_storage.log_version(log):
        if cached[1] <= COMPACT_COMMIT_LIMIT:
            return False
        previous = read_previous(log)
    else:
        text = log.read_text(encoding="utf-8", errors="replace")
        if len(chat_storage.COMMIT.findall(text)) <= COMPACT_COMMIT_LIMIT:
            return False
        previous = _previous_name(text.partition("\n")[0])
    tx_info = _room_tx_info(folder, project_tx)
    if not tx_info["clean"]:
        return False
    messages = tx_info["messages"]
    chat_storage.apply_states(messages, tx_info["record"].get(MESSAGE_STATES))
    kept_pairs = sorted(((message.pop("_order"), message) for message in messages), key=lambda pair: pair[0])
    backup = runtime_retention.new_backup_folder(folder.parent, SCHEMA_VERSION)
    split_snapshot.backup_room(backup, folder)
    _rewrite_active_room(folder, kept_pairs, previous_archive=previous, removed_msg_ids=set(),
                         removed_proposal_ids=set(), removed_run_ids=set(), removed_req_ids=set(),
                         tx_info=tx_info)
    return True


def split_rooms(path, state, root, *, records=None, log_counts=None, targets=None, prepared=None):
    base = Path(path).parent
    if not Path(path).is_file():
        return None
    try:
        project_file = load_json(path)
    except (OSError, ValueError):
        return None
    project_tx = project_file.get("storage_commit") if isinstance(project_file, dict) else None
    if targets is None:
        targets = chat_split_plan.split_targets(base, state)
    if prepared is None and any(plan for _, plan in targets.values()):
        version = chat_split_plan.split_version(Path(path), targets)
        if state.get("revision") != room_state_files.disk_revision(project_file, base):
            return False
        prepared = chat_split_plan.prepare_splits(state, root, targets, records)
        if version != chat_split_plan.split_version(Path(path), targets):
            return False
    backup_root = None
    compact_backup = None
    touched_ids = []
    damaged = {room["id"] for room in all_rooms(state) if room.get("split_damaged")}
    for room_id, (count, plan) in targets.items():
        folder = room_state_files.room_dir(base, room_id)
        if plan is None:
            try:
                if room_id not in damaged and _compact_room_log(folder, project_tx, log_counts):
                    continue
            except (OSError, ValueError) as exc:
                if records is not None:
                    records.error("chat_log_compact", f"room={room_id} {exc}")
                continue
            meta = chat_meta.meta_path(folder)
            if chat_meta.needs_compact(meta, count):
                try:
                    scan = {}
                    tx_info = _room_tx_info(folder, project_tx, scan=scan)
                    if tx_info["clean"]:
                        committed = tx_info["commits"]
                        active_keys = _active_meta_keys(scan, committed)

                        def _meta_backup(room_folder=folder, meta_file=meta):
                            nonlocal compact_backup
                            if compact_backup is None:
                                compact_backup = runtime_retention.new_backup_folder(base, SCHEMA_VERSION)
                            return compact_backup / room_folder.name / meta_file.name

                        chat_meta.compact(meta, active_keys, committed, backup_path=_meta_backup)
                except (OSError, ValueError) as exc:
                    if records is not None:
                        records.error("chat_meta_compact", f"room={room_id} {exc}")
            continue
        try:
            tx_info = _room_tx_info(folder, project_tx)
        except (OSError, ValueError) as exc:
            if records is not None:
                records.error("chat_archive_split", f"room={room_id} {exc}")
            continue
        if not tx_info["clean"]:
            if records is not None:
                records.error("chat_archive_split", f"room={room_id} uncommitted_or_incomplete")
            continue
        if room_id not in prepared:
            continue
        archived, active = prepared[room_id]
        try:
            if backup_root is None:
                backup_root = split_snapshot.backup_project(Path(path), SCHEMA_VERSION)
            split_snapshot.backup_room(backup_root, folder)
            log = folder / "chat.md"
            previous = read_previous(log) if log.is_file() else None
            archive_name = next_name(folder)
        except (OSError, ValueError) as exc:
            if records is not None:
                records.error("chat_archive_split", f"room={room_id} {exc}")
            continue
        touched_ids.append(room_id)
        split_snapshot.record_progress(path, backup_root, touched_ids)
        _write_archive(*_paths(folder, archive_name), archived, previous, plan["archived_proposals"],
                       plan["archived_reqs"], plan["archived_runs"])
        _rewrite_active_room(folder, None, previous_archive=archive_name, encoded=active,
                             removed_msg_ids=plan["archived_msg_ids"],
                             removed_proposal_ids=plan["archived_proposal_ids"],
                             removed_run_ids=plan["archived_run_ids"],
                             removed_req_ids=plan["archived_req_ids"],
                             tx_info=tx_info)
    if not touched_ids:
        return False
    next_revision = state["revision"] + 1
    atomic_json(path, dict(project_file, revision=next_revision))
    room_state_files.write_revision_marker(
        base,
        revision=next_revision,
        project_revision=next_revision,
        project_commit=project_file.get("storage_commit"),
        room_id=None,
    )
    return True
