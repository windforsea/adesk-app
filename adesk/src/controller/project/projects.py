# -*- coding: utf-8 -*-
from __future__ import annotations

from ...conversation import request_states
from ...texts import server_text
from ...project.project_lock import project_access

import asyncio
import json
import re
import shutil
from copy import deepcopy
from pathlib import Path
import uuid

from ...conversation.basics import all_requests, all_runs, has_requests
from ...plan.proposals_state import all_proposals
from ...project import project_map
from ...task.locks_state import has_locks
from ...storage.attachments import AttachmentStore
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
                self.cleanup_project_runtime(target_root, state)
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
                self.cleanup_project_runtime(target_root, slot_state)
                return slot_state
            self.cleanup_project_runtime(target_root, disk_state)
            return disk_state

    def _inspect_project_state(self, root):
        if root == self.core.root or self.slot_busy(root):
            with self.core.project_context(root):
                self.core.flush_owners()
                return self.core.snapshot()
        if self._slot_initialized(root):
            with self.core.project_context(root):
                self.core.flush_owners()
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

    def ensure_project_map(self):
        if not self.core.root:
            return
        try:
            project_map.ensure_skeleton(self.core.root)
        except OSError as err:
            self.core.events.put({"type": "ERROR", "error": server_text(None, "project_map_create_failed", filename=project_map.MAP_NAME, detail=err)})

    def get_project_map(self):
        return self.core.call(self._get_project_map())

    async def _get_project_map(self):
        if not self.core.root:
            return {"ok": True, "map": None}
        return {"ok": True, "map": await asyncio.to_thread(project_map.view, self.core.root)}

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

        async with self.switch_lock:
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
                self.cleanup_project_runtime(target_root, target_baseline)

                existing_room = next((r for r in target_baseline.get("rooms", []) if r.get("creation_action_id") == action_id), None)
                if existing_room is not None:
                    if existing_room.get("deleted_at") is not None:
                        raise ValueError(server_text(None, "project_room_deleted_action_id"))
                    if "title" in payload and payload["title"] is not None and str(payload["title"]).strip() != "":
                        req_title = str(payload["title"]).strip()
                        if req_title != existing_room.get("title"):
                            raise ValueError(server_text(None, "project_room_renamed_action_id"))
                    if switching:
                        settings = self._project_chat_settings(target_root, target_baseline, discovered)
                        candidate = deepcopy(target_baseline)
                        set_state_settings(candidate, settings)
                        state_settings(candidate)["web_urls"] = deepcopy(self.core.web_urls)
                        candidate["active_room_id"] = existing_room["id"]

                        previous_state, previous_root = self.core.state, self.core.root
                        self.core.root = target_root
                        self.core.state = target_baseline
                        state_edit.reloaded(self.core)
                        try:
                            state_edit.put(self.core, candidate, app=True, project=True)
                        except BaseException:
                            self.core.state = target_baseline
                            self.core.root = previous_root
                            self.core.state = previous_state
                            raise
                        try:
                            self.core.store.save_settings(settings)
                        except StoreError:
                            self.core.root = previous_root
                            self.core.state = previous_state
                            self.core.publish()
                            raise
                    else:
                        if self.core.state.get("active_room_id") != existing_room["id"]:
                            candidate = deepcopy(self.core.state)
                            candidate["active_room_id"] = existing_room["id"]
                            state_edit.put(self.core, candidate, app=True, project=True)
                    self.ensure_project_map()
                    self.core.startup_error = None
                    if switching:
                        self.parts.hub.schedule_project(target_root)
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
                        try:
                            data = json.loads(sf.read_text(encoding="utf-8", errors="replace"))
                        except (OSError, ValueError):
                            continue
                        if isinstance(data, dict) and any(r.get("creation_action_id") == action_id for r in data.get("rooms", [])):
                            raise ValueError(server_text(None, "project_other_action_id"))

                settings = self._project_chat_settings(target_root, target_baseline, discovered)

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
                candidate = deepcopy(target_baseline)
                set_state_settings(candidate, settings)
                state_settings(candidate)["web_urls"] = deepcopy(self.core.web_urls)
                insert_room(candidate, new_room)

                previous_state, previous_root = self.core.state, self.core.root
                if switching:
                    self.core.root = target_root
                    self.core.state = target_baseline
                    state_edit.reloaded(self.core)
                try:
                    state_edit.put(self.core, candidate, app=True, project=True, rooms=[room_id])
                except BaseException:
                    if switching:
                        self.core.state = target_baseline
                        self.core.root = previous_root
                        self.core.state = previous_state
                    raise
                try:
                    self.core.store.save_settings(settings)
                except StoreError:
                    if switching:
                        self.core.root = previous_root
                        self.core.state = previous_state
                        self.core.publish()
                    raise

                self.ensure_project_map()
                self.core.startup_error = None
                if switching:
                    self.parts.hub.schedule_project(target_root)
                return {"ok": True, "project_root": target_root, "room_id": room_id}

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

    async def _select_project_chat(self, payload):
        if not isinstance(payload, dict):
            raise ValueError(server_text(None, "project_payload_object"))
        raw_root = payload.get("project_root")
        if not raw_root:
            raise ValueError(server_text(None, "project_root_required"))
        target_root = self.core.project_path(raw_root)

        room_id = payload.get("room_id")
        if not isinstance(room_id, str) or not room_id.strip():
            raise ValueError(server_text(None, "project_room_id_required"))
        discovered = await self.parts.usage.discover_agents() if target_root != self.core.root else None

        async with self.switch_lock:
            return await self._select_project_chat_locked(payload, discovered=discovered)

    async def _select_project_chat_locked(self, payload, *, discovered=None):
        if not isinstance(payload, dict):
            raise ValueError(server_text(None, "project_payload_object"))
        raw_root = payload.get("project_root")
        if not raw_root:
            raise ValueError(server_text(None, "project_root_required"))
        target_root = self.core.project_path(raw_root)

        room_id = payload.get("room_id")
        if not isinstance(room_id, str) or not room_id.strip():
            raise ValueError(server_text(None, "project_room_id_required"))
        switching = (target_root != self.core.root)
        if switching and discovered is None:
            discovered = await self.parts.usage.discover_agents()
        block = self.project_switch_block(allow_busy=True) if switching else None
        if block:
            raise RuntimeError(block)
        if self.core.root and switching:
            self.core.assert_ready()

        with project_access(self.core, target_root):
            if switching:
                target_baseline = await self.switch_target_state(target_root)
            else:
                target_baseline = self.core.state

            if switching:
                self.cleanup_project_runtime(target_root, target_baseline)
            room = find_room(target_baseline, room_id)
            if room is None:
                raise ValueError(server_text(None, "project_room_not_found", room_id=room_id))
            if room.get("deleted_at") is not None:
                raise ValueError(server_text(None, "project_room_deleted_select", room_id=room_id))

            if switching:
                candidate = deepcopy(target_baseline)
                candidate["active_room_id"] = room_id
            else:
                from .room_selection import selection_candidate
                candidate = selection_candidate(target_baseline, room_id, self.core.web_urls)

            if switching:
                settings = self._project_chat_settings(target_root, target_baseline, discovered)
                set_state_settings(candidate, settings)
                state_settings(candidate)["web_urls"] = deepcopy(self.core.web_urls)

                previous_state, previous_root = self.core.state, self.core.root
                self.core.root = target_root
                self.core.state = target_baseline
                state_edit.reloaded(self.core)
                try:
                    state_edit.put(self.core, candidate, app=True, project=True)
                except BaseException:
                    self.core.state = target_baseline
                    self.core.root = previous_root
                    self.core.state = previous_state
                    raise
                try:
                    self.core.store.save_settings(settings)
                except StoreError as err:
                    self.core.root = previous_root
                    self.core.state = previous_state
                    self.core.record_storage_error(err)
                    self.core.publish()
                    raise
            else:
                state_settings(candidate)["web_urls"] = deepcopy(self.core.web_urls)
                published = state_edit.put(self.core, candidate, app=True, project=True, room_selection=True)
                self.cleanup_project_runtime(target_root, self.core.state)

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

    def delete_project(self, project_root):
        return self.core.call(self._delete_project(project_root))

    async def _delete_project(self, project_root):
        if not project_root:
            raise ValueError(server_text(None, "project_root_absolute_required"))
        norm_root = normalize_project_root(project_root)
        if is_computer_project(norm_root, self.core.store.data_dir):
            raise ValueError(server_text(None, "project_computer_delete"))

        async with self.switch_lock:
            if self.parts.hub.retains_project(norm_root):
                raise RuntimeError(server_text(get_settings(self.core.state), "hub_disconnect_before_delete"))
            self.core.flush_owners()
            slot = self.core.slot(norm_root, create=False) if hasattr(self.core, 'slot') else None
            if self.core.storage_error or (slot is not None and slot.storage_error):
                raise StoreError(server_text(None, "project_delete_storage_failed"))

            state_path = self.core.store.state_path(norm_root)
            if not state_path.is_file():
                pc = self.core.store.records.pc()
                if norm_root not in pc.get("recent_projects", []):
                    raise ValueError(server_text(None, "project_saved_state_missing", project_root=norm_root))
                if hasattr(self.core, 'discard_slot'):
                    self.core.discard_slot(norm_root)
                self.core.store.records.save_pc(dict(recent_projects=[r for r in pc.get("recent_projects", []) if r != norm_root]))
                return {"ok": True, "project_root": norm_root}

            chat = state_path.parent
            if chat.resolve() != Path(norm_root).resolve() / "adk" / "chat":
                raise ValueError(server_text(None, "project_outside_chat_delete"))

            damaged = False
            state = None
            with project_access(self.core, norm_root):
                try:
                    state = self._inspect_project_state(norm_root)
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
                shutil.rmtree(chat)
                pc = self.core.store.records.pc()
                self.core.store.records.save_pc(dict(recent_projects=[r for r in pc.get("recent_projects", []) if r != norm_root]))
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
                        await self._select_project_chat_locked(dict(project_root=target["project_root"], room_id=target["rooms"][0]["id"]))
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
            previous_state = deepcopy(state)
            for room in state.get("rooms", []):
                if room.get("deleted_at") is None:
                    room["deleted_at"] = now_iso()
            shutil.rmtree(chat)
            self.parts.chat.queue_session_cleanup(previous_state, state)
            pc = self.core.store.records.pc()
            self.core.store.records.save_pc(dict(recent_projects=[r for r in pc.get("recent_projects", []) if r != norm_root]))

            return {"ok": True, "project_root": norm_root}

    def project_switch_block(self, root=None, *, allow_busy=False):
        if allow_busy:
            return self.core.switch_project_block(root)
        return self.core.state_recovery_block(root) or self.core.switch_project_block(root)
