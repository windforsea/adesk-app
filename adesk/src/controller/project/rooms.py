# -*- coding: utf-8 -*-
from __future__ import annotations

from ...conversation import request_states
from ...plan import progress as plan_progress
from ...texts import server_text
import asyncio
import unicodedata
from copy import deepcopy
from pathlib import Path
import uuid

from ...storage.state_copy import copy_state

from ...conversation.basics import (
    all_messages, all_requests, all_runs, find_message, has_requests, require_message,
    set_messages, set_requests, set_runs,
)
from ...plan.proposals_state import all_proposals, set_plan_file_retention, set_proposals
from ...storage.store import StoreError, normalize_project_root
from ...storage.store_settings import bump_revision, get_settings, is_registered_project, setting_value, state_revision, state_settings
from ...task.locks_state import all_locks, set_locks
from ...project.computer_project import computer_project_root
from ...project.project_lock import ProjectLock, project_access
from ...project.rooms_state import find_room, insert_room, require_room
from ...git import branch_ops, host_commit
from ...storage.attachments import AttachmentStore
from .. import state_edit
from ..core import now_iso
from ...project.room_recipient import default_recipient, validate_recipient
from ...storage.chat_record import deliveries
from ...storage.runtime_retention import cleanup_request_runtime
from .room_attachments import RoomAttachmentsMixin
from .room_reap import RoomReapMixin, owner_cleanup_unsettled



def _blocks_purge(request):
    return (request.get("status") in request_states.ACTIVE
            or owner_cleanup_unsettled(request.get("process_owner")))


def _next_room_id(state):
    live = [r for r in state["rooms"] if not r.get("deleted_at")]
    room = next((r for r in live if r.get("archived") is not True), live[0] if live else None)
    return room["id"] if room else None


class RoomsPart(RoomAttachmentsMixin, RoomReapMixin):
    PART_DEPENDENCIES = ("chat", "hub", "plan_queue", "plan_records", "projects", "settings")

    def __init__(self, core, parts):
        self.core = core
        self.parts = parts
        self._room_access_locks = {}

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

        def create(candidate):
            state_settings(candidate)["web_urls"] = deepcopy(self.core.web_urls)
            insert_room(candidate, room)

        await state_edit.edit_async(self.core, create, project=True, rooms=[room["id"]])
        self.core.notify_project_chats_changed()
        return {"ok": True, "room_id": room["id"]}

    def select_room(self, room_id):
        return self.core.call(self._select_room(room_id))

    def reorder_rooms(self, project_root, room_ids):
        return self.core.call(self._reorder_rooms(project_root, room_ids))

    async def _reorder_rooms(self, project_root, room_ids):
        root = normalize_project_root(project_root)
        async with self.parts.projects.switch_lock, self.core.project_write_lock(root):
            if root != self.core.root:
                self._require_registered(root)
            with project_access(self.core, root):
                in_memory = root == self.core.root or self.parts.projects.slot_busy(root)
                if root == self.core.root:
                    await self.core.flush_owners_async()
                    self.core.assert_ready()
                    candidate = copy_state(self.core.state)
                elif in_memory:
                    with self.core.project_context(root):
                        await self.core.flush_owners_async()
                        candidate = copy_state(self.core.state)
                else:
                    opened = copy_state(self.core.slot_state(root))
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
                    await state_edit.put_async(self.core, candidate, project=True)
                elif in_memory:
                    with self.core.project_context(root):
                        await state_edit.put_async(self.core, candidate, project=True)
                else:
                    revision = state_revision(candidate)
                    bump_revision(candidate)
                    await self.core.store.save_state_async(root, candidate, expected_revision=revision)
                    await self._sync_open_state(root, opened, candidate)
                self.core.notify_project_chats_changed(root)
                return {"ok": True}

    async def _sync_open_state(self, root, before, saved):
        current = self.core.slot_state(root)
        while current and has_requests(current):
            if current == before:
                self.core.restore_slot_state(root, saved)
                return
            before = copy_state(current)
            saved = await asyncio.to_thread(self.core.store.load_state, root, recover=False)
            current = self.core.slot_state(root)

    def _require_registered(self, root):
        store = self.core.store
        if not is_registered_project(root, store, self.core.root, computer_project_root(store.data_dir)):
            raise ValueError(server_text(None, "project_registered_required"))

    async def _select_room(self, room_id):
        async with self.core.project_save_lock():
            room = find_room(self.core.state, room_id)
            if room is None:
                raise ValueError(server_text(None, "project_room_not_found", room_id=room_id))
            if room.get("deleted_at") is not None:
                raise ValueError(server_text(None, "project_room_deleted_select", room_id=room_id))
            from .room_selection import selection_candidate
            candidate = selection_candidate(self.core.state, room["id"], self.core.web_urls)
            state = await state_edit.put_async(self.core, candidate, app=True, project=True, room_selection=True)
            return {"ok": True, "room_id": room["id"], "state": state}

    def delete_room(self, room_id, confirm=False, project_root=None):
        return self.core.call(self._delete_room_serialized(room_id, confirm, project_root),
                              timeout=host_commit.COMMIT_TIMEOUT + 4 * host_commit.GIT_TIMEOUT)

    async def _delete_room_serialized(self, room_id, confirm, project_root):
        async with self.parts.projects.switch_lock:
            return await self._delete_room(room_id, confirm, project_root)

    def _room_access_lock(self, root):
        lock = self._room_access_locks.get(root)
        if lock is None:
            lock = asyncio.Lock()
            self._room_access_locks[root] = lock
        return lock

    def _release_room_access(self, root, entry):
        count = max(0, entry.get("room_access_count", 1) - 1)
        entry["room_access_count"] = count
        if count > 0:
            return
        owns_lock = entry.pop("room_access_owns_lock", False)
        had_slot = entry.pop("room_access_had_slot", True)
        release_pending = entry.pop("room_access_release_pending", False)
        if self.core.is_active_slot(root):
            return
        if self.core.retain_project_lock(root, ignore_room_access=True):
            return
        if not owns_lock and not release_pending:
            if not had_slot and not has_requests(self.core.slot_state(root) or {}):
                self.core.discard_slot(root)
            return
        current_lock = self.core.slot_lock(root)
        if not owns_lock or had_slot:
            if current_lock is not None:
                self.core.set_slot_lock(root, None)
                current_lock.release()
        else:
            self.core.discard_slot(root)

    async def in_room_project(self, project_root, action):
        root = normalize_project_root(project_root) if project_root else None
        if not root or root == self.core.root:
            return await action()
        self._require_registered(root)
        async with self._room_access_lock(root):
            had_slot = self.core.has_slot(root)
            entry = self.core.slot(root, create=True).__dict__
            if entry.get("room_access_count", 0) == 0:
                entry["room_access_had_slot"] = had_slot
            entry["room_access_count"] = entry.get("room_access_count", 0) + 1
            acquired = False
            try:
                if self.core.slot_lock(root) is None:
                    lock = ProjectLock(root, settings=get_settings(self.core.state)).acquire()
                    self.core.set_slot_lock(root, lock)
                    acquired = True
                    entry["room_access_owns_lock"] = True
                with self.core.project_context(root):
                    if not has_requests(self.core.state):
                        self.core.state = await asyncio.to_thread(self.core.store.load_state, root, recover=False)
                    elif acquired and not self.core.retain_project_lock(root, ignore_room_access=True):
                        disk_state = await asyncio.to_thread(self.core.store.load_state, root, recover=False)
                        if state_revision(disk_state) > state_revision(self.core.state):
                            self.core.state = disk_state
                            state_edit.reloaded(self.core)
                    if setting_value(self.core.state, "deleted_at"):
                        raise ValueError(server_text(None, "project_deleted_change"))
            except BaseException:
                self._release_room_access(root, entry)
                raise
        try:
            with self.core.project_context(root):
                return await action()
        finally:
            self._release_room_access(root, entry)

    def purge_room_records(self, candidate, room_id):
        room = find_room(candidate, room_id)
        if room is None:
            return set()
        room["deleted_at"] = room.get("deleted_at") or now_iso()
        return self._purge_rooms(candidate, [room_id]).get(room_id)

    def _purge_rooms(self, candidate, room_ids):
        targets = set(room_ids)
        if candidate.get("active_room_id") in targets:
            candidate["active_room_id"] = _next_room_id(candidate)
        removed = {room_id: set() for room_id in room_ids}
        requests = []
        for request in all_requests(candidate):
            room_id = request.get("room_id")
            if room_id not in targets:
                requests.append(request)
            elif _blocks_purge(request):
                removed.pop(room_id, None)
            elif room_id in removed:
                removed[room_id].add(request["id"])
        if not removed:
            return {}
        if len(removed) != len(targets):
            requests = [r for r in all_requests(candidate) if r.get("room_id") not in removed]

        messages = []
        for message in all_messages(candidate):
            room_id = message.get("room_id")
            if room_id not in removed:
                messages.append(message)
                continue
            removed[room_id].update(item[key] for item in [message, *deliveries(message)]
                                    for key in ("request_id", "reply_request_id") if item.get(key))
        by_room = {room_id: [] for room_id in removed}
        proposals = []
        for proposal in all_proposals(candidate):
            by_room.get(proposal.get("room_id"), proposals).append(proposal)
        proposal_ids = set()
        for group in by_room.values():
            for proposal in sorted(group, key=lambda p: (p.get("created_at", ""), p["id"])):
                proposal_ids.add(proposal["id"])
                if proposal.get("plan_path"):
                    set_plan_file_retention(candidate, proposal["plan_path"], proposal.get(
                        "retain_plan_file", setting_value(candidate, "retain_plan_files", False)))
        set_locks(candidate, [lock for lock in all_locks(candidate) if lock.get("proposal_id") not in proposal_ids])
        set_messages(candidate, messages)
        set_runs(candidate, [item for item in all_runs(candidate) if item.get("room_id") not in removed])
        set_requests(candidate, requests)
        candidate["rooms"] = [item for item in candidate["rooms"] if item.get("id") not in removed]
        set_proposals(candidate, proposals)
        return removed

    async def cleanup_deleted_rooms(self):
        room_ids = [r["id"] for r in self.core.state["rooms"] if r.get("deleted_at")]
        if not room_ids:
            return {}
        blocked = {r.get("room_id") for r in all_requests(self.core.state) if _blocks_purge(r)}
        eligible = [room_id for room_id in room_ids if room_id not in blocked]
        if not eligible:
            return {}
        await state_edit.edit_async(self.core, lambda latest: None, project=True, rooms=eligible, quiet=True)
        targets = set(eligible)
        shared_paths = None
        for proposal in list(all_proposals(self.core.state)):
            if proposal.get("room_id") not in targets:
                continue
            if shared_paths is None:
                shared_paths = {p.get("plan_path") for p in all_proposals(self.core.state)
                                if p.get("room_id") not in targets}
            if proposal.get("plan_path") not in shared_paths:
                await self.parts.plan_records.settle_plan_file_off_loop(proposal["id"], advance_queue=False)
                shared_paths = None
        candidate = copy_state(self.core.state)
        deleted = {r["id"] for r in candidate["rooms"] if r.get("deleted_at")}
        eligible = [room_id for room_id in eligible if room_id in deleted]
        if not eligible:
            return {}
        removed = self._purge_rooms(candidate, eligible)
        await state_edit.put_async(self.core, candidate, project=True, rooms=eligible, quiet=True,
                                   deleted_room_ids=tuple(removed))
        return removed

    async def _delete_room(self, room_id, confirm=False, project_root=None):
        if project_root:
            return await self.in_room_project(project_root, lambda: self._delete_room(room_id, confirm))
        root = self.core.root
        self._validate_room_id(room_id)
        await self.core.flush_owners_async()
        if self.core.storage_error:
            raise StoreError(server_text(None, "project_room_delete_storage_failed"))
        room = find_room(self.core.state, room_id)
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

        async with self.core.project_save_lock():
            candidate = copy_state(self.core.state)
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
                        plan_progress.interrupt(progress, proposal["error"], proposal["error"])
            target = require_room(candidate, room_id)
            target["deleted_at"] = now_iso()

            if candidate.get("active_room_id") == room_id:
                candidate["active_room_id"] = _next_room_id(candidate)

            if settled or finishing:
                await state_edit.put_async(self.core, candidate, project=True, rooms=[room_id])
            for proposal_id in settled:
                try:
                    await self.parts.plan_records.settle_plan_file_off_loop(proposal_id, advance_queue=False)
                except Exception as err:
                    self.core.events.put({"type": "ERROR", "error": server_text(None, "project_plan_cleanup_failed", detail=err)})
            if settled or finishing:
                candidate = copy_state(self.core.state)
            request_ids = self.purge_room_records(candidate, room_id)
            await state_edit.put_async(self.core, candidate, project=True, rooms=[room_id],
                                       deleted_room_ids=(room_id,) if request_ids is not None else ())
            self.core.notify_project_chats_changed()
        if request_ids is not None:
            cleanup_request_runtime(root, request_ids, self.core.state)
            AttachmentStore(self.core.store.state_path(root).parent).delete_room(room_id)
        try:
            await self.parts.plan_queue.advance(root)
        except Exception as err:
            self.core.events.put({"type": "ERROR", "error": str(err)})
        result = {"ok": True, "room_id": room_id}
        if hub and request_ids is not None:
            path = hub["worktree"]
            try:
                if Path(path).exists():
                    removed = await asyncio.to_thread(branch_ops.remove_worktree, root, path)
                    if removed["status"] == "dirty":
                        result["warning"] = server_text(get_settings(self.core.state), "hub_worktree_kept", path=path)
            except (OSError, RuntimeError) as exc:
                result["warning"] = server_text(get_settings(self.core.state), "hub_worktree_remove_failed", path=path)
                self.core.events.put({"type": "ERROR", "error": str(exc)})
        return result

    def _validate_room_id(self, room_id):
        if not isinstance(room_id, str) or not room_id.strip():
            raise ValueError(server_text(None, "project_room_id_invalid"))

    async def _prepare_room_edit(self, room_id, *, storage_error_key="project_change_storage_failed",
                           deleted_error_key=None, unavailable_error_key=None):
        await self.core.flush_owners_async()
        if self.core.storage_error:
            raise StoreError(server_text(None, storage_error_key))
        room = find_room(self.core.state, room_id)
        if unavailable_error_key is not None:
            if room is None or room.get("deleted_at") is not None:
                raise ValueError(server_text(None, unavailable_error_key))
            return room
        if room is None:
            raise ValueError(server_text(None, "project_room_not_found", room_id=room_id))
        if room.get("deleted_at") is not None:
            raise ValueError(server_text(None, deleted_error_key, room_id=room_id))
        return room

    async def _save_room_edit(self, room_id, mutate):
        await state_edit.edit_async(self.core, lambda state: mutate(require_room(state, room_id)), rooms=[room_id])

    def set_room_recipient(self, room_id, recipient):
        return self.core.call(self._set_room_recipient(room_id, recipient))

    async def _set_room_recipient(self, room_id, recipient):
        async with self.core.project_save_lock():
            self._validate_room_id(room_id)
            await self._prepare_room_edit(room_id, unavailable_error_key="project_room_recipient_unavailable")
            settings = state_settings(self.core.state)
            validate_recipient(recipient, settings["agents"], settings=settings)
            candidate = copy_state(self.core.state)
            require_room(candidate, room_id)["recipient"] = deepcopy(recipient)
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
                await state_edit.put_async(self.core, candidate, app=True, rooms=[room_id])
            except BaseException:
                try:
                    self.core.store.save_settings(previous_global)
                except StoreError:
                    pass
                raise
            self.parts.settings.sync_open_slots_settings(state_settings(self.core.state))
            self.parts.hub.card_changed()
            return {"ok": True, "room_id": room_id, "recipient": deepcopy(recipient)}

    def rename_room(self, room_id, title, project_root=None):
        return self.core.call(self._rename_room(room_id, title, project_root))

    def cancel_held_instruction(self, message_id):
        return self.core.call(self._cancel_held_instruction(message_id))

    async def _cancel_held_instruction(self, message_id):
        if not isinstance(message_id, str) or not message_id.strip():
            raise ValueError(server_text(None, "project_room_message_id_invalid"))
        async with self.core.project_save_lock():
            await self.core.flush_owners_async()
            if self.core.storage_error:
                raise StoreError(server_text(None, "project_room_held_cancel_storage_failed"))
            message = find_message(self.core.state, message_id)
            if message is None or message.get("deleted_at") is not None:
                raise ValueError(server_text(None, "project_room_message_not_found", message_id=message_id))
            if (message.get("implementation_control") or {}).get("status") != "held":
                raise ValueError(server_text(None, "project_room_cancel_held_only"))
            candidate = copy_state(self.core.state)
            target = require_message(candidate, message_id)
            target["implementation_control"].update(status="cancelled", reason="", cancelled_at=now_iso())
            await state_edit.put_async(self.core, candidate, rooms=[message["room_id"]])
            return {"ok": True, "message_id": message_id}

    def set_room_toggle(self, room_id, key, value):
        return self.core.call(self._set_room_toggle(room_id, key, value))

    async def _set_room_toggle(self, room_id, key, value):
        self._validate_room_id(room_id)
        if key not in ("executor_auto", "task_session_auto_reset"):
            raise ValueError(server_text(None, "project_room_toggle_key_invalid"))
        if type(value) is not bool:
            raise ValueError(server_text(None, "project_room_toggle_bool_required"))
        async with self.core.project_save_lock():
            await self._prepare_room_edit(room_id, deleted_error_key="project_room_deleted_toggle")
            await self._save_room_edit(room_id, lambda target: target.__setitem__(key, value))
            return {"ok": True, "room_id": room_id, "key": key, "value": value}

    def set_room_archived(self, room_id, archived, project_root=None):
        return self.core.call(self._set_room_archived(room_id, archived, project_root))

    async def _set_room_archived(self, room_id, archived, project_root=None):
        if project_root:
            return await self.in_room_project(project_root, lambda: self._set_room_archived(room_id, archived))
        self._validate_room_id(room_id)
        if type(archived) is not bool:
            raise ValueError(server_text(None, "project_room_archive_bool_required"))
        async with self.core.project_save_lock():
            room = await self._prepare_room_edit(room_id, deleted_error_key="project_room_deleted_archive")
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

            def apply_archive(target):
                if archived:
                    target["archived"] = True
                else:
                    target.pop("archived", None)

            await self._save_room_edit(room_id, apply_archive)
            self.core.notify_project_chats_changed()
            return {"ok": True, "room_id": room_id, "archived": archived}

    async def _rename_room(self, room_id, title, project_root=None):
        if project_root:
            return await self.in_room_project(project_root, lambda: self._rename_room(room_id, title))
        self._validate_room_id(room_id)
        if not isinstance(title, str):
            raise ValueError(server_text(None, "project_room_title_type"))
        if any(ord(c) < 32 or ord(c) == 127 or unicodedata.category(c) == "Cc" for c in title):
            raise ValueError(server_text(None, "project_room_title_control"))
        cleaned_title = title.strip()
        if not (1 <= len(cleaned_title) <= 80):
            raise ValueError(server_text(None, "project_room_title_length"))
        async with self.core.project_save_lock():
            room = await self._prepare_room_edit(
                room_id,
                storage_error_key="project_room_rename_storage_failed",
                deleted_error_key="project_room_deleted_rename",
            )
            if room.get("hub"):
                raise ValueError(server_text(get_settings(self.core.state), "hub_rename_forbidden"))
            if room.get("title") == cleaned_title:
                return {"ok": True, "room_id": room_id, "title": cleaned_title}
            await self._save_room_edit(room_id, lambda target: target.__setitem__("title", cleaned_title))
            self.core.notify_project_chats_changed()
            return {"ok": True, "room_id": room_id, "title": cleaned_title}

    def room_busy(self, room_id, *, task_only=False):
        runs = [r for r in all_runs(self.core.state) if r["room_id"] == room_id
                and (not task_only or r.get("kind") == "task")]
        if any(r["status"] in request_states.ACTIVE for r in runs):
            return True
        return any(r["id"] in self.core.tasks for r in runs)
