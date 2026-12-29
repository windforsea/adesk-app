# -*- coding: utf-8 -*-
from __future__ import annotations

from pathlib import Path
from . import lifecycle as plan_lifecycle
from .proposals_state import all_proposals
from ..fileio import is_link, resolve_in_root
from ..project.rooms_state import active_room_id, find_room
from ..storage.store_settings import get_settings
from ..texts import server_text


class PlanListCursorError(ValueError):
    code = "plan_list_cursor_out_of_range"


def validate_plan_path(root: str | Path, relative: str, *, settings=None, folder_names=None) -> Path:
    if not isinstance(relative, str) or not relative.strip():
        raise ValueError(server_text(settings, "plan_relative_path_required"))

    if relative.startswith(("/", "\\")) or (len(relative) > 1 and relative[1] == ":"):
        raise ValueError(server_text(settings, "plan_absolute_path_disallowed"))

    rel_path = Path(relative)
    if rel_path.is_absolute():
        raise ValueError(server_text(settings, "plan_absolute_path_disallowed"))

    if ".." in rel_path.parts:
        raise ValueError(server_text(settings, "plan_parent_path_disallowed"))

    original_root = Path(root).absolute()
    if is_link(original_root):
        raise ValueError(server_text(settings, "plan_root_link_changed"))
    root_path = original_root.resolve()
    target_path = root_path / rel_path

    expected_parent = root_path / "adk" / "plans"
    if target_path.parent != expected_parent or target_path.suffix.lower() != ".md":
        raise ValueError(server_text(settings, "plan_path_outside_plans"))

    try:
        resolve_in_root(
            original_root,
            rel_path,
            link_error=server_text(settings, "plan_path_link_changed"),
            outside_error=server_text(settings, "plan_path_outside_project"),
        )
    except OSError as exc:
        raise ValueError(server_text(settings, "plan_path_check_failed", detail=exc))

    if target_path.exists() and relative != "adk/plans/" + target_path.name:
        raise ValueError(server_text(settings, "plan_path_exact_required"))
    if target_path.exists():
        if folder_names is None:
            folder_names = {item.name for item in target_path.parent.iterdir()}
        if target_path.name not in folder_names:
            raise ValueError(server_text(settings, "plan_path_case_mismatch"))

    return target_path


def extract_file_title(path: Path) -> str:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as stream:
            return extract_text_title(stream.read(2048), path.name)
    except OSError:
        return path.name


def extract_text_title(text, fallback):
    for line in text.replace("\r\n", "\n").replace("\r", "\n")[:2048].splitlines():
        stripped = line.strip()
        if stripped.startswith("<!--") or stripped.startswith("계획 개정:"):
            continue
        if stripped.startswith("#"):
            title = stripped.lstrip("#").strip()
            if title:
                return title[:200]
        elif stripped:
            return stripped[:200]
    return fallback


def extract_proposal_title(proposal):
    return extract_file_title(validate_plan_path(proposal["project_root"], proposal["plan_path"]))


def source_path(proposal):
    return proposal.get("plan_path")


def _completed_for_list(state, proposal):
    return (proposal.get("plan_lifecycle", {}).get("state") == "completed"
            and plan_lifecycle.ended(state, proposal))


def _require_active_room(state):
    active = active_room_id(state)
    room = find_room(state, active)
    if not room or room.get("deleted_at"):
        raise ValueError(server_text(get_settings(state), "plan_room_unavailable"))
    return active


def list_sources(root, state, cursor=None, limit=50, include_closed=False):
    return read_page(*source_page(root, state, cursor, limit, include_closed))


def source_page(root, state, cursor, limit, include_closed):
    if type(include_closed) is not bool or type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError(server_text(get_settings(state), "plan_list_options_invalid"))
    offset = 0 if cursor is None else cursor
    if type(offset) is not int or offset < 0:
        raise ValueError(server_text(get_settings(state), "plan_list_cursor_invalid"))
    active = _require_active_room(state)
    proposals = sorted((p for p in all_proposals(state)
                        if p.get("room_id") == active and not p.get("deleted_at") and p.get("plan_path")),
                       key=lambda p: (p.get("created_at", ""), p["id"]), reverse=True)
    owners = {}
    for proposal in proposals:
        owners.setdefault(proposal["plan_path"], proposal)
    listed = []
    folder_names = set()
    folder = Path(root) / "adk" / "plans"
    if folder.is_dir():
        entries = sorted(folder.iterdir(), key=lambda p: (p.name.lower(), p.name))
        folder_names = {entry.name for entry in entries}
        for entry in entries:
            if entry.suffix.lower() != ".md" or entry.name.endswith(".board.md"):
                continue
            relative = entry.relative_to(root).as_posix()
            owner = owners.get(relative)
            closed = bool(owner and _completed_for_list(state, owner))
            if closed and (owner.get("plan_file") or {}).get("status") == "cleaned":
                owner = None
                closed = False
            if closed and not include_closed:
                continue
            listed.append((entry, relative, owner, closed))
    if offset > len(listed):
        raise PlanListCursorError(server_text(get_settings(state), PlanListCursorError.code))
    rows = [(entry, relative, (owner["id"], owner["status"]) if owner else None, closed)
            for entry, relative, owner, closed in listed[offset:offset + limit]]
    next_cursor = offset + limit if offset + limit < len(listed) else None
    return root, dict(get_settings(state)), folder_names, rows, next_cursor


def read_page(root, settings, folder_names, rows, next_cursor):
    items = [_list_item(root, settings, folder_names, *row) for row in rows]
    return dict(ok=True, items=items, next_cursor=next_cursor)


def _list_item(root, settings, folder_names, entry, relative, owner, closed):
    try:
        path = validate_plan_path(root, relative, settings=settings, folder_names=folder_names)
        title = extract_file_title(path)
    except (ValueError, OSError) as exc:
        return dict(kind="file", path=relative, title=entry.name, error=str(exc))
    source = dict(kind="file", path=relative, title=title)
    item = dict(kind="proposal" if owner else "file", source=source, title=title,
                path=relative, closed=closed)
    if owner:
        item.update(proposal_id=owner[0], status=owner[1])
    return item


def read_source(root, state, source, cursor=None, limit=16000):
    if type(limit) is not int or not 1 <= limit <= 32768:
        raise ValueError(server_text(get_settings(state), "plan_source_limit_invalid"))
    offset = 0 if cursor is None else cursor
    if type(offset) is not int or offset < 0:
        raise ValueError(server_text(get_settings(state), "plan_source_cursor_invalid"))
    if not isinstance(source, dict):
        raise ValueError(server_text(get_settings(state), "plan_source_object_required"))
    source = source.get("source", source)
    if source.get("kind") != "file":
        raise ValueError(server_text(get_settings(state), "plan_source_path_required"))
    _require_active_room(state)
    path = validate_plan_path(root, source.get("path"), settings=get_settings(state))
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise ValueError(server_text(get_settings(state), "plan_source_read_failed", detail=exc)) from exc
    text = data.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
    if offset > len(text):
        raise ValueError(server_text(get_settings(state), "plan_source_cursor_outside"))
    chunk = text[offset:offset + limit]
    end = offset + len(chunk)
    return dict(ok=True, source={k: v for k, v in source.items() if k != "sha256"}, text=chunk,
                next_cursor=end if end < len(text) else None, eof=end >= len(text))
