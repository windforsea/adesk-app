from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
import uuid

from .. import fileio
from ..conversation import request_states
from ..conversation.basics import all_messages, all_requests, all_runs, set_messages, set_requests, set_runs
from ..fileio import atomic_text, is_link, load_json, resolve_in_root
from ..plan import lifecycle as plan_lifecycle
from ..plan.proposals_state import all_proposals, set_proposals
from ..project.rooms_state import all_rooms
from ..task.locks_state import all_locks
from ..texts import server_text
from . import chat_meta, chat_record, chat_storage, room_state_files, state_quarantine
from .room_state_files import MESSAGE_STATES, stored_proposal
from .runtime_retention import backup_dir
from .store_validation import ROOM_FILE_VERSIONS, SCHEMA_VERSION, validate_state


_NAME = r"chat\.([0-9]{3,})\.md"
_PREVIOUS = re.compile(r"<!-- previous: (" + _NAME + r") -->")
SPLIT_MESSAGE_LIMIT = 480
KEEP_MESSAGE_COUNT = 240
SPLIT_FILE_BYTES = 2 * 1024 * 1024


def next_name(folder):
    numbers = (int(match[1]) for path in Path(folder).glob("chat.*.md")
               if (match := re.fullmatch(_NAME, path.name)) and path.is_file())
    return f"chat.{max(numbers, default=0) + 1:03d}.md"


def _latest_name(folder):
    matches = [(int(match[1]), path.name) for path in Path(folder).glob("chat.*.md")
               if (match := re.fullmatch(_NAME, path.name)) and path.is_file()]
    return max(matches)[1] if matches else None


def previous_line(name):
    if name is None:
        return ""
    if not re.fullmatch(_NAME, name):
        raise ValueError(name)
    return f"<!-- previous: {name} -->\n"


def read_previous(path):
    with Path(path).open(encoding="utf-8", errors="replace") as stream:
        match = _PREVIOUS.fullmatch(stream.readline().removesuffix("\n"))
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
    records, entries = [previous_line(previous)], []
    for order, message in enumerate(items):
        record_id = chat_record.ensure_record_id(message.get("id", ""))
        record, entry = chat_record.encode(message, record_id, log.parent.name,
                                           order=message.get("_order", order))
        records.append(record)
        entries.append(chat_meta.entry_line(entry))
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


def _proposal_closed(proposal):
    question = proposal.get("task_question") or {}
    stopped = (question.get("kind") == "stopped" and question.get("approval_id") == proposal.get("approval_id")
               and (proposal.get("plan_lifecycle") or {}).get("state") == "question")
    lifecycle_state = (proposal.get("plan_lifecycle") or {}).get("state")
    status = proposal.get("status")
    return (lifecycle_state in plan_lifecycle.CLOSED
            or status in ("rejected", "superseded")
            or (status == "cancelled" and not stopped))


def _request_message_ids(request, msg_by_id):
    ids = set()
    for key in ("user_message_id", "task_report_id"):
        if request.get(key) in msg_by_id:
            ids.add(request[key])
    for mid in request.get("user_message_ids") or ():
        if mid in msg_by_id:
            ids.add(mid)
    answer_id = (request.get("task_answer") or {}).get("message_id")
    if answer_id in msg_by_id:
        ids.add(answer_id)
    return ids


def _message_proposal_ids(message):
    return [pid for pid in (
        message.get("proposal_id"),
        (message.get("plan_result") or {}).get("proposal_id"),
        (message.get("implementation_control") or {}).get("proposal_id"),
    ) if isinstance(pid, str) and pid]


def _plan_room_split(state, room, folder):
    room_id = room["id"]
    room_messages = [(idx, m) for idx, m in enumerate(all_messages(state)) if m.get("room_id") == room_id]
    if not room_messages:
        return None
    archived_room = bool(room.get("archived"))
    log = folder / "chat.md"
    if not archived_room:
        size = log.stat().st_size if log.is_file() else 0
        if len(room_messages) < SPLIT_MESSAGE_LIMIT and size < SPLIT_FILE_BYTES:
            return None
        keep_window = {m["id"] for _, m in room_messages[-KEEP_MESSAGE_COUNT:]}
    else:
        keep_window = set()

    room_proposals = [p for p in all_proposals(state) if p.get("room_id") == room_id]
    room_runs = [r for r in all_runs(state) if r.get("room_id") == room_id]
    room_requests = [r for r in all_requests(state) if r.get("room_id") == room_id]
    msg_by_id = {m["id"]: m for _, m in room_messages}
    prop_by_id = {p["id"]: p for p in room_proposals}
    run_by_id = {r["id"]: r for r in room_runs}
    req_by_id = {r["id"]: r for r in room_requests}

    locks = all_locks(state)
    locked_proposals = {lk.get("proposal_id") for lk in locks if lk.get("proposal_id")}
    locked_runs = {lk.get("run_id") for lk in locks if lk.get("run_id")}

    bundle_msgs = {pid: set() for pid in prop_by_id}
    bundle_runs = {pid: set() for pid in prop_by_id}
    bundle_reqs = {pid: set() for pid in prop_by_id}

    for pid, prop in prop_by_id.items():
        for mid in (prop.get("source_message_id"),
                    (prop.get("task_question") or {}).get("message_id"),
                    (prop.get("plan_lifecycle") or {}).get("accepted_message_id")):
            if mid in msg_by_id:
                bundle_msgs[pid].add(mid)
        for step in (prop.get("plan_progress") or {}).get("steps", {}).values():
            if isinstance(step, dict) and step.get("review_message_id") in msg_by_id:
                bundle_msgs[pid].add(step["review_message_id"])
        if prop.get("run_id") in run_by_id:
            bundle_runs[pid].add(prop["run_id"])
    for mid, msg in msg_by_id.items():
        for pid in _message_proposal_ids(msg):
            if pid in prop_by_id:
                bundle_msgs[pid].add(mid)
    for run in room_runs:
        if run.get("proposal_id") in prop_by_id:
            bundle_runs[run["proposal_id"]].add(run["id"])
    for req in room_requests:
        if req.get("proposal_id") in prop_by_id:
            pid = req["proposal_id"]
            bundle_reqs[pid].add(req["id"])
            if req.get("run_id") in run_by_id:
                bundle_runs[pid].add(req["run_id"])

    for pid in prop_by_id:
        while True:
            before = (len(bundle_msgs[pid]), len(bundle_runs[pid]), len(bundle_reqs[pid]))
            for req in room_requests:
                if req.get("run_id") in bundle_runs[pid] or req.get("task_report_id") in bundle_msgs[pid]:
                    bundle_reqs[pid].add(req["id"])
                    if req.get("run_id") in run_by_id:
                        bundle_runs[pid].add(req["run_id"])
            for req_id in bundle_reqs[pid]:
                bundle_msgs[pid].update(_request_message_ids(req_by_id[req_id], msg_by_id))
            for mid, msg in msg_by_id.items():
                if (msg.get("run_id") in bundle_runs[pid]
                        or msg.get("request_id") in bundle_reqs[pid]
                        or msg.get("task_report_id") in bundle_msgs[pid]
                        or any(d.get("run_id") in bundle_runs[pid]
                               or d.get("request_id") in bundle_reqs[pid]
                               or d.get("reply_request_id") in bundle_reqs[pid]
                               for d in chat_record.deliveries(msg))):
                    bundle_msgs[pid].add(mid)
            if (len(bundle_msgs[pid]), len(bundle_runs[pid]), len(bundle_reqs[pid])) == before:
                break

    kept_proposals = set()
    for pid, prop in prop_by_id.items():
        is_open = (not _proposal_closed(prop)
                   or pid in locked_proposals
                   or bool(bundle_runs[pid] & locked_runs)
                   or any(run_by_id[rid].get("status") in request_states.ACTIVE for rid in bundle_runs[pid])
                   or any(req_by_id[rid].get("status") in request_states.ACTIVE for rid in bundle_reqs[pid]))
        if is_open or bool(bundle_msgs[pid] & keep_window):
            kept_proposals.add(pid)

    kept_runs = {
        run["id"] for run in room_runs
        if run.get("status") in request_states.ACTIVE
        or run["id"] in locked_runs
        or (run.get("kind") != "task" and run.get("status") in request_states.ROOM_RESUMABLE
            and run.get("turn", 0) < run.get("max_turns", 0))
    }
    kept_reqs = {
        req["id"] for req in room_requests
        if req.get("status") in request_states.ACTIVE
        or (req.get("process_owner")
            and (req["process_owner"].get("cleanup_status") not in ("exited", "reaped")
                 or req.get("kind") == "task"
                 and (req["process_owner"].get("scope_evidence") or {}).get("active_processes") != 0))
    }
    kept_msgs = set(keep_window)

    while True:
        before = (len(kept_proposals), len(kept_runs), len(kept_reqs), len(kept_msgs))
        for pid in list(kept_proposals):
            kept_msgs |= bundle_msgs[pid]
            kept_runs |= bundle_runs[pid]
            kept_reqs |= bundle_reqs[pid]
            for step in (prop_by_id[pid].get("plan_progress") or {}).get("steps", {}).values():
                parent = (step.get("inherited_from") or {}).get("proposal_id") if isinstance(step, dict) else None
                if parent in prop_by_id:
                    kept_proposals.add(parent)
        for req_id in list(kept_reqs):
            req = req_by_id[req_id]
            if req.get("run_id") in run_by_id:
                kept_runs.add(req["run_id"])
            if req.get("proposal_id") in prop_by_id:
                kept_proposals.add(req["proposal_id"])
            kept_msgs |= _request_message_ids(req, msg_by_id)
        for run_id in list(kept_runs):
            run = run_by_id[run_id]
            if run.get("proposal_id") in prop_by_id:
                kept_proposals.add(run["proposal_id"])
            for req in room_requests:
                if req.get("run_id") == run_id:
                    kept_reqs.add(req["id"])
            for mid, msg in msg_by_id.items():
                if msg.get("run_id") == run_id or any(d.get("run_id") == run_id for d in chat_record.deliveries(msg)):
                    kept_msgs.add(mid)
        for mid in list(kept_msgs):
            msg = msg_by_id[mid]
            for pid in _message_proposal_ids(msg):
                if pid in prop_by_id:
                    kept_proposals.add(pid)
            if msg.get("run_id") in run_by_id:
                kept_runs.add(msg["run_id"])
            if msg.get("request_id") in req_by_id:
                kept_reqs.add(msg["request_id"])
            for d in chat_record.deliveries(msg):
                if d.get("run_id") in run_by_id:
                    kept_runs.add(d["run_id"])
                for key in ("request_id", "reply_request_id"):
                    if d.get(key) in req_by_id:
                        kept_reqs.add(d[key])
            if msg.get("task_report_id") in msg_by_id:
                kept_msgs.add(msg["task_report_id"])
        for mid, msg in msg_by_id.items():
            if msg.get("task_report_id") in kept_msgs:
                kept_msgs.add(mid)
        if (len(kept_proposals), len(kept_runs), len(kept_reqs), len(kept_msgs)) == before:
            break

    archived_msgs = [m for _, m in room_messages if m["id"] not in kept_msgs]
    if not archived_msgs:
        return None
    kept_pairs = [(idx, m) for idx, m in room_messages if m["id"] in kept_msgs]
    archived_proposals = [p for p in room_proposals if p["id"] not in kept_proposals]
    archived_runs = [r for r in room_runs if r["id"] not in kept_runs]
    archived_reqs = [r for r in room_requests if r["id"] not in kept_reqs]
    return dict(
        room_id=room_id,
        archived_msgs=archived_msgs,
        kept_pairs=kept_pairs,
        archived_proposals=archived_proposals,
        archived_runs=archived_runs,
        archived_reqs=archived_reqs,
        archived_msg_ids={m["id"] for m in archived_msgs},
        archived_proposal_ids={p["id"] for p in archived_proposals},
        archived_run_ids={r["id"] for r in archived_runs},
        archived_req_ids={r["id"] for r in archived_reqs},
    )


def _room_tx_info(folder, project_tx):
    record, room_tx, pending = room_state_files.room_record(folder, project_tx, False)
    log = folder / "chat.md"
    _, info = chat_storage.read_chat(log, None if pending else room_tx)
    commits, incomplete = info if info else (set(), None)
    setting = room_state_files.json_object(folder / "setting.json",
                                           server_text(None, "storage_room_setting_label")) or {}
    storage = setting.get("_storage") if isinstance(setting.get("_storage"), dict) else {}
    setting_tx = storage.get("transaction")
    room_committed = (not pending) and (room_tx is None or room_tx in commits)
    setting_committed = setting_tx is None or setting_tx in commits
    can_clear_previous = (not pending) and isinstance(room_tx, str) and bool(room_tx) and room_tx in commits
    clean = room_committed and setting_committed and incomplete is None
    return dict(
        record=record,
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
    if not changed:
        return False
    if clear_previous:
        updated.pop("previous", None)
    fileio.atomic_json(state_file, updated)
    return True


def _rewrite_active_room(folder, kept_pairs, *, previous_archive, removed_msg_ids,
                         removed_proposal_ids, removed_run_ids, removed_req_ids, project_tx=None):
    tx_info = _room_tx_info(folder, project_tx)
    commits = tx_info["commits"]
    records, entries = [previous_line(previous_archive)], []
    for order, message in kept_pairs:
        record_id = chat_record.ensure_record_id(message.get("id", ""))
        record, entry = chat_record.encode(message, record_id, folder.name, order=order)
        records.append(record)
        entries.append(chat_meta.entry_line(entry))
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


def _create_backup_root(base):
    folder = backup_dir(base)
    if any(is_link(part) for part in (folder.parent, folder)):
        raise ValueError(server_text(None, "storage_backup_link"))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    target = folder / f"v{SCHEMA_VERSION}-{stamp}-{uuid.uuid4().hex[:8]}"
    target.mkdir(parents=True)
    return target


def _backup_room_files(backup_root, folder):
    target = backup_root / folder.name
    target.mkdir(parents=True, exist_ok=True)
    for name in ("chat.md", chat_meta.NAME, "state.json"):
        src = folder / name
        if src.is_file():
            shutil.copyfile(src, target / name)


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
                removed_prop_ids = {p["id"] for p in archived_records.get("proposals", [])
                                    if isinstance(p, dict) and p.get("id")}
                removed_run_ids = {r["id"] for r in archived_records.get("runs", [])
                                   if isinstance(r, dict) and r.get("id")}
                removed_req_ids = {r["id"] for r in archived_records.get("requests", [])
                                   if isinstance(r, dict) and r.get("id")}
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
            removed_prop_ids = {p["id"] for p in archived_records.get("proposals", [])
                                if isinstance(p, dict) and p.get("id")}
            removed_run_ids = {r["id"] for r in archived_records.get("runs", [])
                               if isinstance(r, dict) and r.get("id")}
            removed_req_ids = {r["id"] for r in archived_records.get("requests", [])
                               if isinstance(r, dict) and r.get("id")}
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
    return recovered


def split_rooms(path, state, root, *, records=None):
    base = Path(path).parent
    if not Path(path).is_file():
        return False
    try:
        project_file = load_json(path)
    except (OSError, ValueError):
        return False
    project_tx = project_file.get("storage_commit") if isinstance(project_file, dict) else None
    single_room = len(all_rooms(state)) == 1
    backup_root = None
    split_any = False
    for room in all_rooms(state):
        room_id = room["id"]
        try:
            folder = room_state_files.room_dir(base, room_id)
        except ValueError:
            continue
        plan = _plan_room_split(state, room, folder)
        if plan is None:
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
                backup_root = _create_backup_root(base)
            _backup_room_files(backup_root, folder)
            log = folder / "chat.md"
            previous = read_previous(log) if log.is_file() else None
            archive_name = next_name(folder)
            archived_work = dict(
                messages=deepcopy(plan["archived_msgs"]),
                runs=plan["archived_runs"],
                requests=plan["archived_reqs"],
                proposals=[],
            )
            chat_storage.archive_calls(archived_work, {room_id})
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
                                 project_tx=project_tx)
        except (OSError, ValueError) as exc:
            if records is not None:
                records.error("chat_archive_split", f"room={room_id} {exc}")
            continue
        split_any = True
    return split_any
