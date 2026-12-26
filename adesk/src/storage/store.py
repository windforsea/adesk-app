# -*- coding: utf-8 -*-
from __future__ import annotations

from ..texts import server_text
from .attachment_usage import AttachmentUsage
from .store_settings import (
    DEFAULT_WEB_URLS,
    DEFAULT_WEB_NAMES,
    normalize_web_urls,
    normalize_text_scale,
    normalize_web_names,
    normalize_project_root,
    normalize_saved_settings_fields,
    state_settings,
    validate_settings,
)

from .store_validation import (
    COLLECTIONS,
    LEGACY_SCHEMA_VERSION,
    SCHEMA_VERSION,
    validate_file_version,
    validate_listing,
    validate_state,
)


import asyncio
import hashlib
import json
import re
import shutil
import threading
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
from ..cli_runner.process import clear_cleanup_error, mark_never_started, process_exit_reason
from ..task.wave_status import cancel_dead_waves
from . import records
from .records import RecordLog
from . import chat_archive, chat_meta_migration, chat_record, chat_split_plan, chat_state_write, chat_storage
from . import room_state_files
from . import state_migration
from . import split_snapshot, state_quarantine, store_state
from .runtime_retention import backup_stamp, ensure_backup_dir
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


def store_data_dir(store) -> Path:
    return store.data_dir


def store_records(store) -> RecordLog:
    return store.records


class LocalStore:

    def __init__(self, data_dir: str | Path | None = None):
        self.data_dir = user_data_dir() if data_dir is None else Path(data_dir)
        if not self.data_dir.is_absolute():
            raise ValueError(server_text(None, "storage_data_dir_absolute"))
        self.data_dir = self.data_dir.resolve()
        self._mutex = threading.RLock()
        self._project_mutexes = {}
        self.attachment_usage = AttachmentUsage()
        self._baselines = {}
        self._room_cache = {}
        self._async_locks = weakref.WeakKeyDictionary()
        self._settings_defaulted_keys = set()
        self.quarantine_notices = {}
        self.records = RecordLog(self.data_dir)

    def _project_mutex(self, path):
        return self._project_mutexes.setdefault(path, threading.RLock())

    def state_path(self, project_root: str | Path) -> Path:
        return Path(normalize_project_root(project_root)) / "adk" / "chat" / "state.json"

    def runtime_dir(self, project_root: str | Path, agent_id: str, request_id: str, *, base: Path | None = None) -> Path:
        if not isinstance(agent_id, str) or not agent_id.strip():
            raise ValueError(server_text(None, "storage_agent_id_required"))
        if not isinstance(request_id, str) or not re.fullmatch(r"[0-9a-f]{32}", request_id):
            raise ValueError(server_text(None, "storage_request_id_uuid"))
        agent_hash = hashlib.sha256(agent_id.encode("utf-8")).hexdigest()
        if base is None:
            base = self.runtime_base(project_root)
        return base / agent_hash[:20] / request_id

    def runtime_base(self, project_root: str | Path) -> Path:
        return self.state_path(project_root).parent / "runtime"

    def load_settings(self) -> dict:
        return store_state.load_settings(self)

    def prepare_settings_startup(self, *, confirm_reset=None) -> dict:
        return store_state.prepare_settings_startup(self, writer=fileio.atomic_json, confirm_reset=confirm_reset)

    def agent_ids(self) -> dict:
        return store_state.agent_ids(self, writer=fileio.atomic_json)

    def save_settings(self, settings: dict, *, partial=False, discovered_agents=()) -> dict | None:
        return store_state.save_settings(self, settings, writer=fileio.atomic_json,
                                         partial=partial, discovered_agents=discovered_agents)

    def save_report_section(self, key, opened):
        return store_state.save_report_section(self, key, opened, writer=fileio.atomic_json)

    def _load_state(self, path: Path, root: str, *, recover=False, migrate=False, log_counts=None) -> dict:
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
        status = {"log_counts": log_counts}
        try:
            validate_file_version(version)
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
            if migrate:
                room_state_files.discard_stale_marker(original, path.parent, value["revision"])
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

    def _clear_room_cache(self, base):
        for key in [key for key in self._room_cache if key.parent == base]:
            self._room_cache.pop(key, None)

    def _write_state(self, path, state, *, baseline=None, owned=False, project_revision=None,
                     project_commit=None, touched=None, deleted_room_ids=()):
        self._baselines.pop(path, None)
        if not owned:
            state = deepcopy(state)
        chat_state_write.write_state(path, state, writer=fileio.atomic_json, baseline=baseline,
                                     touched=touched, project_revision=project_revision,
                                     project_commit=project_commit, room_cache=self._room_cache,
                                     deleted_room_ids=deleted_room_ids)
        self._baselines[path] = state
        return state

    def _restore_pending_split(self, path, *, mark_damaged=False):
        if split_snapshot.restore_pending(path, mark_damaged=mark_damaged):
            self._baselines.pop(path, None)
            self._clear_room_cache(path.parent)
            return True
        return False

    def read_state(self, project_root):
        root = normalize_project_root(project_root)
        path = self.state_path(root)
        with self._project_mutex(path):
            if path.parent.is_dir():
                with file_mutex(path.with_suffix(".lock")):
                    self._restore_pending_split(path)
                    if path.is_file():
                        return self._load_state(path, root)
            raise FileNotFoundError(server_text(None, "storage_project_record_missing", path=path))

    def read_project_listing(self, project_root):
        root = normalize_project_root(project_root)
        path = self.state_path(root)
        with self._project_mutex(path):
            if split_snapshot.has_pending(path):
                return self.read_state(root)
            value = _read_object(path)
            if value is None:
                raise FileNotFoundError(server_text(None, "storage_project_record_missing", path=path))
            _refuse_newer(value, path)
            try:
                validate_file_version(value.get("schema_version"), listing=True)
                state = chat_storage.read_listing(value, root, path.parent)
                if state is None:
                    return self.read_state(root)
                from .store_settings import app_settings
                state["settings"] = app_settings(state["settings"], self.load_settings())
                validate_listing(state, root)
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
            with self._project_mutex(path), file_mutex(path.with_suffix(".lock")):
                if self._restore_pending_split(path):
                    state = self._load_state(path, root, recover=True)
                    state["settings"]["pc_id"] = self.records.pc_id()
                    self._recover_stopped_work(path, root, state)
                    return state
                self._baselines.pop(path, None)
                self._clear_room_cache(path.parent)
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

    def _finish_split(self, path, root, state, log_counts, targets, prepared):
        split = False
        try:
            split = chat_archive.split_rooms(path, state, root, records=self.records,
                                             log_counts=log_counts, targets=targets, prepared=prepared)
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
                if isinstance(failure, OSError) or isinstance(failure.__cause__, OSError):
                    raise StoreError(server_text(None, "storage_load_failed", detail=failure, path=path)) from failure
                raise DamagedStateError(
                    server_text(None, "storage_state_damaged", detail=failure)
                ) from failure
        state["settings"]["pc_id"] = self.records.pc_id()
        return state

    def _recover_stopped_work(self, path, root, state):
        original_revision = state["revision"]
        changed = ConversationEngine().recover(state)
        changed = _interrupt_judgments(state) or changed
        from ..plan.lifecycle import stop_pending_relays
        changed = stop_pending_relays(state, datetime.now(timezone.utc).isoformat()) or changed
        for request in all_requests(state):
            owner = request.get("process_owner")
            task = request.get("kind") == "task"
            if not owner:
                continue
            if task and owner.get("pid") is None and not owner.get("scope_evidence"):
                if owner.get("pc_id", state["settings"]["pc_id"]) == state["settings"]["pc_id"]:
                    mark_never_started(owner)
                    changed = True
                continue
            if owner.get("pc_id") != state["settings"]["pc_id"]:
                continue
            rechecked = ("running", "unverified", "unresolved") if task else ("running", "unverified")
            if (request.get("kind") not in ("mention", "discussion", "assertion_judge", "task_relay", "task_board", "task")
                    or owner.get("cleanup_status") not in rechecked):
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
            boundary = proposal.get("step_boundary")
            if isinstance(boundary, dict) and boundary.pop("auto_starting", None) is not None:
                changed = True
            if proposal["status"] in ("approved", "running"):
                proposal["status"] = "interrupted"
                proposal["error"] = server_text(None, "storage_restart_resume")
                proposal["updated_at"] = datetime.now(timezone.utc).isoformat()
                from ..plan.progress import recover as recover_progress
                recover_progress(proposal, settings=state_settings(state))
                changed = True
        for message in all_messages(state):
            boundary = message.get("step_boundary")
            if isinstance(boundary, dict) and boundary.pop("auto_starting", None) is not None:
                changed = True
        from ..plan.lifecycle import release_reaped_lock
        def request_dir(request):
            return self.runtime_dir(root, request.get("agent_id"), request.get("id"))

        for run_id in {lock.get("run_id") for lock in all_locks(state)}:
            for request in all_requests(state):
                if (request["run_id"] == run_id and request.get("wave_steps")
                        and request.get("pc_id", state["settings"]["pc_id"]) == state["settings"]["pc_id"]):
                    cancel_dead_waves(request_dir(request))
            changed = release_reaped_lock(state, run_id, runtime_dir=request_dir, startup=True) or changed
        if changed:
            state["revision"] = original_revision + 1
            self._write_state(path, state, baseline=self._baselines.get(path))

    def load_state(self, project_root: str | Path, *, recover: bool = True) -> dict:
        root = normalize_project_root(project_root)
        path = self.state_path(root)
        try:
            with self._project_mutex(path), file_mutex(path.with_suffix(".lock")):
                restored_split = self._restore_pending_split(path)
                if recover and not restored_split and not state_quarantine.damaged_backups(path.parent):
                    chat_archive.recover_interrupted(path.parent)
                log_counts = {} if recover and not restored_split else None
                state = self._load_state(path, root, recover=recover, migrate=True, log_counts=log_counts)
                state["settings"]["pc_id"] = self.records.pc_id()
                if recover:
                    self._recover_stopped_work(path, root, state)
                if not recover or state_quarantine.damaged_backups(path.parent):
                    return state
                from .attachments import AttachmentStore
                attachments = AttachmentStore(path.parent, self.attachment_usage)
                attachments.backfill_sent_at(state)
                if restored_split:
                    attachments.cleanup(state, records=self.records)
                    return state
                targets = chat_split_plan.split_targets(path.parent, state)
                if not any(plan for _, plan in targets.values()):
                    state = self._finish_split(path, root, state, log_counts, targets, {})
                    attachments.cleanup(state, records=self.records)
                    return state
                version = chat_split_plan.split_version(path, targets)
            prepared = chat_split_plan.prepare_splits(state, root, targets, self.records)
            with self._project_mutex(path), file_mutex(path.with_suffix(".lock")):
                if (self._restore_pending_split(path) or state_quarantine.damaged_backups(path.parent)
                        or version != chat_split_plan.split_version(path, targets)):
                    state = self._load_state(path, root)
                    state["settings"]["pc_id"] = self.records.pc_id()
                    return state
                state = self._finish_split(path, root, state, log_counts, targets, prepared)
                attachments.cleanup(state, records=self.records)
                return state
        except (OSError, TimeoutError, TypeError, ValueError) as exc:
            cause = str(exc).splitlines()[0][:200] if str(exc).splitlines() else ""
            cause = cause or type(exc).__name__
            raise StoreError(server_text(None, "storage_load_failed", detail=cause, path=path)) from exc

    def save_state(self, project_root: str | Path, state: dict, *, expected_revision: int,
                   backup_older: bool = False, deleted_room_ids=()) -> None:
        root = normalize_project_root(project_root)
        path = self.state_path(root)
        with self._project_mutex(path):
            self._save_state(root, path, state, expected_revision, backup_older, deleted_room_ids)

    async def save_state_async(self, project_root: str | Path, state: dict, *, expected_revision: int,
                               backup_older: bool = False) -> None:
        root = normalize_project_root(project_root)
        path = self.state_path(root)
        async with self._project_async_lock(path):
            await asyncio.to_thread(self.save_state, root, state,
                                    expected_revision=expected_revision, backup_older=backup_older)

    def _read_for_save(self, path, expected_revision):
        self._restore_pending_split(path)
        persisted = _read_object(path)
        if (not persisted or persisted.get("schema_version") != SCHEMA_VERSION
                or type(persisted.get("revision")) is not int):
            return persisted, False
        disk = room_state_files.disk_revision(persisted, path.parent)
        if disk != expected_revision:
            self._baselines.pop(path, None)
            raise RevisionConflict(server_text(None, "storage_revision_changed"), disk_revision=disk)
        return persisted, True

    def _save_state(self, root, path, state, expected_revision, backup_older, deleted_room_ids):
        prior = None if backup_older else self._baselines.get(path)
        changes = (_changed_snapshot(state, prior)
                   if isinstance(state, dict) and prior is not None and prior.get("revision") == expected_revision
                   else None)
        snapshot, touched, checked = changes or (deepcopy(state), None, None)
        snapshot.get("settings", {}).pop("pc_name", None)
        snapshot.get("settings", {}).pop("pc_id", None)
        snapshot.get("settings", {}).pop("agent_ids", None)
        if "settings" in snapshot and isinstance(snapshot["settings"], dict):
            normalize_saved_settings_fields(snapshot["settings"])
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
                persisted, current_format = self._read_for_save(path, expected_revision)
                baseline = self._baselines.get(path)
                if current_format and baseline is not None and baseline.get("revision") == expected_revision:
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
                stamp, excluded = None, set()
                if backup_older and path.exists():
                    stamp = backup_stamp()
                    folder = ensure_backup_dir(path.parent)
                    shutil.copyfile(path, folder / f"state.older-{stamp}.bak.json")
                    excluded = {r["id"] for r in all_rooms(current)} - {r["id"] for r in all_rooms(snapshot)}
                try:
                    self.records.completed(current, snapshot, root, path.parent / "runtime", rooms=touched)
                    with state_quarantine.preserve_excluded(path, stamp, excluded):
                        return self._write_state(
                            path, snapshot, baseline=current if baseline is not None else None, owned=True,
                            project_revision=persisted["revision"] if current_format else None,
                            project_commit=persisted.get("storage_commit") if current_format else None,
                            touched=touched, deleted_room_ids=deleted_room_ids)
                except (OSError, TypeError, ValueError):
                    self._baselines.pop(path, None)
                    raise
        except (OSError, TimeoutError, TypeError, ValueError) as exc:
            raise StoreError(server_text(None, "storage_save_failed")) from exc

    def save_room_selection(self, project_root, *, room_id, web_urls, expected_revision):
        from .store_selection import save_room_selection
        return save_room_selection(self, project_root, room_id=room_id, web_urls=web_urls,
                                   expected_revision=expected_revision, writer=fileio.atomic_json)
