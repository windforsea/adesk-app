from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import re
import uuid

from ..fileio import atomic_json, file_mutex, load_json
from ..texts import server_text

SCHEMA_VERSION = 1
SOURCE_KINDS = ("local", "worktree", "remote", "github")
CREATORS = ("app", "external")
_ID = re.compile(r"[0-9a-f]{32}")
_TEXT_KEYS = ("repo", "project_root", "worktree", "branch", "target_root", "target_branch", "room_id")
_SOURCE_KEYS = ("remote", "ref", "branch", "commit", "path", "number")


def _now():
    return datetime.now(timezone.utc).isoformat()


def _invalid():
    return ValueError(server_text(None, "worktree_link_invalid"))


def _clean_source(source):
    if not isinstance(source, dict) or source.get("kind") not in SOURCE_KINDS:
        raise _invalid()
    clean = dict(kind=source["kind"])
    for key in _SOURCE_KEYS:
        value = source.get(key)
        if value is None:
            continue
        if key == "number":
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise _invalid()
        elif not isinstance(value, str) or "\0" in value:
            raise _invalid()
        clean[key] = value
    return clean


def _clean_dependency(item):
    if (not isinstance(item, dict) or not all(isinstance(item.get(key), str) and item[key]
                                                for key in ("name", "source", "target"))):
        raise _invalid()
    return dict(name=item["name"], source=item["source"], target=item["target"])


def validate_link(link):
    if not isinstance(link, dict) or not _ID.fullmatch(str(link.get("id", ""))):
        raise _invalid()
    for key in _TEXT_KEYS:
        value = link.get(key)
        if key == "room_id" and value is None:
            continue
        if not isinstance(value, str) or not value or "\0" in value:
            raise _invalid()
    for key in ("project_root", "worktree", "target_root"):
        if not Path(link[key]).is_absolute():
            raise _invalid()
    if link.get("created_by") not in CREATORS or not isinstance(link.get("hide_card"), bool):
        raise _invalid()
    if link.get("status") not in ("linked", "unlinked"):
        raise _invalid()
    dependencies = link.get("dependencies", [])
    if not isinstance(dependencies, list):
        raise _invalid()
    return dict(
        id=link["id"], **{key: link[key] for key in _TEXT_KEYS}, created_by=link["created_by"],
        hide_card=link["hide_card"], status=link["status"], source=_clean_source(link.get("source")),
        fetched_commit=link.get("fetched_commit") if isinstance(link.get("fetched_commit"), str) else None,
        dependencies=[_clean_dependency(item) for item in dependencies],
        action_id=link.get("action_id") if isinstance(link.get("action_id"), str) else None,
        tree_token=link.get("tree_token") if isinstance(link.get("tree_token"), str) and link["tree_token"] else None,
        created_at=str(link.get("created_at") or _now()), updated_at=str(link.get("updated_at") or _now()),
    )


def _revive(old, link):
    latest = old[-1]
    revived = dict(link, id=latest["id"], created_at=latest["created_at"],
                   room_id=link["room_id"] or latest["room_id"])
    if link["created_by"] == "external":
        made = next((item for item in reversed(old) if item["created_by"] == "app"), None)
        if made is not None and made["tree_token"] and made["tree_token"] == link["tree_token"]:
            revived.update(created_by="app", hide_card=made["hide_card"], dependencies=made["dependencies"])
    return revived


class HubLinks:
    def __init__(self, records):
        self.records = records

    def _path(self):
        return self.records.root / "pcs" / (self.records.pc_id() + ".hubs.json")

    def _read(self, path):
        try:
            links = load_json(path)
        except FileNotFoundError:
            return {}
        if not isinstance(links, dict):
            raise ValueError(server_text(None, "worktree_links_damaged"))
        return links

    @staticmethod
    def _entry(room):
        hub = room["hub"]
        entry = {key: hub[key] for key in ("role", "remote", "base", "worktree", "code", "auto_connect")}
        if hub["role"] == "client":
            entry["invite"] = {key: hub["invite"][key] for key in ("address", "port")}
        return dict(room_id=room["id"], **entry)

    def save(self, root, room):
        path = self._path()
        with file_mutex(path.with_suffix(".lock")):
            links = self._read(path)
            links[str(root)] = self._entry(room)
            atomic_json(path, links)

    def registered_roots(self):
        path = self._path()
        with file_mutex(path.with_suffix(".lock")):
            return set(self._read(path))

    def allows(self, root, room):
        if not room or room.get("deleted_at") or not room.get("hub", {}).get("auto_connect"):
            return False
        path = self._path()
        with file_mutex(path.with_suffix(".lock")):
            entry = self._read(path).get(str(root))
        return entry == self._entry(room)


class WorktreeLinks:
    def __init__(self, records):
        self.records = records

    def path(self):
        return self.records.root / "pcs" / (self.records.pc_id() + ".worktrees.json")

    def _read(self):
        try:
            value = load_json(self.path())
        except FileNotFoundError:
            return []
        if not isinstance(value, dict) or value.get("schema_version") != SCHEMA_VERSION:
            raise ValueError(server_text(None, "worktree_links_damaged"))
        items = []
        for raw in value.get("links", []):
            try:
                items.append(validate_link(raw))
            except ValueError:
                continue
        return items

    def _write(self, items):
        atomic_json(self.path(), dict(schema_version=SCHEMA_VERSION, links=items))

    def all(self):
        with file_mutex(self.path().with_suffix(".lock")):
            return self._read()

    def get(self, link_id):
        return next((item for item in self.all() if item["id"] == link_id), None)

    def for_project(self, project_root):
        return [item for item in self.all() if item["project_root"] == project_root]

    def for_worktree(self, worktree):
        return [item for item in self.all() if same_path(item["worktree"], worktree)]

    def add(self, link):
        link = validate_link(dict(link, id=link.get("id") or uuid.uuid4().hex, created_at=_now(), updated_at=_now()))
        with file_mutex(self.path().with_suffix(".lock")):
            items = self._read()
            if any(item["status"] == "linked" and same_path(item["worktree"], link["worktree"]) for item in items):
                raise ValueError(server_text(None, "worktree_link_exists", path=link["worktree"]))
            old = [item for item in items if same_path(item["worktree"], link["worktree"])]
            if old:
                link = _revive(old, link)
                items = [item for item in items if item not in old]
            items.append(link)
            self._write(items)
        return deepcopy(link)

    def update(self, link_id, changes):
        with file_mutex(self.path().with_suffix(".lock")):
            items = self._read()
            for index, item in enumerate(items):
                if item["id"] == link_id:
                    items[index] = validate_link(dict(item, **deepcopy(changes), id=link_id, updated_at=_now()))
                    self._write(items)
                    return deepcopy(items[index])
        raise ValueError(server_text(None, "worktree_link_missing"))

    def remove(self, link_id):
        with file_mutex(self.path().with_suffix(".lock")):
            items = self._read()
            kept = [item for item in items if item["id"] != link_id]
            if len(kept) == len(items):
                return False
            self._write(kept)
            return True


def same_path(left, right):
    try:
        return Path(left).resolve() == Path(right).resolve()
    except OSError:
        return str(left) == str(right)
