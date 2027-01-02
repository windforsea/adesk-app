# -*- coding: utf-8 -*-
from __future__ import annotations

from ... import fileio
from ...conversation import request_states
from ...texts import server_text
from ...project.project_lock import project_access

import asyncio
import re
from copy import deepcopy
from pathlib import Path
import uuid

from ...conversation.basics import all_requests, all_runs, has_requests
from ...plan.proposals_state import all_proposals
from ...project import project_map
from ...task.locks_state import has_locks
from ...storage import runtime_retention
from ...storage.attachments import AttachmentStore
from ...storage.state_copy import copy_state
from ...project.computer_project import is_computer_project
from ...project.rooms_state import find_room, insert_room
from ...storage.store import DamagedStateError, StoreError, normalize_project_root, validate_settings
from ...storage.store_settings import get_settings, set_state_settings, setting_value, state_revision, state_settings
from ..core import now_iso
from .. import state_edit
from .projects_cleanup import ProjectsCleanupMixin
from .projects_listing import ProjectsListingMixin
from .room_reap import owner_cleanup_unsettled


class ProjectsPart(ProjectsCleanupMixin, ProjectsListingMixin):
    PART_DEPENDENCIES = ("chat", "git", "hub", "plan_records", "rooms", "settings", "usage")

    def __init__(self, core, parts):
        self.core = core
        self.parts = parts
        self.project_git_statuses = {}
        self.runtime_cleanup_started = {}
        self.memory_expiration_started = False
        self.switch_lock = asyncio.Lock()

    def _slot_initialized(self, root) -> bool:
        if not hasattr(self.core, 'slot'):
            return False
        slot = self.core.slot(root, create=False)
        return bool(slot is not None and isinstance(slot.state, dict) and has_requests(slot.state))

    def slot_busy(self, root) -> bool:
        if not self._slot_initialized(root):
            return False
        if self.core.retain_project_lock(root):
            return True
        state = self.core.slot_state(root)
        if not isinstance(state, dict):
            return False
        return any(r.get("status") in request_states.ACTIVE for r in all_runs(state))

    async def switch_target_state(self, target_root):
        disk_state = None
        if not self.slot_busy(target_root):
            with self.core.project_context(target_root):
                disk_state = await self.core.load_project_state_async(target_root)
            block = self.project_switch_block(allow_busy=True)
            if block:
                raise RuntimeError(block)
        if self.slot_busy(target_root):
            with self.core.project_context(target_root):
                state = self.core.snapshot()
                await self.cleanup_project_runtime(target_root, state)
                return state
        if disk_state is None:
            with self.core.project_context(target_root):
                disk_state = await self.core.load_project_state_async(target_root)
        previous_state = self.core.slot_state(target_root) if self._slot_initialized(target_root) else None
        slot_state = None
        if previous_state is not None:
            with self.core.project_context(target_root):
                slot_state = self.core.snapshot()
        with self.core.project_context(target_root):
            if slot_state is not None and state_revision(slot_state) >= state_revision(disk_state):
                await self.cleanup_project_runtime(target_root, slot_state)
                return slot_state
            await self.cleanup_project_runtime(target_root, disk_state)
            return disk_state

    async def _inspect_project_state(self, root):
        if root == self.core.root or self.slot_busy(root):
            with self.core.project_context(root):
                await self.core.flush_owners_async()
                return self.core.snapshot()
        if self._slot_initialized(root):
            with self.core.project_context(root):
                await self.core.flush_owners_async()
        return self.core.store.load_state(root, recover=False)

    def _project_chat_settings(self, target_root, target_baseline, discovered):
        from ...storage.store_settings import app_settings
        settings = app_settings(state_settings(target_baseline), state_settings(self.core.state))
        settings.pop("deleted_at", None)
        worker = (self.core.operator_name or setting_value(self.core.state, "worker")
                  or setting_value(target_baseline, "worker") or server_text(settings, "default_user_name"))
        settings.update(worker=worker, project_root=target_root,
                        pc_name=self.core.store.records.pc()["name"],
                        pc_id=self.core.store.records.pc_id(),
                        agents=self.parts.usage.agents(worker, settings.get("agents", []), discovered),
                        operator_name=worker,
                        web_urls=deepcopy(self.core.web_urls), text_scale=self.core.text_scale)
        validate_settings(settings)
        return settings

    def _project_chat_candidate(self, target_root, target_baseline, discovered):
        settings = self._project_chat_settings(target_root, target_baseline, discovered)
        candidate = copy_state(target_baseline)
        set_state_settings(candidate, settings)
        return settings, candidate

    def ensure_project_map(self):
        if not self.core.root:
            return
        try:
            project_map.ensure_skeleton(self.core.root)
        except OSError as err:
            self.core.events.put({"type": "ERROR", "error": server_text(None, "project_map_create_failed", filename=project_map.MAP_NAME, detail=err)})

    def get_project_map(self, known_version=None):
        return self.core.call(self._get_project_map(known_version))

    async def _get_project_map(self, known_version=None):
        root = self.core.root
        if not root:
            return {"ok": True, "map": None}
        current = await asyncio.to_thread(project_map.view_version, root)
        if current is not None and isinstance(known_version, str) and known_version == current:
            return {"ok": True, "unchanged": True, "version": current}
        data = await asyncio.to_thread(project_map.view, root)
        return {"ok": True, "map": data, "version": current}

    def create_project_chat(self, payload):
        return self.core.call(self._create_project_chat(payload))

    async def _create_project_chat(self, payload):
        if not isinstance(payload, dict):
            raise ValueError(server_text(None, "project_payload_object"))
        action_id = payload.get("action_id")
        if not isinstance(action_id, str) or not re.fullmatch(r"[0-9a-fA-F]{32}", action_id):
            raise ValueError(server_text(None, "project_action_id_invalid"))
        action_id = action_id.lower()

        raw_root = payload.get("project_root")
        if not raw_root:
            raise ValueError(server_text(None, "project_root_required"))
        target_root = self.core.project_path(raw_root)
        discovered = await self.parts.usage.discover_agents()

        async with self.switch_lock, self.core.project_write_lock(target_root):
            switching = (target_root != self.core.root)
            block = self.project_switch_block(allow_busy=True) if switching else None
            if block:
                raise RuntimeError(block)
            if switching and self.core.root:
                self.core.assert_ready()

            with project_access(self.core, target_root):
                if switching:
                    target_baseline = await self.switch_target_state(target_root)
                else:
                    target_baseline = self.core.snapshot()
                get_settings(target_baseline).pop("deleted_at", None)
                await self.cleanup_project_runtime(target_root, target_baseline)

                existing_room = next((r for r in target_baseline.get("rooms", []) if r.get("creation_action_id") == action_id), None)
                if existing_room is not None:
                    if existing_room.get("deleted_at") is not None:
                        raise ValueError(server_text(None, "project_room_deleted_action_id"))
                    if "title" in payload and payload["title"] is not None and str(payload["title"]).strip() != "":
                        req_title = str(payload["title"]).strip()
                        if req_title != existing_room.get("title"):
                            raise ValueError(server_text(None, "project_room_renamed_action_id"))
                    if switching:
                        settings, candidate = self._project_chat_candidate(target_root, target_baseline, discovered)
                        candidate["active_room_id"] = existing_room["id"]

                        await self._save_project_chat(target_root, target_baseline, candidate, settings, switching)
                    else:
                        if self.core.state.get("active_room_id") != existing_room["id"]:
                            candidate = copy_state(self.core.state)
                            candidate["active_room_id"] = existing_room["id"]
                            await state_edit.put_async(self.core, candidate, app=True, project=True)
                    self.ensure_project_map()
                    self.core.startup_error = None
                    if switching:
                        self.parts.hub.schedule_project(target_root)
                    self.core.notify_project_chats_changed(target_root)
                    return {"ok": True, "project_root": target_root, "room_id": existing_room["id"]}

                if switching:
                    if any(r.get("creation_action_id") == action_id for r in self.core.state.get("rooms", [])):
                        raise ValueError(server_text(None, "project_other_action_id"))
                for other_root in self.core.store.records.pc().get("recent_projects", []):
                    if other_root == target_root:
                        continue
                    if hasattr(self.core, 'has_slot') and self.core.has_slot(other_root):
                        slot_rooms = (self.core.slot_state(other_root) or {}).get("rooms", [])
                        if any(r.get("creation_action_id") == action_id for r in slot_rooms):
                            raise ValueError(server_text(None, "project_other_action_id"))
                    sf = self.core.store.state_path(other_root)
                    if sf.is_file():
                        data = fileio.read_json(sf)
                        if isinstance(data, dict) and any(r.get("creation_action_id") == action_id for r in data.get("rooms", [])):
                            raise ValueError(server_text(None, "project_other_action_id"))

                settings, candidate = self._project_chat_candidate(target_root, target_baseline, discovered)

                room_id = uuid.uuid4().hex
                title = str(payload.get("title") or server_text(None, "project_new_room")).strip() or server_text(None, "project_new_room")
                new_room = {
                    "id": room_id,
                    "title": title,
                    "project_root": target_root,
                    "participants": [],
                    "mode": "mention",
                    "max_turns": 1,
                    "created_at": now_iso(),
                    "creation_action_id": action_id,
                }
                from ...project.room_recipient import default_recipient
                recipient = default_recipient(settings)
                if recipient is not None:
                    new_room["recipient"] = recipient
                insert_room(candidate, new_room)

                await self._save_project_chat(target_root, target_baseline, candidate, settings, switching,
                                              rooms=[room_id])

                self.ensure_project_map()
                self.core.startup_error = None
                if switching:
                    self.parts.hub.schedule_project(target_root)
                self.core.notify_project_chats_changed(target_root)
                return {"ok": True, "project_root": target_root, "room_id": room_id}

    async def _save_project_chat(self, target_root, baseline, candidate, settings, switching, *,
                                 rooms=(), record_error=False):
        previous_root = self.core.root
        if switching:
            self.core.root = target_root
            self.core.state = baseline
            state_edit.reloaded(self.core)
        try:
            await state_edit.put_async(self.core, candidate, app=True, project=True, rooms=rooms)
        except BaseException:
            if switching:
                self.core.root = previous_root
            raise
        try:
            self.core.store.save_settings(settings)
        except StoreError as err:
            if switching:
                self.core.root = previous_root
                if record_error:
                    self.core.record_storage_error(err)
                self.core.publish()
            raise

        if switching:
            await self.parts.chat.reconcile_schedules(target_root)

    async def open_linked_room(self, payload):
        room_id = payload.get("room_id")
        if isinstance(room_id, str) and room_id:
            try:
                return await self._select_project_chat(dict(project_root=payload["project_root"], room_id=room_id))
            except ValueError:
                pass
        request = dict(project_root=payload["project_root"], title=payload.get("title"), action_id=payload["action_id"])
        try:
            return await self._create_project_chat(request)
        except ValueError as err:
            if str(err) != server_text(None, "project_room_deleted_action_id"):
                raise
        return await self._create_project_chat(dict(request, action_id=uuid.uuid4().hex))

    def select_project_chat(self, payload):
        return self.core.call(self._select_project_chat(payload))

    def _selection_target(self, payload):
        if not isinstance(payload, dict):
            raise ValueError(server_text(None, "project_payload_object"))
        raw_root = payload.get("project_root")
        if not raw_root:
            raise ValueError(server_text(None, "project_root_required"))
        target_root = self.core.project_path(raw_root)

        room_id = payload.get("room_id")
        if not isinstance(room_id, str) or not room_id.strip():
            raise ValueError(server_text(None, "project_room_id_required"))
        return target_root, room_id

    async def _select_project_chat(self, payload):
        target_root, room_id = self._selection_target(payload)
        discovered = await self.parts.usage.discover_agents() if target_root != self.core.root else None

        async with self.switch_lock:
            return await self._select_project_chat_locked(target_root, room_id, discovered=discovered)

    async def _select_project_chat_locked(self, target_root, room_id, *, discovered=None):
        switching = (target_root != self.core.root)
        if switching and discovered is None:
            discovered = await self.parts.usage.discover_agents()
        block = self.project_switch_block(allow_busy=True) if switching else None
        if block:
            raise RuntimeError(block)
        if self.core.root and switching:
            self.core.assert_ready()

        async with self.core.project_write_lock(target_root):
            return await self._save_selection(target_root, room_id, switching, discovered)

    async def _save_selection(self, target_root, room_id, switching, discovered):
        with project_access(self.core, target_root):
            if switching:
                target_baseline = await self.switch_target_state(target_root)
            else:
                target_baseline = self.core.state

            if switching:
                await self.cleanup_project_runtime(target_root, target_baseline)
            room = find_room(target_baseline, room_id)
            if room is None:
                raise ValueError(server_text(None, "project_room_not_found", room_id=room_id))
            if room.get("deleted_at") is not None:
                raise ValueError(server_text(None, "project_room_deleted_select", room_id=room_id))

            if switching:
                settings, candidate = self._project_chat_candidate(target_root, target_baseline, discovered)
                candidate["active_room_id"] = room_id

                await self._save_project_chat(target_root, target_baseline, candidate, settings, switching,
                                              record_error=True)
            else:
                from .room_selection import selection_candidate
                candidate = selection_candidate(target_baseline, room_id, self.core.web_urls)
                state_settings(candidate)["web_urls"] = deepcopy(self.core.web_urls)
                published = await state_edit.put_async(self.core, candidate, app=True, project=True, room_selection=True)
                await self.cleanup_project_runtime(target_root, self.core.state)

            self.ensure_project_map()
            self.core.startup_error = None
            if switching:
                self.parts.hub.schedule_project(target_root)
            state = None
            if not switching and state_revision(published) == state_revision(self.core.state) and not published.get("startup_error"):
                state = published
            if state is None:
                state = self.core.public_snapshot()
            return {"ok": True, "project_root": target_root, "room_id": room_id,
                    "state": state}

    async def _wait_cleanup_thread(self, norm_root):
        lock = getattr(self.core, "runtime_cleanup_lock", None)
        threads = getattr(self.core, "runtime_cleanup_threads", None)
        if lock is None or threads is None:
            return
        while True:
            with lock:
                thread = threads.get(norm_root)
            if thread is None or not thread.is_alive():
                return
            await asyncio.to_thread(thread.join)

    def delete_project(self, project_root, delete_all=False):
        return self.core.call(self._delete_project(project_root, delete_all))

    async def _delete_project(self, project_root, delete_all=False):
        if not project_root:
            raise ValueError(server_text(None, "project_root_absolute_required"))
        norm_root = normalize_project_root(project_root)
        if is_computer_project(norm_root, self.core.store.data_dir):
            raise ValueError(server_text(None, "project_computer_delete"))

        async with self.switch_lock, self.core.project_write_lock(norm_root):
            if self.parts.hub.retains_project(norm_root):
                raise RuntimeError(server_text(get_settings(self.core.state), "hub_disconnect_before_delete"))
            await self.core.flush_owners_async()
            slot = self.core.slot(norm_root, create=False) if hasattr(self.core, 'slot') else None
            if self.core.storage_error or (slot is not None and slot.storage_error):
                raise StoreError(server_text(None, "project_delete_storage_failed"))

            pool = getattr(self.core.runner, "connections", None)
            if pool:
                await pool.close(root=norm_root)
            state_path = self.core.store.state_path(norm_root)
            if not state_path.is_file():
                pc = self.core.store.records.pc()
                if delete_all is True or norm_root not in pc.get("recent_projects", []):
                    raise ValueError(server_text(None, "project_saved_state_missing", project_root=norm_root))
                if hasattr(self.core, 'discard_slot'):
                    self.core.discard_slot(norm_root)
                self.core.store.records.save_pc(dict(recent_projects=[r for r in pc.get("recent_projects", []) if r != norm_root]))
                self.core.notify_project_chats_changed(None)
                return {"ok": True, "project_root": norm_root}

            chat = state_path.parent

            def deletion_target():
                if (fileio.is_link(chat.parent) or fileio.is_link(chat)
                        or chat.resolve() != Path(norm_root).resolve() / "adk" / "chat"):
                    raise ValueError(server_text(None, "project_outside_chat_delete"))
                return chat.parent if delete_all is True else chat

            deletion_target()

            damaged = False
            state = None
            with project_access(self.core, norm_root):
                try:
                    state = await self._inspect_project_state(norm_root)
                except DamagedStateError:
                    damaged = True
                if not damaged:
                    if (slot and slot.tasks) or any(r.get("status") in request_states.ACTIVE for r in all_runs(state)):
                        raise RuntimeError(server_text(None, "project_delete_run_active"))

                    if slot and slot.pending_owners:
                        raise RuntimeError(server_text(None, "project_delete_process_unresolved"))
                    if any(owner_cleanup_unsettled(req.get("process_owner")) for req in all_requests(state)):
                        raise RuntimeError(server_text(None, "project_delete_process_unresolved"))

                    if has_locks(state):
                        raise RuntimeError(server_text(None, "project_delete_task_locked"))

                    if any(p.get("status") in ("pending", "approved", "running") for p in all_proposals(state)):
                        raise RuntimeError(server_text(None, "project_delete_proposal_active"))

            if damaged:
                if hasattr(self.core, 'discard_slot'):
                    self.core.discard_slot(norm_root)
                await self._wait_cleanup_thread(norm_root)
                if norm_root == self.core.root:
                    raise RuntimeError(server_text(None, "project_changed_reopen"))
                runtime_retention.remove_tree(deletion_target())
                pc = self.core.store.records.pc()
                self.core.store.records.save_pc(dict(recent_projects=[r for r in pc.get("recent_projects", []) if r != norm_root]))
                self.core.notify_project_chats_changed(None)
                return {"ok": True, "project_root": norm_root}

            if norm_root == self.core.root:
                block = self.project_switch_block()
                if block:
                    raise RuntimeError(block)
                listing = await self._list_project_chats(neighbor_of=norm_root)
                projects = [p for p in listing["projects"]
                            if not p.get("computer") and (p["project_root"] == norm_root or not p.get("error"))]
                index = next((i for i, project in enumerate(projects) if project["project_root"] == norm_root), None)
                if index is not None:
                    target = projects[index + 1] if index + 1 < len(projects) else projects[index - 1] if index else None
                else:
                    target = projects[0] if projects else None
                if target:
                    if target["rooms"]:
                        selection = self._selection_target(dict(project_root=target["project_root"], room_id=target["rooms"][0]["id"]))
                        await self._select_project_chat_locked(*selection)
                    else:
                        await self.parts.settings.save_settings_locked(dict(project_root=target["project_root"]))
                    if hasattr(self.core, 'discard_slot'):
                        self.core.discard_slot(norm_root)
                else:
                    settings = deepcopy(state_settings(self.core.state))
                    settings["project_root"] = ""
                    self.core.store.save_settings(settings)
                    if hasattr(self.core, 'discard_slot'):
                        self.core.discard_slot(norm_root)
                    elif self.core.project_lock is not None:
                        self.core.project_lock.release()
                        self.core.project_lock = None
                    self.core.root = None
                    self.core.state = self.core.store._new_state("")
                    set_state_settings(self.core.state, settings)
                    self.core.publish()
            elif hasattr(self.core, 'discard_slot'):
                self.core.discard_slot(norm_root)
            await self._wait_cleanup_thread(norm_root)
            if norm_root == self.core.root:
                raise RuntimeError(server_text(None, "project_changed_reopen"))
            previous_state = copy_state(state)
            for room in state.get("rooms", []):
                if room.get("deleted_at") is None:
                    room["deleted_at"] = now_iso()
            runtime_retention.remove_tree(deletion_target())
            self.parts.chat.queue_session_cleanup(previous_state, state)
            pc = self.core.store.records.pc()
            self.core.store.records.save_pc(dict(recent_projects=[r for r in pc.get("recent_projects", []) if r != norm_root]))
            self.core.notify_project_chats_changed(None)

            return {"ok": True, "project_root": norm_root}

    def project_switch_block(self, root=None, *, allow_busy=False):
        if allow_busy:
            return self.core.switch_project_block(root)
        return self.core.state_recovery_block(root) or self.core.switch_project_block(root)
