# -*- coding: utf-8 -*-
from __future__ import annotations

from ...conversation import request_states
from ...plan import step_states
from ...texts import server_text
import asyncio
import unicodedata
from copy import deepcopy
from pathlib import Path
import uuid

from ...conversation.basics import (
    all_messages, all_requests, all_runs, find_message, has_requests, require_message,
    set_messages, set_requests, set_runs,
)
from ...plan.proposals_state import all_proposals, set_plan_file_retention, set_proposals
from ...storage.store import StoreError, normalize_project_root
from ...storage.store_settings import bump_revision, get_settings, setting_value, state_revision, state_settings
from ...task.locks_state import all_locks, set_locks
from ...project.computer_project import is_computer_project
from ...project.project_lock import ProjectLock, project_access
from ...project.rooms_state import insert_room
from ...git import branch_ops
from ...storage.attachments import AttachmentStore
from .. import state_edit
from ..core import now_iso
from ...project.room_recipient import default_recipient, validate_recipient
from ...storage.chat_record import deliveries
from ...storage.runtime_retention import cleanup_request_runtime
from .room_attachments import RoomAttachmentsMixin
from .room_reap import RoomReapMixin



class RoomsPart(RoomAttachmentsMixin, RoomReapMixin):
    PART_DEPENDENCIES = ("chat", "hub", "plan_records", "projects", "settings")

    def __init__(self, core, parts):
        self.core = core
        self.parts = parts

    def create_chat(self, payload=None):
        return self.core.call(self._create_chat(payload or {}))

    async def _create_chat(self, payload):
        self.core.assert_ready()
        title = str(payload.get("title") or server_text(None, "project_new_room")).strip() or server_text(None, "project_new_room")
        room = {
            "id": uuid.uuid4().hex,
            "title": title,
            "project_root": self.core.root,
            "participants": [],
            "mode": "mention",
            "max_turns": 1,
            "executor_auto": False,
            "task_session_auto_reset": False,
            "created_at": now_iso(),
        }
        recipient = default_recipient(get_settings(self.core.state))
        if recipient is not None:
            room["recipient"] = recipient
        candidate = deepcopy(self.core.state)
        state_settings(candidate)["web_urls"] = deepcopy(self.core.web_urls)
        insert_room(candidate, room)
        state_edit.put(self.core, candidate, project=True, rooms=[room["id"]])
        return {"ok": True, "room_id": room["id"]}

    def select_room(self, room_id):
        return self.core.call(self._select_room(room_id))

    def reorder_rooms(self, project_root, room_ids):
        return self.core.call(self._reorder_rooms(project_root, room_ids))

    async def _reorder_rooms(self, project_root, room_ids):
        root = normalize_project_root(project_root)
        async with self.parts.projects.switch_lock:
            if root not in self.core.store.records.pc().get("recent_projects", []) and root != self.core.root:
                raise ValueError(server_text(None, "project_registered_required"))
            with project_access(self.core, root):
                in_memory = root == self.core.root or self.parts.projects.slot_busy(root)
                if root == self.core.root:
                    self.core.flush_owners()
                    self.core.assert_ready()
                    candidate = deepcopy(self.core.state)
                elif in_memory:
                    with self.core.project_context(root):
                        self.core.flush_owners()
                        candidate = deepcopy(self.core.state)
                else:
                    candidate = await asyncio.to_thread(self.core.store.load_state, root, recover=False)
                if setting_value(candidate, "deleted_at"):
                    raise ValueError(server_text(None, "project_deleted_room_sort"))
                rooms = candidate["rooms"]
                live = {r["id"]: r for r in rooms if not r.get("deleted_at")}
                if (not isinstance(room_ids, list) or any(not isinstance(r, str) for r in room_ids)
                        or len(room_ids) != len(live) or set(room_ids) != set(live)):
                    raise ValueError(server_text(None, "project_room_sort_ids_mismatch"))
                shared = [r for r in live if live[r].get("hub")]
                ordered = shared + [r for r in room_ids if r not in shared]
                candidate["rooms"] = [live[r] for r in ordered] + [r for r in rooms if r.get("deleted_at")]
                if root == self.core.root:
                    state_edit.put(self.core, candidate, project=True)
                elif in_memory:
                    with self.core.project_context(root):
                        state_edit.put(self.core, candidate, project=True)
                else:
                    revision = state_revision(candidate)
                    bump_revision(candidate)
                    self.core.store.save_state(root, candidate, expected_revision=revision)
                return {"ok": True}

    async def _select_room(self, room_id):
        room = next((item for item in self.core.state["rooms"] if item["id"] == room_id), None)
        if room is None:
            raise ValueError(server_text(None, "project_room_not_found", room_id=room_id))
        if room.get("deleted_at") is not None:
            raise ValueError(server_text(None, "project_room_deleted_select", room_id=room_id))
        from .room_selection import selection_candidate
        candidate = selection_candidate(self.core.state, room["id"], self.core.web_urls)
        state = state_edit.put(self.core, candidate, app=True, project=True, room_selection=True)
        return {"ok": True, "room_id": room["id"], "state": state}

    def delete_room(self, room_id, confirm=False, project_root=None):
        return self.core.call(self._delete_room_serialized(room_id, confirm, project_root))

    async def _delete_room_serialized(self, room_id, confirm, project_root):
        async with self.parts.projects.switch_lock:
            return await self._delete_room(room_id, confirm, project_root)

    async def _in_room_project(self, project_root, action):
        root = normalize_project_root(project_root) if project_root else None
        if not root or root == self.core.root:
            return await action()
        if (root not in self.core.store.records.pc().get("recent_projects", [])
                and not is_computer_project(root, self.core.store.data_dir)):
            raise ValueError(server_text(None, "project_registered_required"))
        had_slot = self.core.has_slot(root)
        lock = None
        if self.core.slot_lock(root) is None:
            lock = ProjectLock(root, settings=get_settings(self.core.state)).acquire()
            self.core.set_slot_lock(root, lock)
        try:
            with self.core.project_context(root):
                if not has_requests(self.core.state):
                    self.core.state = self.core.store.load_state(root, recover=False)
                if setting_value(self.core.state, "deleted_at"):
                    raise ValueError(server_text(None, "project_deleted_change"))
                return await action()
        finally:
            if lock is not None and not self.core.is_active_slot(root):
                if had_slot:
                    self.core.set_slot_lock(root, None)
                    lock.release()
                else:
                    self.core.discard_slot(root)

    def purge_room_records(self, candidate, room_id):
        room = next((r for r in candidate["rooms"] if r["id"] == room_id), None)
        if room is None:
            return set()
        room["deleted_at"] = room.get("deleted_at") or now_iso()
        if candidate.get("active_room_id") == room_id:
            candidate["active_room_id"] = next((r["id"] for r in candidate["rooms"]
                                                if not r.get("deleted_at")), None)
        requests = [r for r in all_requests(candidate) if r.get("room_id") == room_id]
        if any(r.get("status") in request_states.ACTIVE
               or (r.get("process_owner") or {}).get("cleanup_status") in ("running", "unresolved", "unverified")
               for r in requests):
            return None
        request_ids = {r["id"] for r in requests}
        for message in all_messages(candidate):
            if message.get("room_id") != room_id:
                continue
            request_ids.update(item[key] for item in [message, *deliveries(message)]
                               for key in ("request_id", "reply_request_id") if item.get(key))
        proposals = sorted((p for p in all_proposals(candidate) if p.get("room_id") == room_id),
                           key=lambda p: (p.get("created_at", ""), p["id"]))
        for proposal in proposals:
            if proposal.get("plan_path"):
                set_plan_file_retention(candidate, proposal["plan_path"], proposal.get(
                    "retain_plan_file", setting_value(candidate, "retain_plan_files", False)))
        proposal_ids = {p["id"] for p in proposals}
        set_locks(candidate, [lock for lock in all_locks(candidate) if lock.get("proposal_id") not in proposal_ids])
        set_messages(candidate, [item for item in all_messages(candidate) if item.get("room_id") != room_id])
        set_runs(candidate, [item for item in all_runs(candidate) if item.get("room_id") != room_id])
        set_requests(candidate, [item for item in all_requests(candidate) if item.get("room_id") != room_id])
        candidate["rooms"] = [item for item in candidate["rooms"] if item.get("id") != room_id]
        set_proposals(candidate, [item for item in all_proposals(candidate) if item.get("room_id") != room_id])
        return request_ids

    def cleanup_deleted_rooms(self):
        room_ids = [r["id"] for r in self.core.state["rooms"] if r.get("deleted_at")]
        probe = deepcopy(self.core.state)
        eligible = [room_id for room_id in room_ids
                    if self.purge_room_records(probe, room_id) is not None]
        if not eligible:
            return {}
        state_edit.edit(self.core, lambda latest: None, project=True, rooms=eligible, quiet=True)
        for proposal in list(all_proposals(self.core.state)):
            shared = any(p.get("plan_path") == proposal.get("plan_path")
                         and p.get("room_id") not in eligible for p in all_proposals(self.core.state))
            if proposal.get("room_id") in eligible and not shared:
                self.parts.plan_records.settle_plan_file(proposal["id"])
        candidate = deepcopy(self.core.state)
        removed = {}
        for room_id in eligible:
            request_ids = self.purge_room_records(candidate, room_id)
            if request_ids is not None:
                removed[room_id] = request_ids
        state_edit.put(self.core, candidate, project=True, rooms=eligible, quiet=True)
        return removed

    async def _delete_room(self, room_id, confirm=False, project_root=None):
        if project_root:
            return await self._in_room_project(project_root, lambda: self._delete_room(room_id, confirm))
        if not isinstance(room_id, str) or not room_id.strip():
            raise ValueError(server_text(None, "project_room_id_invalid"))
        self.core.flush_owners()
        if self.core.storage_error:
            raise StoreError(server_text(None, "project_room_delete_storage_failed"))
        room = next((r for r in self.core.state["rooms"] if r["id"] == room_id), None)
        if room is None:
            return {"ok": True, "room_id": room_id}
        hub = room.get("hub")
        if hub and self.parts.hub.connected(room_id):
            raise RuntimeError(server_text(get_settings(self.core.state), "hub_disconnect_before_delete"))

        holders = self._collect_room_process_holders(room_id)
        inactive = [p for p in all_proposals(self.core.state)
                    if p.get("room_id") == room_id and p.get("status") in ("pending", "approved")]
        if holders["is_running"] and confirm is not True:
            return {
                "ok": True,
                "needs_confirmation": True,
                "running_count": len(holders["active_run_ids"]) or 1,
                "pending_count": len(inactive),
                "message": server_text(None, "project_room_stop_delete_confirm"),
            }
        if inactive and confirm is not True:
            count = len(inactive)
            return {"ok": True, "needs_confirmation": True, "pending_count": count,
                    "message": server_text(None, "project_room_pending_delete_confirm", count=count)}

        if holders["has_holders"]:
            await self._stop_and_reap_room_processes(room_id, holders)

        candidate = deepcopy(self.core.state)
        finishing = any(req.get("room_id") == room_id and req.get("status") in request_states.ACTIVE
                        for req in all_requests(candidate))
        for run in all_runs(candidate):
            if run.get("room_id") == room_id and run.get("status") in request_states.ACTIVE:
                self.core.engine.stop(candidate, run["id"])
                run["stopped_by_user"] = True
        for req in all_requests(candidate):
            if req.get("room_id") == room_id and req.get("status") in request_states.ACTIVE:
                request_states.transition_request(req, request_states.CANCELLED)
        room_proposal_ids = {p["id"] for p in all_proposals(candidate) if p.get("room_id") == room_id}
        set_locks(candidate, [lock for lock in all_locks(candidate)
                              if lock.get("proposal_id") not in room_proposal_ids])
        settled = []
        for proposal in all_proposals(candidate):
            if proposal.get("room_id") != room_id:
                continue
            if proposal.get("status") == "pending":
                self.core.task_manager.reject(candidate, proposal["id"])
                settled.append(proposal["id"])
            elif proposal.get("status") == "approved":
                self.core.task_manager.cancel(candidate, proposal["id"])
                settled.append(proposal["id"])
            elif proposal.get("status") == "running":
                proposal.update(status="interrupted",
                                error=server_text(None, "project_room_deleted_run_stopped"), updated_at=now_iso())
                progress = proposal.get("plan_progress")
                if isinstance(progress, dict):
                    progress.update(execution="interrupted", report_error=proposal["error"])
                    for step in (progress.get("steps") or {}).values():
                        if step.get("state") in step_states.IN_FLIGHT:
                            step_states.transition(step, step_states.INTERRUPTED, note=proposal["error"])
        target = next(r for r in candidate["rooms"] if r["id"] == room_id)
        target["deleted_at"] = now_iso()

        if candidate.get("active_room_id") == room_id:
            remaining = [r for r in candidate["rooms"] if r.get("deleted_at") is None]
            candidate["active_room_id"] = remaining[0]["id"] if remaining else None

        if settled or finishing:
            state_edit.put(self.core, candidate, project=True, rooms=[room_id])
        for proposal_id in settled:
            try:
                await self.parts.plan_records.settle_plan_file_off_loop(proposal_id)
            except Exception as err:
                self.core.events.put({"type": "ERROR", "error": server_text(None, "project_plan_cleanup_failed", detail=err)})
        if settled or finishing:
            candidate = deepcopy(self.core.state)
        request_ids = self.purge_room_records(candidate, room_id)
        state_edit.put(self.core, candidate, project=True, rooms=[room_id])
        if request_ids is not None:
            cleanup_request_runtime(self.core.root, request_ids, self.core.state)
            AttachmentStore(self.core.store.state_path(self.core.root).parent).delete_room(room_id)
        result = {"ok": True, "room_id": room_id}
        if hub and request_ids is not None:
            path = hub["worktree"]
            try:
                if Path(path).exists():
                    removed = await asyncio.to_thread(branch_ops.remove_worktree, self.core.root, path)
                    if removed["status"] == "dirty":
                        result["warning"] = server_text(get_settings(self.core.state), "hub_worktree_kept", path=path)
            except (OSError, RuntimeError) as exc:
                result["warning"] = server_text(get_settings(self.core.state), "hub_worktree_remove_failed", path=path)
                self.core.events.put({"type": "ERROR", "error": str(exc)})
        return result

    def set_room_recipient(self, room_id, recipient):
        return self.core.call(self._set_room_recipient(room_id, recipient))

    async def _set_room_recipient(self, room_id, recipient):
        if not isinstance(room_id, str) or not room_id.strip():
            raise ValueError(server_text(None, "project_room_id_invalid"))
        self.core.flush_owners()
        if self.core.storage_error:
            raise StoreError(server_text(None, "project_change_storage_failed"))
        room = next((r for r in self.core.state["rooms"] if r["id"] == room_id), None)
        if room is None or room.get("deleted_at") is not None:
            raise ValueError(server_text(None, "project_room_recipient_unavailable"))
        settings = state_settings(self.core.state)
        validate_recipient(recipient, settings["agents"], settings=settings)
        candidate = deepcopy(self.core.state)
        next(r for r in candidate["rooms"] if r["id"] == room_id)["recipient"] = deepcopy(recipient)
        state_settings(candidate)["last_recipient_target"] = recipient["target"]
        state_settings(candidate)["last_recipient_card"] = recipient.get("card", "")
        global_settings = self.core.store.load_settings()
        previous_global = deepcopy(global_settings)
        global_settings["last_recipient_target"] = recipient["target"]
        global_settings["last_recipient_card"] = recipient.get("card", "")
        if not any(isinstance(a, dict) and a.get("identity") == recipient["target"]
                   for a in global_settings.get("agents", [])):
            global_settings["agents"] = deepcopy(state_settings(self.core.state)["agents"])
        try:
            self.core.store.save_settings(global_settings)
        except StoreError as err:
            self.core.record_storage_error(err)
            self.core.publish()
            raise
        try:
            state_edit.put(self.core, candidate, app=True, rooms=[room_id])
        except BaseException:
            try:
                self.core.store.save_settings(previous_global)
            except StoreError:
                pass
            raise
        self.parts.settings.sync_open_slots_settings(state_settings(self.core.state))
        self.parts.hub.card_changed()
        return {"ok": True, "room_id": room_id, "recipient": deepcopy(recipient)}

    def rename_room(self, room_id, title):
        return self.core.call(self._rename_room(room_id, title))

    def cancel_held_instruction(self, message_id):
        return self.core.call(self._cancel_held_instruction(message_id))

    async def _cancel_held_instruction(self, message_id):
        if not isinstance(message_id, str) or not message_id.strip():
            raise ValueError(server_text(None, "project_room_message_id_invalid"))
        self.core.flush_owners()
        if self.core.storage_error:
            raise StoreError(server_text(None, "project_room_held_cancel_storage_failed"))
        message = find_message(self.core.state, message_id)
        if message is None or message.get("deleted_at") is not None:
            raise ValueError(server_text(None, "project_room_message_not_found", message_id=message_id))
        if (message.get("implementation_control") or {}).get("status") != "held":
            raise ValueError(server_text(None, "project_room_cancel_held_only"))
        candidate = deepcopy(self.core.state)
        target = require_message(candidate, message_id)
        target["implementation_control"].update(status="cancelled", reason="", cancelled_at=now_iso())
        state_edit.put(self.core, candidate, rooms=[message["room_id"]])
        return {"ok": True, "message_id": message_id}

    def set_room_toggle(self, room_id, key, value):
        return self.core.call(self._set_room_toggle(room_id, key, value))

    async def _set_room_toggle(self, room_id, key, value):
        if not isinstance(room_id, str) or not room_id.strip():
            raise ValueError(server_text(None, "project_room_id_invalid"))
        if key not in ("executor_auto", "task_session_auto_reset"):
            raise ValueError(server_text(None, "project_room_toggle_key_invalid"))
        if type(value) is not bool:
            raise ValueError(server_text(None, "project_room_toggle_bool_required"))
        self.core.flush_owners()
        if self.core.storage_error:
            raise StoreError(server_text(None, "project_change_storage_failed"))
        room = next((r for r in self.core.state["rooms"] if r["id"] == room_id), None)
        if room is None:
            raise ValueError(server_text(None, "project_room_not_found", room_id=room_id))
        if room.get("deleted_at") is not None:
            raise ValueError(server_text(None, "project_room_deleted_toggle", room_id=room_id))
        candidate = deepcopy(self.core.state)
        target = next(r for r in candidate["rooms"] if r["id"] == room_id)
        target[key] = value
        state_edit.put(self.core, candidate, rooms=[room_id])
        return {"ok": True, "room_id": room_id, "key": key, "value": value}

    def set_room_archived(self, room_id, archived, project_root=None):
        return self.core.call(self._set_room_archived(room_id, archived, project_root))

    async def _set_room_archived(self, room_id, archived, project_root=None):
        if project_root:
            return await self._in_room_project(project_root, lambda: self._set_room_archived(room_id, archived))
        if not isinstance(room_id, str) or not room_id.strip():
            raise ValueError(server_text(None, "project_room_id_invalid"))
        if type(archived) is not bool:
            raise ValueError(server_text(None, "project_room_archive_bool_required"))
        self.core.flush_owners()
        if self.core.storage_error:
            raise StoreError(server_text(None, "project_change_storage_failed"))
        room = next((r for r in self.core.state["rooms"] if r["id"] == room_id), None)
        if room is None:
            raise ValueError(server_text(None, "project_room_not_found", room_id=room_id))
        if room.get("deleted_at") is not None:
            raise ValueError(server_text(None, "project_room_deleted_archive", room_id=room_id))
        if archived is True:
            if any(
                item.get("room_id") == room_id and item.get("status") in request_states.ACTIVE
                for item in (*all_runs(self.core.state), *all_requests(self.core.state))
            ):
                raise ValueError(server_text(None, "project_room_archive_run_active"))
            if any(
                item.get("room_id") == room_id and item.get("status") in ("pending", "approved", "running")
                for item in all_proposals(self.core.state)
            ):
                raise ValueError(server_text(None, "project_room_archive_proposal_pending"))
        if (room.get("archived") is True) == archived:
            return {"ok": True, "room_id": room_id, "archived": archived}
        candidate = deepcopy(self.core.state)
        target = next(r for r in candidate["rooms"] if r["id"] == room_id)
        if archived:
            target["archived"] = True
        else:
            target.pop("archived", None)
        state_edit.put(self.core, candidate, rooms=[room_id])
        return {"ok": True, "room_id": room_id, "archived": archived}

    async def _rename_room(self, room_id, title):
        if not isinstance(room_id, str) or not room_id.strip():
            raise ValueError(server_text(None, "project_room_id_invalid"))
        if not isinstance(title, str):
            raise ValueError(server_text(None, "project_room_title_type"))
        if any(ord(c) < 32 or ord(c) == 127 or unicodedata.category(c) == "Cc" for c in title):
            raise ValueError(server_text(None, "project_room_title_control"))
        cleaned_title = title.strip()
        if not (1 <= len(cleaned_title) <= 80):
            raise ValueError(server_text(None, "project_room_title_length"))

        self.core.flush_owners()
        if self.core.storage_error:
            raise StoreError(server_text(None, "project_room_rename_storage_failed"))

        room = next((r for r in self.core.state["rooms"] if r["id"] == room_id), None)
        if room is None:
            raise ValueError(server_text(None, "project_room_not_found", room_id=room_id))
        if room.get("deleted_at") is not None:
            raise ValueError(server_text(None, "project_room_deleted_rename", room_id=room_id))
        if room.get("hub"):
            raise ValueError(server_text(get_settings(self.core.state), "hub_rename_forbidden"))

        if room.get("title") == cleaned_title:
            return {"ok": True, "room_id": room_id, "title": cleaned_title}

        candidate = deepcopy(self.core.state)
        target = next(r for r in candidate["rooms"] if r["id"] == room_id)
        target["title"] = cleaned_title
        state_edit.put(self.core, candidate, rooms=[room_id])
        return {"ok": True, "room_id": room_id, "title": cleaned_title}

    def room_busy(self, room_id, *, task_only=False):
        runs = [r for r in all_runs(self.core.state) if r["room_id"] == room_id
                and (not task_only or r.get("kind") == "task")]
        if any(r["status"] in request_states.ACTIVE for r in runs):
            return True
        return any(r["id"] in self.core.tasks for r in runs)

    def assert_deletion_allowed(self, room_id: str, target_desc: str):
        for request in all_requests(self.core.snapshot()):
            if request.get("room_id") != room_id:
                continue
            owner = request.get("process_owner", {})
            if owner.get("cleanup_status") in ("unverified", "unresolved") or (
                request["run_id"] not in self.core.tasks and owner.get("cleanup_status") == "running"
            ):
                raise RuntimeError(server_text(None, "project_room_previous_process_unresolved"))
        if any(r.get("room_id") == room_id and r.get("status") in request_states.ACTIVE for r in all_runs(self.core.state)):
            raise RuntimeError(server_text(None, "project_room_delete_run_active", target=target_desc))
        for task_run_id in self.core.tasks:
            task_run = self.parts.chat.find_run(task_run_id)
            if task_run and task_run.get("room_id") == room_id:
                raise RuntimeError(server_text(None, "project_room_delete_task_active", target=target_desc))
        for req in all_requests(self.core.state):
            if req.get("room_id") == room_id:
                owner = req.get("process_owner", {})
                if owner.get("cleanup_status") in ("unverified", "unresolved", "running"):
                    raise RuntimeError(server_text(None, "project_room_delete_process_unresolved", target=target_desc))
