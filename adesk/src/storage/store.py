# -*- coding: utf-8 -*-
from __future__ import annotations

from ..texts import server_text
from .store_settings import (
    DEFAULT_WEB_URLS,
    DEFAULT_WEB_NAMES,
    normalize_web_urls,
    normalize_text_scale,
    normalize_web_names,
    normalize_project_root,
    state_settings,
    validate_settings,
    _validate_deleted_at,
)

from .store_validation import (
    COLLECTIONS,
    LEGACY_SCHEMA_VERSION,
    ROOM_FILE_VERSIONS,
    SCHEMA_VERSION,
    validate_state,
)


import asyncio
import hashlib
import json
import re
import shutil
import threading
import unicodedata
import weakref
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

from ..fileio import load_json, file_mutex
from ..plan.proposals_state import all_proposals, set_proposals
from ..project.rooms_state import all_rooms, set_rooms
from ..task.locks_state import all_locks

from ..conversation import ConversationEngine
from ..conversation.basics import (all_messages, all_requests, all_runs, append_message_item, set_messages,
                                   set_requests, set_runs)
from ..cli_runner.process import clear_cleanup_error, process_exit_reason
from . import records
from .records import RecordLog
from . import chat_archive, chat_meta_migration, chat_record, chat_state_write, chat_storage
from . import room_state_files
from . import state_migration
from . import split_snapshot, state_quarantine, store_state
from .runtime_retention import backup_dir
from .. import fileio


def _interrupt_judgments(state) -> bool:
    interrupted = server_text(None, "storage_judgment_interrupted")
    reports = [m for m in all_messages(state) if (m.get("task_question") or {}).get("judgment_pending")]
    for report in reports:
        message_id, created_at = chat_record.new_stamp()
        judgment = dict(accepted=None, error=interrupted, message_id=message_id,
                        text=interrupted)
        append_message_item(state, dict(id=message_id, room_id=report["room_id"],
            run_id=report.get("run_id"), request_id=None, sender="ADesk", text=interrupted,
            status="failed", purpose="assertion_judge", created_at=created_at, task_report_id=report["id"],
            assertion_judgment=dict(accepted=None, error=interrupted)))
        report["assertion_judgment"] = judgment
        report["task_question"].pop("judgment_pending")
        report["task_question"]["assertion_judgment"] = deepcopy(judgment)
    changed = bool(reports)
    for proposal in all_proposals(state):
        question = proposal.get("task_question") or {}
        if question.pop("judgment_pending", None) is not None:
            report = next((m for m in reports if m["id"] == question.get("message_id")), None)
            question["assertion_judgment"] = deepcopy(report["assertion_judgment"] if report
                                                      else dict(accepted=None, error=interrupted))
            changed = True
    return changed


ROOM_PARTS = {"rooms": (all_rooms, set_rooms), "messages": (all_messages, set_messages),
              "runs": (all_runs, set_runs), "requests": (all_requests, set_requests),
              "proposals": (all_proposals, set_proposals)}


def _room_key(name, item):
    if not isinstance(item, dict):
        return None
    key = item.get("id") if name == "rooms" else item.get("room_id")
    return key if isinstance(key, str) else None


def _changed_snapshot(state, baseline):
    snapshot = {key: deepcopy(value) for key, value in state.items() if key not in ROOM_PARTS}
    touched, copied = set(), []
    for name, (read, write) in ROOM_PARTS.items():
        items, kept = state.get(name), read(baseline)
        if not isinstance(items, list):
            return None
        result = []
        for position, item in enumerate(items):
            old = kept[position] if position < len(kept) else None
            if old is not None and item == old:
                result.append(old)
                continue
            key = _room_key(name, item)
            if key is None:
                return None
            touched.add(key)
            if old is not None:
                touched.add(_room_key(name, old))
            item = deepcopy(item)
            copied.append(item)
            result.append(item)
        touched.update(_room_key(name, old) for old in kept[len(items):])
        write(snapshot, result)
    return snapshot, touched, [{key: snapshot[key] for key in snapshot if key not in ROOM_PARTS}, copied]


def default_ui_prefs() -> dict:
    return {
        "left_collapsed": False,
        "right_collapsed": False,
    }


class StoreError(RuntimeError):
    pass


class DamagedStateError(StoreError):
    pass


class RevisionConflict(StoreError):

    def __init__(self, message, *, disk_revision=None):
        super().__init__(message)
        self.disk_revision = disk_revision


class OlderStateDetected(StoreError):
    pass


class NewerStateError(StoreError):
    pass


def _refuse_newer(value, path):
    version = value.get("schema_version") if isinstance(value, dict) else None
    if type(version) is int and version > SCHEMA_VERSION:
        raise NewerStateError(server_text(None, "storage_newer_state", version=version, current=SCHEMA_VERSION, path=path))


def project_id(project_root: str | Path) -> str:
    return hashlib.sha256(normalize_project_root(project_root).encode("utf-8")).hexdigest()


def user_data_dir() -> Path:
    return records.product_root() / "records"


def _read_object(path: Path) -> dict | None:
    try:
        value = load_json(path)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise StoreError(server_text(None, "storage_read_failed", name=path.name)) from exc
    if not isinstance(value, dict):
        raise StoreError(server_text(None, "storage_json_object", name=path.name))
    return value


class LocalStore:

    def __init__(self, data_dir: str | Path | None = None):
        self.data_dir = user_data_dir() if data_dir is None else Path(data_dir)
        if not self.data_dir.is_absolute():
            raise ValueError(server_text(None, "storage_data_dir_absolute"))
        self.data_dir = self.data_dir.resolve()
        self._mutex = threading.RLock()
        self._baselines = {}
        self._async_locks = weakref.WeakKeyDictionary()
        self._settings_defaulted_keys = set()
        self.quarantine_notices = {}
        self.records = RecordLog(self.data_dir)

    def state_path(self, project_root: str | Path) -> Path:
        return Path(normalize_project_root(project_root)) / "adk" / "chat" / "state.json"

    def webview_cache_dir(self) -> Path:
        return self.data_dir / "webview-cache"

    def runtime_dir(self, project_root: str | Path, agent_id: str, request_id: str) -> Path:
        if not isinstance(agent_id, str) or not agent_id.strip():
            raise ValueError(server_text(None, "storage_agent_id_required"))
        if not isinstance(request_id, str) or not re.fullmatch(r"[0-9a-f]{32}", request_id):
            raise ValueError(server_text(None, "storage_request_id_uuid"))
        agent_hash = hashlib.sha256(agent_id.encode("utf-8")).hexdigest()
        base = self.state_path(project_root).parent / "runtime"
        return base / agent_hash[:20] / request_id

    def load_settings(self) -> dict:
        return store_state.load_settings(self)

    def agent_ids(self) -> dict:
        return store_state.agent_ids(self, writer=fileio.atomic_json)

    def save_settings(self, settings: dict, *, partial=False, discovered_agents=()) -> dict | None:
        return store_state.save_settings(self, settings, writer=fileio.atomic_json,
                                         partial=partial, discovered_agents=discovered_agents)

    def save_report_section(self, key, opened):
        return store_state.save_report_section(self, key, opened, writer=fileio.atomic_json)

    def _load_state(self, path: Path, root: str, *, recover=False, migrate=False) -> dict:
        self._baselines.pop(path, None)
        try:
            value = _read_object(path)
        except StoreError as exc:
            if exc.__cause__ is None or isinstance(exc.__cause__, ValueError):
                raise DamagedStateError(str(exc)) from exc
            raise
        if value is None:
            return self._new_state(root)
        _refuse_newer(value, path)
        version = value.get("schema_version")
        original = value
        status = {}
        try:
            if type(version) is not int or version not in (LEGACY_SCHEMA_VERSION, *ROOM_FILE_VERSIONS):
                raise ValueError(server_text(None, "storage_state_schema"))
            value = chat_storage.hydrate(value, root, path.parent, status=status)
            from .store_settings import app_settings
            value["settings"] = app_settings(value["settings"], self.load_settings())
            before_rooms = deepcopy(all_rooms(value))
            validate_state(value, root)
        except state_quarantine.VALIDATION_ERRORS as exc:
            result = state_quarantine.isolate(value, root) if recover else None
            if result is None:
                raise DamagedStateError(server_text(None, "storage_state_damaged", detail=exc)) from exc
            value, removed = result
            value["revision"] += 1
            if version == LEGACY_SCHEMA_VERSION:
                state_migration.backup(path)
            self.quarantine_notices[root] = state_quarantine.save_isolated(path, value, removed, expected_state=original,
                                                                         writer=self._write_state)
        else:
            targets = []
            if migrate and (version != SCHEMA_VERSION or status.get("inline_records")):
                targets = chat_meta_migration.prepare(path, room_state_files.room_ids(original, path.parent), version)
            if migrate and version == LEGACY_SCHEMA_VERSION:
                state_migration.migrate(path, original, value, writer=fileio.atomic_json)
            elif migrate and (status.pop("summary_stale", False) or version != SCHEMA_VERSION):
                chat_storage.rewrite_summaries(path, original, value, writer=fileio.atomic_json)
            chat_meta_migration.convert_all(targets)
            if (status.get("clean") and not status.get("summary_stale") and all_rooms(value) == before_rooms
                    and (migrate or version == SCHEMA_VERSION)):
                self._baselines[path] = deepcopy(value)
        return value

    def _project_async_lock(self, path: Path) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        locks = self._async_locks.get(loop)
        if locks is None:
            locks = {}
            self._async_locks[loop] = locks
        lock = locks.get(path)
        if lock is None:
            lock = asyncio.Lock()
            locks[path] = lock
        return lock

    def _write_state(self, path, state, *, baseline=None, owned=False, project_revision=None,
                     project_commit=None, touched=None, update_baseline=True):
        self._baselines.pop(path, None)
        if not owned:
            state = deepcopy(state)
        chat_state_write.write_state(path, state, writer=fileio.atomic_json, baseline=baseline,
                                     touched=touched, project_revision=project_revision,
                                     project_commit=project_commit)
        if update_baseline:
            self._baselines[path] = state
        return state

    def _restore_pending_split(self, path, *, mark_damaged=False):
        if split_snapshot.restore_pending(path, mark_damaged=mark_damaged):
            self._baselines.pop(path, None)
            return True
        return False

    def read_state(self, project_root):
        root = normalize_project_root(project_root)
        path = self.state_path(root)
        with self._mutex:
            if path.parent.is_dir():
                with file_mutex(path.with_suffix(".lock")):
                    self._restore_pending_split(path)
                    if path.is_file():
                        return self._load_state(path, root)
            raise FileNotFoundError(server_text(None, "storage_project_record_missing", path=path))

    def read_project_listing(self, project_root):
        root = normalize_project_root(project_root)
        with self._mutex:
            path = self.state_path(root)
            if split_snapshot.has_pending(path):
                return self.read_state(root)
            value = _read_object(path)
            if value is None:
                raise FileNotFoundError(server_text(None, "storage_project_record_missing", path=path))
            _refuse_newer(value, path)
            try:
                if value.get("schema_version") not in (LEGACY_SCHEMA_VERSION, *ROOM_FILE_VERSIONS):
                    raise ValueError(server_text(None, "storage_state_schema"))
                state = chat_storage.read_listing(value, root, path.parent)
                if state is None:
                    return self.read_state(root)
                from .store_settings import app_settings
                state["settings"] = app_settings(state["settings"], self.load_settings())
                validate_settings(state["settings"])
                if normalize_project_root(state["settings"]["project_root"]) != root:
                    raise ValueError(server_text(None, "storage_snapshot_root_mismatch"))
                if type(state.get("revision")) is not int or state["revision"] < 0:
                    raise ValueError(server_text(None, "storage_revision_integer"))
                from .store_settings import PROJECT_DEFAULTS
                for key in PROJECT_DEFAULTS:
                    if key in state and type(state[key]) is not bool:
                        raise ValueError(server_text(None, "storage_project_bool", key=key))
                for name in ("rooms", "runs"):
                    items = state.get(name)
                    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
                        raise ValueError(server_text(None, "storage_items_array", name=name))
                    ids = [item.get("id") for item in items]
                    if any(not isinstance(key, str) or not key for key in ids) or len(set(ids)) != len(ids):
                        raise ValueError(server_text(None, "storage_items_id", name=name))
                for room in all_rooms(state):
                    if normalize_project_root(room.get("project_root")) != root:
                        raise ValueError(server_text(None, "storage_room_other_project"))
                    if not isinstance(room.get("title"), str):
                        raise ValueError(server_text(None, "storage_room_title_text"))
                    _validate_deleted_at(room.get("deleted_at"), server_text(None, "storage_deleted_at_room"))
                    for key in ("executor_auto", "task_session_auto_reset", "archived", "split_damaged"):
                        if key in room and type(room[key]) is not bool:
                            raise ValueError(server_text(None, "storage_room_bool", key=key))
                    if "unread" in room and (type(room["unread"]) is not int or room["unread"] < 0):
                        raise ValueError(server_text(None, "storage_room_unread"))
            except state_quarantine.VALIDATION_ERRORS as exc:
                raise DamagedStateError(server_text(None, "storage_listing_damaged", detail=exc)) from exc
            return state

    def _new_state(self, root):
        settings = self.load_settings()
        settings["project_root"] = root
        return {"schema_version": SCHEMA_VERSION, "revision": 0, "active_room_id": None,
                "settings": settings, "ui_prefs": default_ui_prefs(),
                "plan_file_retention": {},
                **{name: [] for name in COLLECTIONS}}

    def open_new_state(self, project_root):
        root = normalize_project_root(project_root)
        path = self.state_path(root)
        try:
            with self._mutex, file_mutex(path.with_suffix(".lock")):
                self._restore_pending_split(path)
                self._baselines.pop(path, None)
                try:
                    current = _read_object(path)
                except StoreError:
                    current = None
                _refuse_newer(current, path)
                state = self._new_state(root)
                validate_state(state, root)
                stamp, _backup = state_quarantine.preserve_original(path)
                preserved = state_quarantine.preserve_rooms(path.parent, stamp)
                try:
                    chat_state_write.write_state(path, state, writer=fileio.atomic_json, reset=True)
                except BaseException:
                    state_quarantine.restore_rooms(path.parent, preserved)
                    raise
                self._baselines[path] = deepcopy(state)
                return state
        except (OSError, TimeoutError, ValueError) as exc:
            raise StoreError(server_text(None, "storage_backup_open_failed", detail=exc)) from exc

    def load_state(self, project_root: str | Path, *, recover: bool = True) -> dict:
        root = normalize_project_root(project_root)
        path = self.state_path(root)
        try:
            with self._mutex, file_mutex(path.with_suffix(".lock")):
                restored_split = self._restore_pending_split(path)
                if recover and not restored_split and not state_quarantine.damaged_backups(path.parent):
                    chat_archive.recover_interrupted(path.parent)
                state = self._load_state(path, root, recover=recover, migrate=True)
                state["settings"]["pc_id"] = self.records.pc_id()
                if recover:
                    original_revision = state["revision"]
                    changed = ConversationEngine().recover(state)
                    changed = _interrupt_judgments(state) or changed
                    from ..plan.lifecycle import stop_pending_relays
                    changed = stop_pending_relays(state, datetime.now(timezone.utc).isoformat()) or changed
                    for request in all_requests(state):
                        owner = request.get("process_owner")
                        task = request.get("kind") == "task"
                        if (request.get("kind") not in ("mention", "discussion", "assertion_judge", "task_relay", "task_board", "task")
                                or not owner or owner.get("pc_id") != state["settings"]["pc_id"]
                                or owner.get("cleanup_status") not in ("running", "unverified")):
                            continue
                        scope = owner.get("scope_evidence") or {}
                        if task and (scope.get("kind") != "windows_job_v1" or scope.get("scope_id") != owner.get("scope_id")):
                            continue
                        reason = process_exit_reason(owner)
                        if reason:
                            if task:
                                scope.update(root_ended=True, active_processes=0)
                            owner.update(cleanup_status="reaped" if task else "exited", cleanup_reason=reason)
                            clear_cleanup_error(owner)
                            changed = True
                    for proposal in all_proposals(state):
                        if proposal["status"] in ("approved", "running"):
                            proposal["status"] = "interrupted"
                            proposal["error"] = server_text(None, "storage_restart_resume")
                            proposal["updated_at"] = datetime.now(timezone.utc).isoformat()
                            from ..plan.progress import recover as recover_progress
                            recover_progress(proposal, settings=state_settings(state))
                            changed = True
                    from ..plan.lifecycle import release_reaped_lock
                    for run_id in {lock.get("run_id") for lock in all_locks(state)}:
                        if any(r.get("run_id") == run_id and r.get("process_owner") for r in all_requests(state)):
                            changed = release_reaped_lock(state, run_id) or changed
                    if changed:
                        state["revision"] = original_revision + 1
                        self._write_state(path, state, baseline=self._baselines.get(path))
                if recover and not state_quarantine.damaged_backups(path.parent):
                    from .attachments import AttachmentStore
                    attachments = AttachmentStore(path.parent)
                    attachments.backfill_sent_at(state)
                    if not restored_split:
                        split = False
                        try:
                            split = chat_archive.split_rooms(path, state, root, records=self.records)
                            if split:
                                self._baselines.pop(path, None)
                                state = self._load_state(path, root, recover=False, migrate=True)
                                split_snapshot.finish(path)
                        except (StoreError, OSError, *state_quarantine.VALIDATION_ERRORS) as exc:
                            self.records.error("chat_archive_split", str(exc))
                            try:
                                restored = self._restore_pending_split(path, mark_damaged=split)
                                if not restored:
                                    raise exc
                                state = self._load_state(path, root)
                            except (StoreError, OSError, *state_quarantine.VALIDATION_ERRORS) as failure:
                                raise DamagedStateError(
                                    server_text(None, "storage_state_damaged", detail=failure)
                                ) from failure
                        state["settings"]["pc_id"] = self.records.pc_id()
                    attachments.cleanup(state, records=self.records)
                return state
        except (OSError, TimeoutError, TypeError, ValueError) as exc:
            cause = str(exc).splitlines()[0][:200] if str(exc).splitlines() else ""
            cause = cause or type(exc).__name__
            raise StoreError(server_text(None, "storage_load_failed", detail=cause, path=path)) from exc

    def save_state(self, project_root: str | Path, state: dict, *, expected_revision: int,
                   backup_older: bool = False) -> None:
        root = normalize_project_root(project_root)
        path = self.state_path(root)
        with self._mutex:
            self._save_state(root, path, state, expected_revision, backup_older)

    async def save_state_async(self, project_root: str | Path, state: dict, *, expected_revision: int,
                               backup_older: bool = False) -> None:
        root = normalize_project_root(project_root)
        path = self.state_path(root)
        async with self._project_async_lock(path):
            if "save_state" in self.__dict__ or type(self).save_state is not LocalStore.save_state:
                await asyncio.to_thread(self.save_state, project_root, state,
                                        expected_revision=expected_revision, backup_older=backup_older)
                return

            def _disk_work():
                with self._mutex:
                    return self._save_state(root, path, state, expected_revision, backup_older,
                                            update_baseline=False)

            saved_baseline = await asyncio.to_thread(_disk_work)
            with self._mutex:
                self._baselines[path] = saved_baseline

    def _save_state(self, root, path, state, expected_revision, backup_older, *, update_baseline=True):
        prior = None if backup_older else self._baselines.get(path)
        changes = (_changed_snapshot(state, prior)
                   if isinstance(state, dict) and prior is not None and prior.get("revision") == expected_revision
                   else None)
        snapshot, touched, checked = changes or (deepcopy(state), None, None)
        snapshot.get("settings", {}).pop("pc_name", None)
        snapshot.get("settings", {}).pop("pc_id", None)
        snapshot.get("settings", {}).pop("agent_ids", None)
        if "settings" in snapshot and isinstance(snapshot["settings"], dict):
            if "operator_name" in snapshot["settings"] and isinstance(snapshot["settings"]["operator_name"], str):
                if not any(ord(c) < 32 or ord(c) == 127 or unicodedata.category(c) == "Cc" for c in snapshot["settings"]["operator_name"]):
                    snapshot["settings"]["operator_name"] = snapshot["settings"]["operator_name"].strip()
            if "web_urls" in snapshot["settings"] and snapshot["settings"]["web_urls"] is not None:
                snapshot["settings"]["web_urls"] = normalize_web_urls(snapshot["settings"]["web_urls"])
            if "web_names" in snapshot["settings"]:
                snapshot["settings"]["web_names"] = normalize_web_names(snapshot["settings"]["web_names"])
        try:
            json.dumps(snapshot if checked is None else checked, ensure_ascii=False)
        except (TypeError, ValueError) as exc:
            raise StoreError(server_text(None, "storage_state_not_json")) from exc
        validate_state(snapshot, root, rooms=touched)
        snapshot["settings"].pop("report_sections_open", None)
        if type(expected_revision) is not int or expected_revision < 0:
            raise ValueError(server_text(None, "storage_expected_revision"))
        if snapshot["revision"] <= expected_revision:
            raise ValueError(server_text(None, "storage_revision_increase"))
        try:
            with file_mutex(path.with_suffix(".lock")):
                self._restore_pending_split(path)
                persisted = _read_object(path)
                current_format = (persisted and persisted.get("schema_version") == SCHEMA_VERSION
                                  and type(persisted.get("revision")) is int)
                disk = room_state_files.disk_revision(persisted, path.parent) if current_format else None
                if current_format and disk != expected_revision:
                    self._baselines.pop(path, None)
                    raise RevisionConflict(server_text(None, "storage_revision_changed"),
                                           disk_revision=disk)
                baseline = self._baselines.get(path)
                if current_format and baseline is not None and baseline.get("revision") == disk:
                    current = baseline
                else:
                    current = self._load_state(path, root)
                    baseline = None
                if current["revision"] != expected_revision:
                    self._baselines.pop(path, None)
                    raise RevisionConflict(server_text(None, "storage_revision_changed"),
                                           disk_revision=current["revision"])
                if touched is not None and current is not prior:
                    validate_state(snapshot, root)
                    touched = None
                if persisted and persisted.get("schema_version") == LEGACY_SCHEMA_VERSION:
                    state_migration.backup(path)
                if backup_older and path.exists():
                    folder = backup_dir(path.parent)
                    folder.mkdir(parents=True, exist_ok=True)
                    backup = folder / f"state.older-{datetime.now(timezone.utc):%Y%m%dT%H%M%S%fZ}.bak.json"
                    shutil.copyfile(path, backup)
                try:
                    self.records.completed(current, snapshot, root, path.parent / "runtime", rooms=touched)
                    return self._write_state(
                        path, snapshot, baseline=current if baseline is not None else None, owned=True,
                        project_revision=persisted["revision"] if current_format else None,
                        project_commit=persisted.get("storage_commit") if current_format else None,
                        touched=touched, update_baseline=update_baseline)
                except (OSError, TypeError, ValueError):
                    self._baselines.pop(path, None)
                    raise
        except (OSError, TimeoutError, TypeError, ValueError) as exc:
            raise StoreError(server_text(None, "storage_save_failed")) from exc

    def save_room_selection(self, project_root, *, room_id, web_urls, expected_revision):
        from .store_selection import save_room_selection
        return save_room_selection(self, project_root, room_id=room_id, web_urls=web_urls,
                                   expected_revision=expected_revision, writer=fileio.atomic_json)

    async def save_room_selection_async(self, project_root, *, room_id, web_urls, expected_revision):
        from .store_selection import save_room_selection_work
        root = normalize_project_root(project_root)
        path = self.state_path(root)
        async with self._project_async_lock(path):
            if ("save_room_selection" in self.__dict__
                    or type(self).save_room_selection is not LocalStore.save_room_selection):
                await asyncio.to_thread(self.save_room_selection, project_root, room_id=room_id,
                                        web_urls=web_urls, expected_revision=expected_revision)
                return
            cacheable, updated = await asyncio.to_thread(
                save_room_selection_work, self, project_root, room_id=room_id, web_urls=web_urls,
                expected_revision=expected_revision, writer=fileio.atomic_json, update_baseline=False)
            if cacheable:
                with self._mutex:
                    self._baselines[path] = updated
