# -*- coding: utf-8 -*-
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import threading
from copy import deepcopy
from pathlib import Path
import traceback
import weakref

from ..texts import server_text
from ..conversation.desk_memory import preload_frequent_entries

from ..storage.store import (COLLECTIONS, StoreError, RevisionConflict, OlderStateDetected, normalize_project_root,
                     normalize_web_urls, SCHEMA_VERSION, normalize_web_names, normalize_text_scale)
from ..project.project_lock import ProjectLocked, project_access
from ..project.rooms_state import find_room, hub_room
from ..message_rules import is_final_reply
from .shell.attention_targets import attention_targets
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


def _count_unread(previous, candidate, viewed_room_id, room_ids=None):
    all_rooms = {r["id"]: r for r in candidate.get("rooms", [])}
    viewed = all_rooms.get(viewed_room_id)
    if viewed is not None and viewed.get("unread"):
        viewed["unread"] = 0
    rooms = {i: all_rooms[i] for i in (all_rooms if room_ids is None else room_ids) if i in all_rooms}
    if not rooms:
        return False
    before = {m["id"]: m for m in previous.get("messages", []) if m.get("room_id") in rooms}
    counted = False
    for message in candidate.get("messages", []):
        room = rooms.get(message.get("room_id"))
        if room is None or message.get("deleted_at") or not (message.get("remote") or is_final_reply(message)):
            continue
        old = before.get(message["id"])
        if old is not None and not old.get("progress") and old.get("status") == "completed":
            continue
        room["last_message_at"] = message["created_at"]
        if room["id"] != viewed_room_id:
            room["unread"] = room.get("unread", 0) + 1
            counted = True
    return counted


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
        settings["pc_name"] = self.store.records.pc()["name"]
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
        self.state["settings"]["pc_name"] = self.store.records.pc()["name"]
        self.state["settings"]["pc_id"] = self.store.records.pc_id()
        settings = self.state["settings"]
        if settings.get("desk_memory") is True:
            preload_frequent_entries(self.store.data_dir, settings.copy())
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
            self.parts.projects.cleanup_project_runtime(self.root, self.state)
        self.parts.projects.ensure_project_map()

    initialize = _initialize

    def project_path(self, raw):
        root = normalize_project_root(raw)
        if not Path(root).is_dir():
            raise ValueError(server_text(None, "core_project_path_invalid"))
        return root

    def record_storage_error(self, err):
        self.storage_error = str(err)
        self.store.records.error("storage", str(err), project_root=self.root)
        try:
            (self.store.data_dir / "storage_error.log").write_text(
                "".join(traceback.format_exception(err)), encoding="utf-8")
        except OSError:
            pass

    def _project_save_lock(self, root=None):
        target = self.root if root is None else root
        key = self._slot_key(target) if hasattr(self, "_slot_key") else target
        loop = asyncio.get_running_loop()
        locks = getattr(self, "_save_locks", None)
        if locks is None:
            locks = weakref.WeakKeyDictionary()
            self._save_locks = locks
        by_root = locks.get(loop)
        if by_root is None:
            by_root = {}
            locks[loop] = by_root
        entry = by_root.get(key)
        if entry is None:
            entry = dict(lock=asyncio.Lock(), owner=None)
            by_root[key] = entry
        return entry

    @asynccontextmanager
    async def project_save_lock(self, root=None):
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

    def _prepare_commit(self, candidate, *, older_revision=None, room_selection=False, hub_received=False, hub_post_id=None):
        if getattr(self, 'older_state', None) and older_revision is None:
            raise OlderStateDetected(server_text(None, "core_older_state"))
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
        counted = _count_unread(self.state, candidate, candidate.get("active_room_id") if active_slot else None,
                                getattr(self, 'unread_rooms', None))
        flash, sounds, decisions = attention_targets(self.state["messages"], candidate["messages"],
                                                     self.state["proposals"], candidate["proposals"], hub_post_id)
        attention = flash and candidate["settings"].get("attention_flash", True) is not False
        revision = self.state["revision"]
        candidate["revision"] = max(revision + 1, candidate["revision"])
        selection_only = room_selection and older_revision is None and _selection_only(self.state, candidate)
        return dict(revision=revision, selection_only=selection_only, settled_progress=settled_progress,
                    hub=hub, active_slot=active_slot, counted=counted, attention=attention, sounds=sounds,
                    decisions=decisions)

    def _finalize_commit(self, candidate, prepared):
        previous_state = self.state
        self.state = candidate
        self.parts.chat.clear_settled_progress(prepared["settled_progress"])
        self.parts.chat.queue_session_cleanup(previous_state, candidate)
        self.storage_error = None
        self.older_state = None
        snapshot = self.publish(emit_state=False) if prepared["selection_only"] else self.publish()
        if prepared["counted"] and not prepared["active_slot"]:
            self.events.put({"type": "PROJECT_CHATS_CHANGED"})
        for name, identifier in prepared["sounds"]:
            self.notify_sound(name, identifier)
        if prepared["attention"]:
            self.parts.window.request_attention()
        if prepared["decisions"]:
            project_root = str(self.root or "")
            items = [
                {
                    **item,
                    "project_root": project_root,
                    "room_title": (find_room(candidate, item.get("room_id")) or {}).get("title") or "",
                }
                for item in prepared["decisions"]
            ]
            self.parts.window.notify_decisions(items, settings=candidate.get("settings"))
        if prepared["hub"]:
            self.parts.hub.messages_saved(prepared["hub"]["id"])
        return snapshot

    def notify_sound(self, name, identifier):
        if self.state["settings"].get("sound_muted") is False:
            self.events.put(dict(type="TASK_SOUND", name=name, id=identifier))

    def commit(self, candidate, quiet=False, *, older_revision=None, room_selection=False, hub_received=False, hub_post_id=None):
        prepared = self._prepare_commit(candidate, older_revision=older_revision,
                                        room_selection=room_selection, hub_received=hub_received, hub_post_id=hub_post_id)
        revision = prepared["revision"]
        try:
            if prepared["selection_only"]:
                self.store.save_room_selection(self.root, room_id=candidate["active_room_id"],
                    web_urls=candidate["settings"]["web_urls"], expected_revision=revision)
            elif older_revision is None:
                self.store.save_state(self.root, candidate, expected_revision=revision)
            else:
                self.store.save_state(self.root, candidate, expected_revision=older_revision, backup_older=True)
        except RevisionConflict as err:
            if err.disk_revision is not None and err.disk_revision < revision:
                self.offer_older_state(err.disk_revision)
                raise OlderStateDetected(server_text(None, "core_older_state")) from err
            try:
                self.reload_from_disk()
            except OlderStateDetected:
                raise
            except (StoreError, OSError) as load_error:
                self.record_storage_error(load_error)
                self.publish()
                raise
            message = server_text(None, "core_state_reloaded")
            self.events.put({"type": "ERROR", "error": message})
            raise RevisionConflict(message) from err
        except ValueError:
            raise
        except (StoreError, OSError) as err:
            if not quiet:
                self.record_storage_error(err)
                self.publish()
            raise
        return self._finalize_commit(candidate, prepared)

    async def commit_async(self, candidate, quiet=False, *, older_revision=None, room_selection=False, hub_received=False):
        async with self.project_save_lock():
            prepared = self._prepare_commit(candidate, older_revision=older_revision,
                                            room_selection=room_selection, hub_received=hub_received)
            revision = prepared["revision"]
            try:
                if prepared["selection_only"]:
                    await self.store.save_room_selection_async(
                        self.root, room_id=candidate["active_room_id"],
                        web_urls=candidate["settings"]["web_urls"], expected_revision=revision)
                elif older_revision is None:
                    await self.store.save_state_async(self.root, candidate, expected_revision=revision)
                else:
                    await self.store.save_state_async(
                        self.root, candidate, expected_revision=older_revision, backup_older=True)
            except RevisionConflict as err:
                if err.disk_revision is not None and err.disk_revision < revision:
                    self.offer_older_state(err.disk_revision)
                    raise OlderStateDetected(server_text(None, "core_older_state")) from err
                try:
                    await self.reload_from_disk_async()
                except OlderStateDetected:
                    raise
                except (StoreError, OSError) as load_error:
                    self.record_storage_error(load_error)
                    self.publish()
                    raise
                message = server_text(None, "core_state_reloaded")
                self.events.put({"type": "ERROR", "error": message})
                raise RevisionConflict(message) from err
            except ValueError:
                raise
            except (StoreError, OSError) as err:
                if not quiet:
                    self.record_storage_error(err)
                    self.publish()
                raise
            return self._finalize_commit(candidate, prepared)

    def flush_owners(self):
        if not self.pending_owners and not self.pending_results:
            return
        project, rooms = state_edit.pending_scopes(self)
        state_edit.edit(self, lambda state: None, project=project or not rooms, rooms=rooms)
        results = [deepcopy(result) for result in self.pending_results.values() if result.get("kind") == "task"]
        self.pending_owners.clear()
        self.pending_results.clear()
        self.parts.plan_records.apply_board_updates(results)
        if any(result.get("process_ended") for result in results):
            self.parts.projects.cleanup_expired_runtime(self.root, self.state)

    async def flush_owners_async(self):
        if not self.pending_owners and not self.pending_results:
            return
        project, rooms = state_edit.pending_scopes(self)
        await state_edit.edit_async(self, lambda state: None, project=project or not rooms, rooms=rooms)
        results = [deepcopy(result) for result in self.pending_results.values() if result.get("kind") == "task"]
        self.pending_owners.clear()
        self.pending_results.clear()
        self.parts.plan_records.apply_board_updates(results)
        if any(result.get("process_ended") for result in results):
            self.parts.projects.cleanup_expired_runtime(self.root, self.state)

    def assert_ready(self):
        if not self.root or not self.state["settings"]["worker"]:
            raise ValueError(server_text(None, "core_setup_required"))
        if self.storage_error:
            raise StoreError(server_text(None, "core_save_blocked"))
