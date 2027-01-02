# -*- coding: utf-8 -*-
from __future__ import annotations

import asyncio
from concurrent.futures import Future
from contextvars import copy_context
from contextlib import asynccontextmanager
import threading
from copy import deepcopy
from pathlib import Path
import traceback
import weakref

from ..texts import server_text
from ..conversation.basics import is_completed_reply
from ..conversation.desk_memory import preload_frequent_entries

from ..storage.store import (COLLECTIONS, StoreError, RevisionConflict, OlderStateDetected, normalize_project_root,
                     normalize_web_urls, SCHEMA_VERSION, normalize_web_names, normalize_text_scale,
                     store_data_dir, store_records)
from ..project.project_lock import ProjectLocked, project_access
from ..project.rooms_state import find_room, hub_room
from ..message_rules import is_final_reply
from ..conversation.ai_messages import refresh_result
from .conversation.screen_messages import is_action_proposal
from .shell.attention_targets import attention_targets, notice_line, target_room_id
from .project.room_selection import selection_only as _selection_only
from . import state_edit


def _merge_test_ref_reviews(current, candidate):
    if current["proposals"] is candidate["proposals"]:
        return
    latest = {p["id"]: p for p in current["proposals"] if p.get("status") == "pending"}
    for proposal in candidate["proposals"]:
        source = latest.get(proposal["id"])
        if source is None or proposal.get("status") not in ("pending", "approved", "running"):
            continue
        reviews, saved = proposal.get("plan_step_reviews", []), source.get("plan_step_reviews", [])
        if [r["key"] for r in reviews] != [r["key"] for r in saved]:
            continue
        for review, previous in zip(reviews, saved):
            for warning in previous["warnings"]:
                if warning not in review["warnings"]:
                    review["warnings"].append(warning)


def _decision_notice_items(state, root, decisions):
    project_root = str(root or "")
    return [
        {
            **item,
            "project_root": project_root,
            "room_title": (find_room(state, item.get("room_id")) or {}).get("title") or "",
        }
        for item in decisions
    ]


def _count_unread(previous, candidate, viewed_room_id, room_ids=None):
    all_rooms = {r["id"]: r for r in candidate.get("rooms", [])}
    viewed = all_rooms.get(viewed_room_id)
    if viewed is not None:
        if viewed.get("unread"):
            viewed["unread"] = 0
        if viewed.get("failure_unseen"):
            viewed["failure_unseen"] = False
    rooms = {i: all_rooms[i] for i in (all_rooms if room_ids is None else room_ids) if i in all_rooms}
    if not rooms:
        return False
    before = {m["id"]: m for m in previous.get("messages", []) if m.get("room_id") in rooms}
    counted = False
    for message in candidate.get("messages", []):
        room = rooms.get(message.get("room_id"))
        incoming = (message.get("ai_message") or {}).get("direction") == "in"
        if incoming and room is not None:
            refresh_result(message)
        if room is None or message.get("deleted_at") or not (incoming or message.get("remote") or is_final_reply(message)):
            continue
        old = before.get(message["id"])
        if old is not None and is_completed_reply(old):
            continue
        room["last_message_at"] = message["created_at"]
        if room["id"] != viewed_room_id and not message.get("forwarded_from"):
            room["unread"] = room.get("unread", 0) + 1
            counted = True
    return counted


_CURRENT_ROOT = object()


class ControllerStateMixin:

    def has_slot(self, root) -> bool:
        self.ensure_slots()
        from .core import _norm_slot_root
        target = _norm_slot_root(root)
        return bool(target and target in self.projects)

    def slot_state(self, root):
        slot = self.slot(root, create=False)
        return slot.state if slot is not None else None

    def restore_slot_state(self, root, state):
        if root and state is not None:
            self.slot(root, create=True).state = state

    def discard_slot(self, root):
        self.ensure_slots()
        from .core import _norm_slot_root
        target = _norm_slot_root(root)
        if not target:
            return
        slot = self.projects.pop(target, None)
        if slot is not None:
            self.parts.chat.cancel_schedule_timers(slot.root)
        if slot is not None and slot.project_lock is not None:
            slot.project_lock.release()
            slot.project_lock = None
        if self.active_root == target:
            self.active_root = None

    async def _initialize(self):
        self.runtime_cleanup_lock = threading.Lock()
        self.runtime_cleanup_threads = {}
        self.agent_ids = self.store.agent_ids()
        settings = self.store.load_settings()
        self.parts.usage.usage_manager.model_availability_check = settings.get("model_availability_check", True)
        settings["pc_name"] = store_records(self.store).pc()["name"]
        self.operator_name = settings.get("operator_name", "")
        self.web_urls = normalize_web_urls(settings.get("web_urls"))
        self.web_names = normalize_web_names(settings.get("web_names"))
        self.text_scale = normalize_text_scale(settings.get("text_scale", 1.0))
        self.root = None
        self.state = {
            "schema_version": SCHEMA_VERSION, "revision": 0, "active_room_id": None,
            "settings": settings, **{name: [] for name in COLLECTIONS},
            "ui_prefs": {"left_collapsed": False, "right_collapsed": False},
        }
        self.state["settings"]["web_urls"] = deepcopy(self.web_urls)
        self.state["settings"]["web_names"] = deepcopy(self.web_names)
        if settings["project_root"]:
            root = None
            try:
                root = self.project_path(settings["project_root"])
                with project_access(self, root):
                    try:
                        self.root = root
                        self.state = await self.load_project_state_async(root)
                    except BaseException:
                        self.root = None
                        raise
            except (StoreError, OSError, ValueError, ProjectLocked) as err:
                path = str(self.store.state_path(root)) if root else settings["project_root"]
                self.root = None
                cause = str(err) if path in str(err) else f"{err} ({path})"
                self.startup_error = server_text(None, "core_last_project_failed", cause=cause)
            else:
                self.state["settings"]["operator_name"] = self.operator_name
                self.state["settings"]["web_urls"] = deepcopy(self.web_urls)
                self.state["settings"]["web_names"] = deepcopy(self.web_names)
        records = store_records(self.store)
        self.state["settings"]["pc_name"] = records.pc()["name"]
        self.state["settings"]["pc_id"] = records.pc_id()
        settings = self.state["settings"]
        if settings.get("desk_memory") is True:
            preload_frequent_entries(store_data_dir(self.store), settings.copy())
        discovered = await self.parts.usage.discover_agents()
        agents = self.parts.usage.agents(settings["worker"], settings["agents"], discovered)

        def apply_agents(latest):
            if latest["settings"]["agents"] == agents and latest["settings"]["web_urls"] == self.web_urls:
                return state_edit.SKIP
            latest["settings"].update(agents=deepcopy(agents), web_urls=deepcopy(self.web_urls))

        if self.root:
            await state_edit.edit_async(self, apply_agents, app=True)
        else:
            self.state["settings"].update(agents=agents, web_urls=deepcopy(self.web_urls))
        if self.root:
            await self.parts.projects.cleanup_project_runtime(self.root, self.state)
            await self.parts.chat.reconcile_schedules(self.root)
        self.parts.projects.ensure_project_map()
        self.parts.usage.finish_startup()

    initialize = _initialize

    def project_path(self, raw):
        root = normalize_project_root(raw)
        if not Path(root).is_dir():
            raise ValueError(server_text(None, "core_project_path_invalid"))
        return root

    def record_storage_error(self, err):
        self.storage_error = str(err)
        store_records(self.store).error("storage", str(err), project_root=self.root)
        try:
            (store_data_dir(self.store) / "storage_error.log").write_text(
                "".join(traceback.format_exception(err)), encoding="utf-8")
        except OSError:
            pass

    def _project_save_lock(self, root=None):
        target = self.root if root is None else root
        key = self._slot_key(target) if hasattr(self, "_slot_key") else target
        loop = asyncio.get_running_loop()
        by_root = self.__dict__.setdefault("_save_locks", weakref.WeakKeyDictionary()).setdefault(loop, {})
        return by_root.get(key) or by_root.setdefault(key, dict(lock=asyncio.Lock(), owner=None))

    @asynccontextmanager
    async def project_save_lock(self, root=None):
        with self.project_context(root):
            async with self.project_write_lock():
                yield

    @asynccontextmanager
    async def project_write_lock(self, root=None):
        entry = self._project_save_lock(root)
        caller = asyncio.current_task()
        if entry["owner"] is caller:
            yield
            return
        async with entry["lock"]:
            entry["owner"] = caller
            try:
                yield
            finally:
                entry["owner"] = None

    def _prepare_commit(self, candidate, *, older_revision=None, room_selection=False, hub_received=False, hub_post_id=None, touched=None):
        if getattr(self, 'older_state', None) and older_revision is None:
            raise OlderStateDetected(server_text(None, "core_older_state"))
        if older_revision is None and candidate["revision"] < self.state["revision"]:
            raise RevisionConflict(server_text(None, "storage_revision_changed"), disk_revision=self.state["revision"])
        candidate.pop("runtime_error", None)
        candidate.pop("startup_error", None)
        _merge_test_ref_reviews(self.state, candidate)
        shared_progress = (candidate["requests"] is self.state["requests"]
                           and candidate["runs"] is self.state["runs"])
        settled_progress = []
        if self.progress_buffer and not shared_progress:
            settled_progress = self.parts.chat.prepare_progress_commit(self.state, candidate)
        hub = hub_room(candidate)
        if hub and not hub_received:
            self.parts.hub.prepare_message_commit(self.state, candidate, hub["id"])
        active_slot = self.is_active_slot()
        viewed_room_id = candidate.get("active_room_id") if active_slot else None
        counted = _count_unread(self.state, candidate, viewed_room_id,
                                touched["rooms"] if touched else None)
        deferred = set()
        flash, sounds, decisions = attention_targets(
            self.state["messages"], candidate["messages"],
            self.state["proposals"], candidate["proposals"],
            hub_post_id,
            active_tasks=self.tasks,
            requests=candidate.get("requests") or (),
            relay_switching=self.relay_switching,
            deferred=deferred,
        )
        failure_rooms = {
            target_room_id(candidate["messages"], candidate["proposals"], identifier)
            for name, identifier in sounds
            if name == "failure"
        }
        failure_rooms.discard(None)
        failure_rooms.discard(viewed_room_id)
        if failure_rooms:
            for room in candidate.get("rooms", []):
                if room.get("id") in failure_rooms and not room.get("failure_unseen"):
                    room["failure_unseen"] = True
                    counted = True
        attention = flash and candidate["settings"].get("attention_flash", True) is not False
        revision = self.state["revision"]
        candidate["revision"] = max(revision + 1, candidate["revision"])
        selection_only = room_selection and older_revision is None and _selection_only(self.state, candidate)
        return dict(revision=revision, touched=touched, selection_only=selection_only, settled_progress=settled_progress,
                    hub=hub, active_slot=active_slot, counted=counted, attention=attention, sounds=sounds,
                    decisions=decisions, deferred=deferred)

    def _finalize_commit(self, candidate, prepared):
        previous_state = self.state
        self.current_slot().commit_state(candidate)
        if prepared["touched"]:
            state_edit.finish_save(self, prepared["touched"])
        else:
            self.current_slot().state = candidate
        self.parts.chat.clear_settled_progress(prepared["settled_progress"])
        self.parts.chat.queue_session_cleanup(previous_state, candidate)
        self.storage_error = None
        self.older_state = None
        snapshot = self.publish(emit_state=False) if prepared["selection_only"] else self.publish()
        if prepared["counted"] and not prepared["active_slot"]:
            self.notify_project_chats_changed()
        for name, identifier in prepared["sounds"]:
            self.notify_sound(name, identifier)
        if prepared["deferred"]:
            self.deferred_attention.update(prepared["deferred"])
        if prepared["attention"]:
            self.parts.window.request_attention()
        if prepared["decisions"]:
            for item in prepared["decisions"]:
                if item.get("kind") == "boundary":
                    for proposal in candidate.get("proposals") or ():
                        boundary = proposal.get("step_boundary") or {}
                        if item.get("id") in (boundary.get("token"), proposal.get("id")) and proposal.get("run_id"):
                            self.deferred_attention.discard(proposal["run_id"])
            items = _decision_notice_items(candidate, self.root, prepared["decisions"])
            self.parts.window.notify_decisions(items, settings=candidate.get("settings"))
        if prepared["hub"]:
            self.parts.hub.messages_saved(prepared["hub"]["id"])
        return snapshot

    def finish_deferred_attention(self, proposal_id, run_id, *, from_relay_switch=False, previous_question_id=None):
        had_deferred = bool(run_id) and run_id in self.deferred_attention
        if run_id:
            self.deferred_attention.discard(run_id)
        state = self.state
        proposal = next((p for p in state.get("proposals") or () if p.get("id") == proposal_id), None)
        if proposal is None or proposal.get("run_id") != run_id:
            if from_relay_switch:
                self.publish()
            return
        question = proposal.get("task_question")
        waiting = (
            is_action_proposal(proposal)
            and isinstance(question, dict)
            and question.get("state") == "waiting"
            and question.get("run_id") == run_id
        )
        if waiting:
            self.publish()
            question_id = question.get("message_id") or proposal["id"]
            if had_deferred and (not from_relay_switch or previous_question_id is None or question_id != previous_question_id):
                item = {
                    "kind": "question",
                    "room_id": proposal.get("room_id"),
                    "id": question_id,
                }
                self.parts.window.notify_decisions(
                    _decision_notice_items(state, self.root, [item]),
                    settings=state.get("settings"),
                )
        elif from_relay_switch:
            self.publish()
        if had_deferred and (state.get("settings") or {}).get("attention_flash", True) is not False:
            self.parts.window.request_attention()

    def notify_project_chats_changed(self, project_root=_CURRENT_ROOT):
        event = {"type": "PROJECT_CHATS_CHANGED"}
        root = self.root if project_root is _CURRENT_ROOT else project_root
        if root:
            event["project_root"] = root
        self.events.put(event)

    def notify_sound(self, name, identifier):
        if self.state["settings"].get("sound_muted") is False:
            self.events.put(dict(type="TASK_SOUND", name=name, id=identifier))
        room_id = target_room_id(self.state["messages"], self.state["proposals"], identifier)
        state, root = self.state, self.root
        self.parts.remote.notify_attention(name, find_room(state, room_id), root,
                                           lambda: self._notice_line(state, root, name, identifier))

    def _notice_line(self, state, root, name, identifier):
        def plan_title(proposal):
            prepared = self.plan_view_cache.get((proposal.get("project_root") or root, proposal.get("plan_path")))
            return prepared[3] if prepared else ""

        return notice_line(name, state["messages"], state["proposals"], identifier, plan_title)

    def _check_older_conflict(self, err, revision):
        if err.disk_revision is not None and err.disk_revision < revision:
            self.offer_older_state(err.disk_revision)
            raise OlderStateDetected(server_text(None, "core_older_state")) from err

    def _raise_reloaded_conflict(self, err):
        message = server_text(None, "core_state_reloaded")
        self.events.put({"type": "ERROR", "error": message})
        raise RevisionConflict(message) from err

    def _record_commit_error(self, err, quiet):
        if not quiet:
            self.record_storage_error(err)
            self.publish()

    def _write_commit(self, root, candidate, prepared, older_revision, deleted_room_ids):
        revision = prepared["revision"]
        try:
            if prepared["selection_only"]:
                self.store.save_room_selection(root, room_id=candidate["active_room_id"],
                    web_urls=candidate["settings"]["web_urls"], expected_revision=revision)
            elif deleted_room_ids:
                self.store.save_state(root, candidate, expected_revision=revision, deleted_room_ids=deleted_room_ids)
            elif older_revision is None:
                self.store.save_state(root, candidate, expected_revision=revision)
            else:
                self.store.save_state(root, candidate, expected_revision=older_revision, backup_older=True)
        except RevisionConflict as err:
            if err.disk_revision is not None and err.disk_revision < revision:
                raise
            return err, self.store.load_state(root, recover=False)

    def _complete_commit(self, disk, candidate, prepared, quiet):
        try:
            conflict = disk.result()
            if conflict:
                err, loaded = conflict
                self.apply_disk_state(loaded)
                self._raise_reloaded_conflict(err)
        except RevisionConflict as err:
            self._check_older_conflict(err, prepared["revision"])
            raise
        except OlderStateDetected:
            raise
        except (StoreError, OSError) as err:
            self._record_commit_error(err, quiet and not isinstance(err.__context__, RevisionConflict))
            raise
        return self._finalize_commit(candidate, prepared)

    def finish_pending_save(self):
        slot = self.current_slot()
        if getattr(slot, "editing", False):
            raise RuntimeError(server_text(None, "state_edit_awaited"))
        finish = getattr(slot, "finish_save", None)
        if finish:
            finish()

    def _start_commit(self, candidate, quiet, older_revision, options):
        self.finish_pending_save()
        slot = self.current_slot()
        root = self.root
        deleted_room_ids = options.pop("deleted_room_ids", ())
        prepared = self._prepare_commit(candidate, older_revision=older_revision, **options)
        disk = Future()
        result = Future()
        writer = None

        def write():
            nonlocal writer
            writer = threading.get_ident()
            try:
                disk.set_result(self._write_commit(root, candidate, prepared, older_revision, deleted_room_ids))
            except BaseException as err:
                disk.set_exception(err)
            finally:
                writer = None

        def finish():
            if writer == threading.get_ident():
                raise RuntimeError(server_text(None, "state_edit_awaited"))
            slot.finish_save = None
            try:
                result.set_result(self._complete_commit(disk, candidate, prepared, quiet))
            except BaseException as err:
                result.set_exception(err)

        slot.finish_save = finish
        return write, result

    def commit(self, candidate, quiet=False, *, older_revision=None, **options):
        write, result = self._start_commit(candidate, quiet, older_revision, options)
        write()
        self.finish_pending_save()
        return result.result()

    async def commit_async(self, candidate, quiet=False, *, older_revision=None, **options):
        async with self.project_save_lock():
            write, result = self._start_commit(candidate, quiet, older_revision, options)
            try:
                running = asyncio.get_running_loop().run_in_executor(None, copy_context().run, write)
            except BaseException:
                self.current_slot().finish_save = None
                raise
            try:
                await asyncio.shield(running)
            except asyncio.CancelledError:
                while not running.done():
                    try:
                        await asyncio.shield(running)
                    except asyncio.CancelledError:
                        continue
                raise
            finally:
                if not result.done():
                    self.finish_pending_save()
            return result.result()

    def flush_owners(self, change=None, *, rooms=()):
        self.finish_pending_save()
        has_pending = bool(self.pending_owners or self.pending_results)
        if not has_pending and change is None:
            return
        project, pending_rooms = state_edit.pending_scopes(self)
        all_rooms = (*pending_rooms, *rooms)

        def apply(state):
            if change is not None:
                result = change(state)
                if not has_pending and result is state_edit.SKIP:
                    return state_edit.SKIP
            return None

        state_edit.edit(self, apply, project=project or not all_rooms, rooms=all_rooms)
        if not has_pending:
            return
        results = list(self.pending_results.values())
        self.pending_owners.clear()
        self.pending_results.clear()
        self.parts.task_execution.settle_saved_results(results)

    async def flush_owners_async(self):
        async with self.project_save_lock():
            if not self.pending_owners and not self.pending_results:
                return
            project, rooms = state_edit.pending_scopes(self)
            owners = self.pending_owners.copy()
            pending = self.pending_results.copy()
            taken = {}

            def save(state):
                for key in pending:
                    if key in self.pending_results:
                        taken[key] = self.pending_results.pop(key)

            try:
                await state_edit.edit_async(self, save, project=project or not rooms, rooms=rooms)
            except BaseException:
                for key, value in taken.items():
                    self.pending_results.setdefault(key, value)
                raise
            for key, value in owners.items():
                if self.pending_owners.get(key) is value:
                    self.pending_owners.pop(key, None)
            await self.parts.task_execution.settle_saved_results_async(list(taken.values()))

    def assert_ready(self):
        if not self.root or not self.state["settings"]["worker"]:
            raise ValueError(server_text(None, "core_setup_required"))
        if self.storage_error:
            raise StoreError(server_text(None, "core_save_blocked"))
