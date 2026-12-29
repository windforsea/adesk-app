from __future__ import annotations

from ..texts import server_text
from copy import deepcopy
import os
from pathlib import Path
import re
import sys
import uuid

from importlib import import_module
from ..conversation.basics import all_messages, all_requests, set_messages, set_requests
from ..fileio import atomic_json, atomic_text, file_mutex, load_json

try:
    development_collection = import_module(".development_collection", __package__)
except ModuleNotFoundError as exc:
    if exc.name != __package__ + ".development_collection":
        raise
    development_collection = None


def product_root():
    return Path(__file__).resolve().parents[2]


class RecordLog:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.collection = development_collection.DevelopmentCollection(self) if development_collection else None
        self._pc_id = None

    def pc_id(self):
        if self._pc_id is not None:
            return self._pc_id
        path = self.root / "pc_id"
        with file_mutex(self.root / "pc_id.lock"):
            try:
                value = path.read_text(encoding="utf-8", errors="replace").strip()
            except FileNotFoundError:
                value = ""
            if not value:
                value = uuid.uuid4().hex[:16]
                atomic_text(path, value + "\n")
        if not re.fullmatch(r"[0-9a-f]{16}", value):
            raise ValueError(server_text(None, "storage_pc_id_invalid"))
        self._pc_id = value
        return value

    def pc_path(self):
        return self.root / "pcs" / (self.pc_id() + ".json")

    def _default_pc(self, path):
        return dict(schema_version=1, name="PC-" + path.stem[:4], recent_projects=[])

    def pc(self):
        path = self.pc_path()
        with file_mutex(path.with_suffix(".lock")):
            try:
                value = load_json(path)
                if not isinstance(value, dict) or not isinstance(value.get("name"), str):
                    raise ValueError(server_text(None, "storage_pc_settings_invalid"))
                return value
            except FileNotFoundError:
                pass
            except ValueError:
                path.rename(path.with_suffix(f".damaged-{uuid.uuid4().hex}.bak"))
            value = self._default_pc(path)
            atomic_json(path, value)
        return value

    def save_pc(self, changes):
        path = self.pc_path()
        with file_mutex(path.with_suffix(".lock")):
            try:
                value = load_json(path)
            except FileNotFoundError:
                value = self._default_pc(path)
            else:
                if not isinstance(value, dict):
                    raise ValueError(server_text(None, "storage_pc_settings_invalid"))
            value.update(deepcopy(changes))
            atomic_json(path, value)

    def error(self, kind, summary, *, code=None, project_root=None):
        if self.collection is not None:
            self.collection.error(kind, summary, code=code, project_root=project_root)

    def completed(self, previous, state, project_root, runtime_root=None, rooms=None):
        if self.collection is None:
            return
        if rooms is not None:
            previous, state = (_room_records(value, rooms) for value in (previous, state))
        self.collection.completed(previous, state, project_root, runtime_root)

    def collecting(self):
        return self.collection is not None

    def append(self, kind, row, project_root=None):
        if self.collection is not None:
            self.collection._append(kind, self.collection.clean(row, project_root))


def record_unexpected_transition(previous, target, transitions, kind, records=None, *, caller_depth=1):
    if not (previous is not None and not isinstance(previous, str)
            or target not in transitions.get(previous, ())):
        return
    if records is None:
        from .store import user_data_dir

        records = RecordLog(os.environ.get("ADESK_DATA_DIR") or user_data_dir())
    caller = sys._getframe(caller_depth + 1)
    location = f"{caller.f_globals['__name__']}.{caller.f_code.co_name}:{caller.f_lineno}"
    records.error("state_transition", f"{location} {kind} 상태 {previous!r} → {target!r}")


def apply_transition(item, key, target, transitions, kind, records, fields):
    record_unexpected_transition(item.get(key), target, transitions, kind, records, caller_depth=2)
    item.update(fields)
    item[key] = target
    return item


def _room_records(state, rooms):
    value = {}
    set_messages(value, [m for m in all_messages(state) if m.get("room_id") in rooms])
    set_requests(value, [r for r in all_requests(state) if r.get("room_id") in rooms])
    return value


def collection_path(data_root, target, *, logs_root=None, resolved_target=None):
    try:
        resolved = Path(target).resolve() if resolved_target is None else resolved_target
        base = (Path(data_root).resolve() / "logs") if logs_root is None else logs_root
        parts = resolved.relative_to(base).parts
    except ValueError:
        return False
    if len(parts) < 2:
        return False
    return bool(re.fullmatch(r"[0-9a-f]{16}", parts[0]) and len(parts) == 2
                and parts[1] in {"errors.jsonl", "errors.lock", "input_delay.jsonl", "input_delay.lock"})
