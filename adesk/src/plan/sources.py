# -*- coding: utf-8 -*-
from __future__ import annotations

from pathlib import Path
from . import lifecycle as plan_lifecycle
from ..fileio import is_link, resolve_in_root
from ..project.rooms_state import active_room_id, all_rooms
from ..storage.store_settings import get_settings
from ..texts import server_text


class PlanListCursorError(ValueError):
    code = "plan_list_cursor_out_of_range"


def validate_plan_path(root: str | Path, relative: str, *, settings=None) -> Path:
    return _validate_plan_path(root, relative, settings, None)


def _validate_plan_path(root, relative, settings, folder_names):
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
            for line in stream.read(2048).splitlines():
                stripped = line.strip()
                if stripped.startswith("<!--") or stripped.startswith("계획 개정:"):
                    continue
                if stripped.startswith("#"):
                    title = stripped.lstrip("#").strip()
                    if title:
                        return title[:200]
                elif stripped:
                    return stripped[:200]
    except OSError:
        pass
    return path.name


def extract_proposal_title(proposal):
    return extract_file_title(validate_plan_path(proposal["project_root"], proposal["plan_path"]))


def source_path(proposal):
    return proposal.get("plan_path")


def _discarded_from_list(state, proposal):
    return ((proposal.get("plan_lifecycle", {}).get("state") in plan_lifecycle.CLOSED
             or proposal.get("status") in ("rejected", "superseded"))
            and plan_lifecycle.ended(state, proposal))


def list_sources(root, state, cursor=None, limit=50, include_closed=False):
    if type(include_closed) is not bool or type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError(server_text(get_settings(state), "plan_list_options_invalid"))
    offset = 0 if cursor is None else cursor
    if type(offset) is not int or offset < 0:
        raise ValueError(server_text(get_settings(state), "plan_list_cursor_invalid"))
    active = active_room_id(state)
    if not any(r["id"] == active and not r.get("deleted_at") for r in all_rooms(state)):
        raise ValueError(server_text(get_settings(state), "plan_room_unavailable"))
    proposals = sorted((p for p in state.get("proposals", [])
                        if p.get("room_id") == active and not p.get("deleted_at") and p.get("plan_path")),
                       key=lambda p: (p.get("created_at", ""), p["id"]), reverse=True)
    owners = {}
    for proposal in proposals:
        owners.setdefault(proposal["plan_path"], proposal)
    items = []
    folder = Path(root) / "adk" / "plans"
    if folder.is_dir():
        entries = sorted(folder.iterdir(), key=lambda p: (p.name.lower(), p.name))
        folder_names = {entry.name for entry in entries}
        for entry in entries:
            if entry.suffix.lower() != ".md" or entry.name.endswith(".board.md"):
                continue
            relative = entry.relative_to(root).as_posix()
            owner = owners.get(relative)
            closed = bool(owner and _discarded_from_list(state, owner))
            if closed and (owner.get("plan_file") or {}).get("status") == "cleaned":
                owner = None
                closed = False
            if closed and not include_closed:
                continue
            try:
                path = _validate_plan_path(root, relative, get_settings(state), folder_names)
                title = extract_file_title(path)
                source = dict(kind="file", path=relative, title=title)
                item = dict(kind="proposal" if owner else "file", source=source, title=title,
                            path=relative, closed=closed)
                if owner:
                    item.update(proposal_id=owner["id"], status=owner["status"])
                items.append(item)
            except (ValueError, OSError) as exc:
                items.append(dict(kind="file", path=relative, title=entry.name, error=str(exc)))
    if offset > len(items):
        raise PlanListCursorError(server_text(get_settings(state), PlanListCursorError.code))
    return dict(ok=True, items=items[offset:offset + limit],
                next_cursor=offset + limit if offset + limit < len(items) else None)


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
    if not any(r["id"] == active_room_id(state) and not r.get("deleted_at") for r in all_rooms(state)):
        raise ValueError(server_text(get_settings(state), "plan_room_unavailable"))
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
