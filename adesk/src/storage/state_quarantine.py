from ..texts import server_text
from contextlib import contextmanager
from copy import deepcopy
import json
import os
from pathlib import Path
import uuid

from ..fileio import is_link
from ..plan.proposals_state import all_proposals
from ..project.rooms_state import active_room_id, all_rooms, set_active_room_id
from ..task.locks_state import all_locks, set_locks
from .project_storage import portable_state
from .runtime_retention import backup_dir, backup_stamp, contains_link, ensure_backup_dir
from . import runtime_paths, store_validation
from .store_validation import COLLECTIONS
from .. import fileio


VALIDATION_ERRORS = (ValueError, TypeError, KeyError, AttributeError)
ROOM_RECORDS = ("messages", "proposals", "runs", "requests")


def _valid(state, root):
    try:
        store_validation.validate_state(state, root)
    except VALIDATION_ERRORS:
        return False
    return True


def _without(state, room_ids=(), *, orphans=False):
    candidate = deepcopy({key: value for key, value in state.items() if key not in COLLECTIONS})
    removed = {name: [] for name in COLLECTIONS}
    known = tuple(r["id"] for r in all_rooms(state))
    for name in ("rooms", *ROOM_RECORDS):
        def discard(item):
            rid = item.get("id") if name == "rooms" else item.get("room_id")
            return rid in room_ids or (orphans and name != "rooms" and rid not in known)
        removed[name] = [item for item in state[name] if discard(item)]
        candidate[name] = [item for item in state[name] if not discard(item)]
    proposal_ids = tuple(p.get("id") for p in removed["proposals"])
    remaining_ids = tuple(p.get("id") for p in all_proposals(candidate))
    removed["locks"] = [lock for lock in all_locks(state) if lock.get("proposal_id") in proposal_ids
                        and lock.get("proposal_id") not in remaining_ids]
    set_locks(candidate, [lock for lock in all_locks(state) if lock not in removed["locks"]])
    if active_room_id(candidate) in room_ids:
        set_active_room_id(candidate, next((r["id"] for r in all_rooms(candidate)
                                            if r.get("deleted_at") is None), None))
    return candidate, removed


def isolate(state, root):
    if any(not isinstance(state.get(name), list) or any(not isinstance(i, dict) for i in state[name])
           for name in COLLECTIONS):
        return None
    ids = [r.get("id") for r in all_rooms(state)]
    if any(not isinstance(rid, str) or not rid for rid in ids) or len(set(ids)) != len(ids):
        return None
    try:
        cleaned, orphans = _without(state, orphans=True)
        if _valid(cleaned, root):
            return cleaned, orphans
        match = None
        for rid in ids:
            candidate, removed = _without(cleaned, (rid,))
            if not _valid(candidate, root):
                continue
            if match is not None:
                return None
            match = candidate, {name: orphans[name] + removed[name] for name in COLLECTIONS}
        return match
    except VALIDATION_ERRORS:
        return None


def damaged_backups(chat_dir):
    pattern = "state.damaged-*.bak.json"
    return [*backup_dir(chat_dir).glob(pattern), *Path(chat_dir).glob(pattern)]


def preserve_original(path, *, original=None):
    if original is None:
        original = path.read_bytes()
    stamp = runtime_paths.reset_stamp(backup_stamp(), uuid.uuid4().hex)
    folder = ensure_backup_dir(path.parent)
    backup = folder / f"state.damaged-{stamp}.bak.json"
    with backup.open("xb") as output:
        output.write(original)
        output.flush()
        os.fsync(output.fileno())
    return stamp, backup


def preserve_rooms(chat_dir, stamp, room_ids=None):
    chat_dir = Path(chat_dir)
    attachments = chat_dir / "attachments"
    moves = []
    for setting in sorted(chat_dir.glob("*/setting.json")):
        folder = setting.parent
        if room_ids is not None and folder.name not in room_ids:
            continue
        if contains_link(folder):
            continue
        moves.append((folder, Path("rooms") / folder.name))
        if is_link(attachments) or not runtime_paths.is_full_id(folder.name):
            continue
        for extra in runtime_paths.attachment_rooms(attachments, folder.name):
            move = extra, Path("attachments") / extra.name
            if extra.is_dir() and not contains_link(extra) and move not in moves:
                moves.append(move)
    if not moves:
        return None
    target = backup_dir(chat_dir) / f"reset-{stamp}"
    if any(is_link(part) for part in (target.parent.parent, target.parent)):
        raise ValueError(server_text(None, "storage_backup_link"))
    try:
        for source, relative in moves:
            destination = target / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            source.rename(destination)
    except OSError:
        restore_rooms(chat_dir, target)
        raise
    return target


def restore_rooms(chat_dir, target):
    if target is None:
        return
    chat_dir = Path(chat_dir)
    for kind, home in (("rooms", chat_dir), ("attachments", chat_dir / "attachments")):
        for folder in sorted((target / kind).glob("*")):
            try:
                folder.rename(home / folder.name)
            except OSError:
                pass


@contextmanager
def preserve_excluded(path, stamp, room_ids):
    target = preserve_rooms(path.parent, stamp, room_ids) if room_ids else None
    try:
        yield
    except BaseException:
        restore_rooms(path.parent, target)
        raise


def save_isolated(path, state, removed, *, expected_state, writer=None):
    folder = path.parent / "quarantine"
    if is_link(folder):
        raise ValueError(server_text(None, "storage_quarantine_link"))
    saved = portable_state(state)
    before = path.stat()
    original = path.read_bytes()
    if json.loads(original.decode("utf-8", errors="replace")) != expected_state:
        raise ValueError(server_text(None, "storage_state_changed_reopen"))

    def check_original():
        current = path.stat()
        if (not os.path.samestat(before, current) or before.st_size != current.st_size
                or before.st_mtime_ns != current.st_mtime_ns):
            raise ValueError(server_text(None, "storage_state_changed_reopen"))

    check_original()
    stamp, backup = preserve_original(path, original=original)
    check_original()
    quarantine = folder / f"{stamp}.json"
    fileio.atomic_json(quarantine, dict(backup_path=str(backup), **removed))
    check_original()
    with preserve_excluded(path, stamp, {room["id"] for room in removed["rooms"]}):
        check_original()
        if writer is None:
            fileio.atomic_json(path, saved)
        else:
            writer(path, state)
    count = len(removed["rooms"])
    message = (server_text(None, "storage_quarantined_rooms", count=count) if count
               else server_text(None, "storage_quarantined_orphans"))
    return dict(token=stamp, message=message, room_count=count,
                backup_path=str(backup), quarantine_path=str(quarantine))
