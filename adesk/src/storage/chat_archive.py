from copy import deepcopy
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from .. import fileio
from ..conversation.basics import all_messages, all_requests, all_runs, set_messages, set_requests, set_runs
from ..fileio import atomic_json, atomic_text, load_json, resolve_in_root
from ..plan import lifecycle as plan_lifecycle
from ..plan.proposals_state import all_proposals, set_proposals
from ..project.rooms_state import all_rooms
from ..texts import server_text
from . import chat_meta, chat_record, chat_storage, room_state_files, runtime_retention, split_snapshot, state_quarantine
from .chat_split_plan import plan_room_split
from .room_state_files import MESSAGE_STATES, stored_proposal
from .store_validation import ROOM_FILE_VERSIONS, SCHEMA_VERSION, validate_state


_NAME = r"chat\.([0-9]{3,})\.md"
_PREVIOUS = re.compile(r"<!-- previous: (" + _NAME + r") -->")
COMPACT_COMMIT_LIMIT = 100


def _archive_names(folder):
    return ((int(match[1]), path.name) for path in Path(folder).glob("chat.*.md")
            if (match := re.fullmatch(_NAME, path.name)) and path.is_file())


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


def _encode_records(pairs, room_name, previous):
    records, entries = [previous_line(previous)], []
    previous_message_id = None
    for order, message in pairs:
        record_id = chat_record.ensure_record_id(message.get("id", ""))
        record, entry = chat_record.encode(message, record_id, room_name, order=order,
                                           previous_message_id=previous_message_id)
        previous_message_id = message["id"]
        records.append(record)
        entries.append(chat_meta.entry_line(entry))
    return records, entries


def write_archive(folder, name, messages, *, proposals=(), requests=(), runs=(),
                  message_states=None, previous=None):
    log, meta, state = _paths(folder, name)
    if log.exists():
        raise FileExistsError(log)
    latest = {message["id"]: message for message in messages}
    items = chat_storage.apply_states(deepcopy(list(latest.values())), message_states)
    pairs = ((message.get("_order", order), message) for order, message in enumerate(items))
    records, entries = _encode_records(pairs, log.parent.name, previous)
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


def _room_tx_info(folder, project_tx):
    record, room_tx, pending = room_state_files.room_record(folder, project_tx, False)
    log = folder / "chat.md"
    messages, info = chat_storage.read_chat(log, None if pending else room_tx)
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
                         removed_proposal_ids, removed_run_ids, removed_req_ids, project_tx=None, tx_info=None):
    if tx_info is None:
        tx_info = _room_tx_info(folder, project_tx)
    commits = tx_info["commits"]
    records, entries = _encode_records(kept_pairs, folder.name, previous_archive)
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
                tx_info = _room_tx_info(folder, project_tx)
            except (OSError, ValueError):
                continue
            if tx_info["pending"]:
                continue
            record = tx_info["record"]
            has_stale = any(
                isinstance(item, dict) and item.get("id") in removed
                for name, removed in (
                    ("proposals", removed_prop_ids),
                    ("runs", removed_run_ids),
                    ("requests", removed_req_ids),
                )
                for item in (record.get(name) if isinstance(record.get(name), list) else ())
            )
            if not has_stale:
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


def _active_meta_keys(folder, commits):
    log = folder / "chat.md"
    try:
        with log.open(encoding="utf-8", errors="replace", newline="") as stream:
            text = stream.read()
    except FileNotFoundError:
        return set(), set()
    found = chat_storage.scan_records(text)
    if found["incomplete"] is not None:
        return None, None
    committed = found["committed"] | commits
    stored = chat_meta.read(chat_meta.meta_path(folder))
    latest_by_msg = {}
    for record in found["records"]:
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
    return {key for key in latest_by_msg.values() if key is not None}, committed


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


def split_rooms(path, state, root, *, records=None, log_counts=None):
    base = Path(path).parent
    if not Path(path).is_file():
        return None
    try:
        project_file = load_json(path)
    except (OSError, ValueError):
        return None
    project_tx = project_file.get("storage_commit") if isinstance(project_file, dict) else None
    single_room = len(all_rooms(state)) == 1
    messages_by_room = {}
    for index, msg in enumerate(all_messages(state)):
        rid = msg.get("room_id")
        if rid is not None:
            messages_by_room.setdefault(rid, []).append((index, msg))
    backup_root = None
    compact_backup = None
    touched_ids = []
    for room in all_rooms(state):
        room_id = room["id"]
        try:
            folder = room_state_files.room_dir(base, room_id)
        except ValueError:
            continue
        room_messages = messages_by_room.get(room_id, ())
        plan = plan_room_split(state, room, folder, room_messages=room_messages)
        if plan is None:
            try:
                if not room.get("split_damaged") and _compact_room_log(folder, project_tx, log_counts):
                    continue
            except (OSError, ValueError) as exc:
                if records is not None:
                    records.error("chat_log_compact", f"room={room_id} {exc}")
                continue
            meta = chat_meta.meta_path(folder)
            if chat_meta.needs_compact(meta, len(room_messages)):
                try:
                    tx_info = _room_tx_info(folder, project_tx)
                    if tx_info["clean"]:
                        active_keys, committed = _active_meta_keys(folder, tx_info["commits"])
                        if active_keys is not None:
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
        kept_msgs = [deepcopy(m) for _, m in plan["kept_pairs"]]
        candidate = dict(state)
        set_messages(candidate, [m for m in all_messages(state) if m.get("room_id") != room_id] + kept_msgs)
        set_proposals(candidate, [p for p in all_proposals(state)
                                  if p.get("room_id") != room_id or p["id"] not in plan["archived_proposal_ids"]])
        set_runs(candidate, [r for r in all_runs(state)
                             if r.get("room_id") != room_id or r["id"] not in plan["archived_run_ids"]])
        set_requests(candidate, [r for r in all_requests(state)
                                 if r.get("room_id") != room_id or r["id"] not in plan["archived_req_ids"]])
        chat_storage.archive_calls(candidate, {room_id})
        try:
            validate_state(candidate, root)
            plan_lifecycle.validate_saved(candidate)
        except state_quarantine.VALIDATION_ERRORS as exc:
            if records is not None:
                records.error("chat_archive_split", f"room={room_id} {exc}")
            continue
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
        archived_work = dict(
            messages=deepcopy(plan["archived_msgs"]),
            runs=plan["archived_runs"],
            requests=plan["archived_reqs"],
            proposals=[],
        )
        chat_storage.archive_calls(archived_work, {room_id})
        touched_ids.append(room_id)
        split_snapshot.record_progress(path, backup_root, touched_ids)
        write_archive(folder, archive_name, archived_work["messages"],
                      proposals=plan["archived_proposals"], requests=plan["archived_reqs"],
                      runs=plan["archived_runs"], previous=previous)
        kept_by_id = {m["id"]: m for m in kept_msgs}
        rewritten_pairs = [
            (new_idx if single_room else orig_idx, kept_by_id[m["id"]])
            for new_idx, (orig_idx, m) in enumerate(plan["kept_pairs"])
        ]
        _rewrite_active_room(folder, rewritten_pairs, previous_archive=archive_name,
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
