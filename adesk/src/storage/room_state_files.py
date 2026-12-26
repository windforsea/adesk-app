from ..conversation import request_states
from ..texts import server_text
from copy import deepcopy
import json
from pathlib import Path
import re

from ..conversation.basics import all_requests, all_runs
from ..fileio import atomic_text, is_link, load_json, remove_file
from ..plan.proposals_state import all_proposals
from ..project.rooms_state import all_rooms
from ..task.locks_state import all_locks
from .store_validation import LEGACY_SCHEMA_VERSION, ROOM_FILE_VERSIONS


RECORD_NAMES = ("runs", "requests", "proposals")
RECORD_KEYS = ("runs", "requests", "proposals", "run_order", "request_order", "proposal_order")
MESSAGE_STATES = "message_states"
REVISION_FILE = "revision.json"
REMOVED_PROPOSAL_FIELDS = {"path_check", "evidence"}
PLAN_SUMMARY_FIELDS = ("id", "room_id", "plan_path", "status", "retain_plan_file", "created_at", "updated_at",
                       "approval_id", "run_id", "agent_id")


def room_dir(base, room_id):
    if not isinstance(room_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", room_id):
        raise ValueError(server_text(None, "storage_room_id_path_invalid"))
    path = Path(base) / room_id
    if any(is_link(p) for p in (path, path.parent, path.parent.parent, path / "chat.md",
                                path / "chat.meta.jsonl", path / "setting.json", path / "state.json")):
        raise ValueError(server_text(None, "storage_room_path_link"))
    return path


def json_object(path, label):
    try:
        value = load_json(path)
    except FileNotFoundError:
        return None
    if not isinstance(value, dict):
        raise ValueError(server_text(None, "storage_label_object", label=label))
    return value


def room_ids(value, base):
    if value.get("schema_version") == LEGACY_SCHEMA_VERSION:
        return [setting.parent.name for setting in sorted(Path(base).glob("*/setting.json"))]
    ids = value.get("room_order")
    if not isinstance(ids, list) or any(not isinstance(rid, str) for rid in ids) or len(set(ids)) != len(ids):
        raise ValueError(server_text(None, "storage_room_order_invalid"))
    return ids


def room_record(folder, project_tx, legacy):
    if legacy:
        return {}, project_tx, False
    record = json_object(folder / "state.json", server_text(None, "storage_room_state_label")) or {}
    if "previous" in record and not isinstance(record["previous"], dict):
        raise ValueError(server_text(None, "storage_room_previous_invalid"))
    transaction = record.get("storage_commit")
    return record, transaction, "previous" in record and transaction != project_tx


def collect(target, record, room_index):
    for name in RECORD_NAMES:
        items = record.get(name, [])
        orders = record.get(name[:-1] + "_order", [])
        if not isinstance(items, list) or not isinstance(orders, list):
            raise ValueError(server_text(None, "storage_room_records_array", name=name))
        for position, item in enumerate(items):
            order = orders[position] if position < len(orders) and type(orders[position]) is int else position
            target[name].append((order, room_index, position, item))


def merge(state, collected, revision, seen, root):
    for name in RECORD_NAMES:
        state[name] = [entry[3] for entry in sorted(collected[name], key=lambda entry: entry[:3])]
    for proposal in all_proposals(state):
        if isinstance(proposal, dict) and proposal.get("project_root") == ".":
            proposal["project_root"] = root
    if type(state.get("revision")) is int and seen <= state["revision"] < revision:
        state["revision"] = revision


def record_revision(record, key="revision"):
    revision = record.get(key, 0)
    return revision if type(revision) is int else 0


def _live(state):
    needed = {lock.get("run_id") for lock in all_locks(state)}
    needed.update(p.get("run_id") for p in all_proposals(state) if p.get("status") in ("running", "interrupted", "question")
                  or (p.get("task_question") or {}).get("state") in ("waiting", "paused"))
    needed.update(r["id"] for r in all_runs(state) if r.get("kind") != "task"
                  and r.get("status") in request_states.ROOM_RESUMABLE and r.get("turn", 0) < r.get("max_turns", 0))
    needed.update(r.get("run_id") for r in all_requests(state) if r.get("process_owner")
                  and (r["process_owner"].get("cleanup_status") not in ("exited", "reaped")
                       or r.get("kind") == "task" and (r["process_owner"].get("scope_evidence") or {}).get("active_processes") != 0))
    runs = [r for r in all_runs(state) if r.get("status") not in request_states.ROOM_PRUNABLE or r["id"] in needed]
    live = {r["id"] for r in runs}
    return runs, [r for r in all_requests(state) if r.get("run_id") in live]


def stored_proposal(proposal):
    item = {key: value for key, value in proposal.items() if key not in REMOVED_PROPOSAL_FIELDS}
    if "project_root" in item:
        item["project_root"] = "."
    return item


def room_records(state):
    records = {room["id"]: {key: [] for key in RECORD_KEYS} for room in all_rooms(state)}
    proposals = [stored_proposal(p) for p in all_proposals(state)]
    for name, items in zip(RECORD_NAMES, (*_live(state), proposals)):
        for order, item in enumerate(items):
            record = records.get(item.get("room_id"))
            if record is None:
                raise ValueError(server_text(None, "storage_room_link_invalid", name=name))
            record[name].append(item)
            record[name[:-1] + "_order"].append(order)
    return records


def plan_summary(proposal):
    summary = {key: deepcopy(proposal[key]) for key in PLAN_SUMMARY_FIELDS if key in proposal}
    progress = proposal.get("plan_progress")
    if isinstance(progress, dict):
        steps = progress.get("steps") if isinstance(progress.get("steps"), dict) else {}
        summary["steps"] = dict(execution=progress.get("execution"), target_step=progress.get("target_step"),
                                states={key: step.get("state") if isinstance(step, dict) else None
                                        for key, step in steps.items()})
    question = proposal.get("task_question")
    if isinstance(question, dict):
        summary["question"] = {key: deepcopy(question[key]) for key in ("state", "request_id") if key in question}
    lifecycle = proposal.get("plan_lifecycle")
    if isinstance(lifecycle, dict):
        summary["lifecycle"] = lifecycle.get("state")
    return summary


def plan_summaries(state):
    return [plan_summary(p) for p in all_proposals(state) if isinstance(p, dict)]


def revision_path(base):
    path = Path(base) / REVISION_FILE
    if any(is_link(p) for p in (path, path.parent)):
        raise ValueError(server_text(None, "storage_room_path_link"))
    return path


def write_revision_marker(base, *, revision, project_revision, project_commit, room_id=None):
    marker = dict(
        version=2,
        revision=revision,
        project_revision=project_revision,
        project_commit=project_commit,
        room_id=room_id,
    )
    if room_id is not None:
        stat = (room_dir(base, room_id) / "state.json").stat()
        marker["room_mtime_ns"] = stat.st_mtime_ns
        marker["room_size"] = stat.st_size
    atomic_text(revision_path(base), json.dumps(marker, ensure_ascii=False))


def clear_revision_marker(base):
    try:
        remove_file(revision_path(base))
    except (FileNotFoundError, ValueError):
        pass


def _cached_disk_revision(value, base):
    try:
        marker = json_object(revision_path(base), REVISION_FILE)
    except (OSError, ValueError):
        return None
    if not isinstance(marker, dict) or marker.get("version") != 2:
        return None
    revision = marker.get("revision")
    project_revision = marker.get("project_revision")
    if type(revision) is not int or type(project_revision) is not int:
        return None
    if project_revision != value.get("revision") or revision < project_revision:
        return None
    if marker.get("project_commit") != value.get("storage_commit"):
        return None
    rid = marker.get("room_id")
    if rid is None:
        return revision if revision == project_revision else None
    if not isinstance(rid, str):
        return None
    try:
        if rid not in room_ids(value, base):
            return None
        stat = (room_dir(base, rid) / "state.json").stat()
    except (OSError, ValueError):
        return None
    if stat.st_mtime_ns != marker.get("room_mtime_ns") or stat.st_size != marker.get("room_size"):
        return None
    return revision


def discard_stale_marker(value, base, revision):
    if _cached_disk_revision(value, base) != revision:
        clear_revision_marker(base)


def disk_revision(value, base):
    revision = value.get("revision")
    if value.get("schema_version") not in ROOM_FILE_VERSIONS or type(revision) is not int:
        return revision
    cached = _cached_disk_revision(value, base)
    if cached is not None:
        return cached
    project = revision
    seen = 0
    for rid in room_ids(value, base):
        record, _, pending = room_record(room_dir(base, rid), value.get("storage_commit"), False)
        record = record["previous"] if pending else record
        revision = max(revision, record_revision(record))
        seen = max(seen, record_revision(record, "project_seen"))
    return project if seen > project else revision
