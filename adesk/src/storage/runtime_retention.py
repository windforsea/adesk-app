# -*- coding: utf-8 -*-
from __future__ import annotations

from ..conversation import request_states
from ..texts import server_text
import shutil
import os
import stat
import time
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .. import fileio
from ..conversation.basics import all_requests
from ..plan.proposals_state import all_proposals

REQUEST_INNER_DIRS = {"temporary", "verification", "delegations", "delegation_batches", "task_output"}
SECONDS_PER_DAY = 86400
MIN_RETENTION_SECONDS = 20 * 60
BACKUP_FOLDER = "backups"
BACKUP_STAMP_FORMAT = "%Y%m%dT%H%M%S%fZ"
SPLIT_PROGRESS = "split-progress.json"
BACKUP_NAME = re.compile(r"(?:v\d+-|reset-|deleted-|state\.(?:damaged|older)-)(\d{8}T\d{12}Z)")
FOLDER_BACKUP = re.compile(r"(?:v\d+|reset|deleted)-")
STATE_BACKUPS = ("state.damaged-*.bak.json", "state.older-*.bak.json")


def backup_dir(chat_dir) -> Path:
    return Path(chat_dir) / "runtime" / BACKUP_FOLDER


def backup_stamp() -> str:
    return datetime.now(timezone.utc).strftime(BACKUP_STAMP_FORMAT)


def ensure_backup_dir(chat_dir) -> Path:
    folder = backup_dir(chat_dir)
    if any(fileio.is_link(part) for part in (folder.parent, folder)):
        raise ValueError(server_text(None, "storage_backup_link"))
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def new_backup_folder(base, version) -> Path:
    folder = ensure_backup_dir(base)
    target = folder / f"v{version}-{backup_stamp()}-{uuid.uuid4().hex[:8]}"
    target.mkdir()
    return target


def _is_link_entry(entry) -> bool:
    return entry.is_symlink() or bool(getattr(entry, "is_junction", None) and entry.is_junction())


def contains_link(path: Path) -> bool:
    try:
        pending = [path]
        while pending:
            folder = pending.pop()
            if fileio.is_link(folder):
                return True
            with os.scandir(folder) as entries:
                for entry in entries:
                    if _is_link_entry(entry):
                        return True
                    if entry.is_dir(follow_symlinks=False):
                        pending.append(Path(entry.path))
        return False
    except OSError:
        return True


def _remove_readonly(function, path, _error):
    if not fileio.is_link(path):
        os.chmod(path, stat.S_IWRITE)
    function(path)


def _extended_path(path) -> str:
    text = os.path.abspath(path)
    if os.name != "nt" or text.startswith("\\\\?\\"):
        return text
    return "\\\\?\\UNC" + text[1:] if text.startswith("\\\\") else "\\\\?\\" + text


def remove_tree(folder: Path) -> None:
    if fileio.is_link(folder):
        os.unlink(folder)
        return
    target = _extended_path(folder)
    pending = [target]
    while pending:
        with os.scandir(pending.pop()) as entries:
            children = list(entries)
        for entry in children:
            if _is_link_entry(entry):
                os.unlink(entry.path)
            elif entry.is_dir(follow_symlinks=False):
                pending.append(entry.path)
    shutil.rmtree(target, onexc=_remove_readonly)


def validate_retention_days(days: object) -> int:
    if type(days) is not int or days < 0:
        raise ValueError(server_text(None, "settings_retention_days"))
    return days


def retention_expired(value, days: int, now: float) -> bool:
    try:
        moment = datetime.fromisoformat(value or "")
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return days == 0 or moment.timestamp() < now - days * SECONDS_PER_DAY
    except (ValueError, TypeError, OverflowError, OSError):
        return False


def _active_requests(state: dict | list | None) -> tuple[set[str], set[Path], set[str]]:
    requests = all_requests(state) if isinstance(state, dict) else (state if isinstance(state, list) else [])
    active_ids: set[str] = set()
    active_paths: set[Path] = set()
    known_ids: set[str] = set()
    for req in requests:
        if not isinstance(req, dict):
            continue
        req_id = req.get("id")
        if isinstance(req_id, str) and req_id:
            known_ids.add(req_id)
        if req.get("status") not in request_states.ACTIVE:
            continue
        if isinstance(req_id, str) and req_id:
            active_ids.add(req_id)
        runtime_dir = req.get("runtime_dir")
        if isinstance(runtime_dir, str) and runtime_dir.strip():
            try:
                active_paths.add(Path(runtime_dir).resolve())
            except OSError:
                pass
    return active_ids, active_paths, known_ids


def _candidate_request_dirs(runtime_root: Path, known_ids: set[str]) -> list[tuple[Path, Path | None]]:
    candidates: list[tuple[Path, Path | None]] = []
    try:
        entries = sorted(runtime_root.iterdir())
    except OSError:
        return candidates
    for entry in entries:
        try:
            if entry.name in ("plans", BACKUP_FOLDER):
                continue
            if fileio.is_link(entry):
                candidates.append((entry, None))
                continue
            if not entry.is_dir():
                continue
            if entry.name in known_ids:
                candidates.append((entry, None))
                continue
            children = sorted(entry.iterdir())
        except OSError:
            continue
        if not children:
            candidates.append((entry, None))
            continue
        has_file_or_inner = False
        subdirs: list[Path] = []
        for child in children:
            try:
                if child.name in REQUEST_INNER_DIRS or not fileio.is_link(child) and not child.is_dir():
                    has_file_or_inner = True
                    break
                subdirs.append(child)
            except OSError:
                continue
        if has_file_or_inner:
            candidates.append((entry, None))
        else:
            for sub in subdirs:
                candidates.append((sub, entry))
    return candidates


def _matching_request_dirs(
    runtime_root: Path, request_ids: set[str], known_ids: set[str],
) -> list[tuple[Path, Path | None]]:
    target_ids = sorted(
        rid for rid in request_ids
        if isinstance(rid, str) and rid and rid not in (".", "..", "plans", BACKUP_FOLDER)
        and "/" not in rid and "\\" not in rid and ":" not in rid
    )
    if not target_ids:
        return []
    candidates: list[tuple[Path, Path | None]] = []
    try:
        entries = sorted(runtime_root.iterdir())
    except OSError:
        return candidates
    for entry in entries:
        try:
            if entry.name in ("plans", BACKUP_FOLDER):
                continue
            if entry.name in target_ids:
                if fileio.is_link(entry) or entry.is_dir():
                    candidates.append((entry, None))
                continue
            if entry.name in known_ids or fileio.is_link(entry) or not entry.is_dir():
                continue
            for rid in target_ids:
                child = entry / rid
                if os.path.lexists(child) and (fileio.is_link(child) or child.is_dir()):
                    candidates.append((child, entry))
        except OSError:
            continue
    return candidates


def _cleanup_plans(runtime_root, state, days, current_time):
    from ..plan import lifecycle as plan_lifecycle

    plans = runtime_root / "plans"
    removed = []
    if fileio.is_link(plans) or not plans.is_dir():
        return removed
    state = state if isinstance(state, dict) else {"requests": state or []}
    active = {r.get("proposal_id") for r in all_requests(state)
              if isinstance(r, dict) and r.get("status") in request_states.ACTIVE}
    closed = {p.get("id"): p["plan_lifecycle"] for p in all_proposals(state)
              if isinstance(p, dict) and (p.get("plan_lifecycle") or {}).get("state") in plan_lifecycle.CLOSED}
    cutoff = current_time - max(days, 1) * SECONDS_PER_DAY
    try:
        folders = list(plans.iterdir())
    except OSError:
        return removed
    for folder in folders:
        try:
            if (not re.fullmatch(r"[0-9a-f]{32}", folder.name) or folder.name in active
                    or fileio.is_link(folder) or not folder.is_dir()):
                continue
            modified = folder.stat().st_mtime
            if folder.name in closed:
                try:
                    closed_at = datetime.fromisoformat(closed[folder.name].get("at")).timestamp()
                except (TypeError, ValueError, OverflowError, OSError):
                    closed_at = modified
                if max(modified, closed_at) >= current_time - max(days * SECONDS_PER_DAY, MIN_RETENTION_SECONDS):
                    continue
            elif modified >= cutoff:
                continue
            remove_tree(folder)
            removed.append(folder)
        except OSError:
            continue
    return removed


def _backup_time(entry):
    match = BACKUP_NAME.match(entry.name)
    try:
        return datetime.strptime(match[1], BACKUP_STAMP_FORMAT).replace(tzinfo=timezone.utc).timestamp()
    except (TypeError, ValueError, OverflowError):
        return entry.stat().st_mtime


def _cleanup_backups(root, chat_dir, days, current_time):
    removed = []
    try:
        if (any(fileio.is_link(part) for part in (chat_dir.parent, chat_dir)) or not chat_dir.is_dir()
                or not chat_dir.resolve().is_relative_to(root.resolve())):
            return removed
        folder = backup_dir(chat_dir)
        entries = [entry for pattern in STATE_BACKUPS for entry in chat_dir.glob(pattern)]
        if not any(fileio.is_link(part) for part in (folder.parent, folder)) and folder.is_dir():
            entries += [entry for pattern in ("v*-*", "reset-*", "deleted-*") for entry in folder.glob(pattern) if FOLDER_BACKUP.match(entry.name)]
            entries += [entry for pattern in STATE_BACKUPS for entry in folder.glob(pattern)]
    except OSError:
        return removed
    cutoff = current_time - max(days * SECONDS_PER_DAY, MIN_RETENTION_SECONDS)
    marker = folder / SPLIT_PROGRESS
    pending = None
    if not any(fileio.is_link(part) for part in (folder.parent, folder, marker)) and marker.is_file():
        pending = fileio.read_json(marker)
        if not isinstance(pending, dict):
            pending = {}
    for entry in entries:
        try:
            if fileio.is_link(entry) or _backup_time(entry) >= cutoff:
                continue
            if FOLDER_BACKUP.match(entry.name):
                if not entry.is_dir():
                    continue
                if entry.name.startswith("v") and pending is not None:
                    if not pending.get("backup") or entry.name == pending["backup"]:
                        continue
                remove_tree(entry)
            elif entry.is_file():
                os.chmod(entry, stat.S_IWRITE)
                entry.unlink()
            else:
                continue
            removed.append(entry)
        except OSError:
            continue
    return removed


def cleanup_runtime(
    project_root: str | Path,
    state: dict | list | None = None,
    *,
    retention_days: int = 14,
    now: float | None = None,
    request_ids: set[str] | None = None,
) -> list[Path]:
    days = validate_retention_days(retention_days)
    if not project_root:
        return []
    if request_ids is not None and not request_ids:
        return []
    root = Path(project_root)
    runtime_root = root / "adk" / "chat" / "runtime"
    current_time = time.time() if now is None else float(now)
    backups = _cleanup_backups(root, runtime_root.parent, days, current_time) if request_ids is None else []
    try:
        if any(fileio.is_link(part) for part in (runtime_root.parent.parent, runtime_root.parent, runtime_root)) or not runtime_root.is_dir():
            return backups
        resolved_root = root.resolve()
        resolved_runtime = runtime_root.resolve()
        if not resolved_runtime.is_relative_to(resolved_root):
            return backups
    except OSError:
        return backups

    active_ids, active_paths, known_ids = _active_requests(state)
    if request_ids is not None:
        known_ids.update(request_ids)
    max_age = max(days * SECONDS_PER_DAY, MIN_RETENTION_SECONDS if request_ids is None else 0)
    cutoff = current_time - max_age
    removed: list[Path] = []
    groups: set[Path] = set()

    candidates = (
        _candidate_request_dirs(runtime_root, known_ids)
        if request_ids is None
        else _matching_request_dirs(runtime_root, request_ids, known_ids)
    )
    for folder, group in candidates:
        try:
            if request_ids is not None and folder.name not in request_ids:
                continue
            if max_age and folder.lstat().st_mtime >= cutoff:
                continue
            link = fileio.is_link(folder)
            resolved_folder = Path(os.path.realpath(folder))
            if not link and not resolved_folder.is_relative_to(resolved_runtime):
                continue
            if folder.name in active_ids or resolved_folder in active_paths:
                continue
            if link and any(path.is_relative_to(resolved_folder) for path in active_paths):
                continue
            if fileio.is_link(runtime_root) or (group is not None and fileio.is_link(group)):
                continue
            if link and not folder.parent.resolve().is_relative_to(resolved_runtime):
                continue
            remove_tree(folder)
            removed.append(folder)
            if group is not None:
                groups.add(group)
        except OSError:
            continue

    for group in sorted(groups):
        try:
            if (not fileio.is_link(group) and group.resolve().parent == resolved_runtime
                    and group.is_dir() and not any(group.iterdir())):
                group.rmdir()
        except OSError:
            continue
    if request_ids is None:
        try:
            if not fileio.is_link(runtime_root) and runtime_root.resolve() == resolved_runtime:
                removed.extend(_cleanup_plans(runtime_root, state, days, current_time))
        except OSError:
            pass
    return removed + backups


def cleanup_request_runtime(project_root, request_ids, state=None) -> list[Path]:
    return cleanup_runtime(project_root, state, retention_days=0, request_ids=set(request_ids))
