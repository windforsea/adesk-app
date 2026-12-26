from __future__ import annotations

from ..conversation import request_states
from ..conversation.basics import all_requests, find_run
import asyncio
import uuid

from ..texts import server_text

from ..plan.proposals_state import find_proposal
from ..project.project_lock import project_access
from ..project.rooms_state import find_room
from ..storage.store import DamagedStateError, OlderStateDetected, StoreError
from ..task.locks_state import all_locks
from . import state_edit


class ControllerRecoveryMixin:

    def state_recovery_block(self, root=None, *, allow_unsaved=False):
        with self.project_context(self.root if root is None else root):
            if self.tasks:
                run_id = next(iter(self.tasks))
                run = find_run(self.state, run_id) or {}
                room = find_room(self.state, run.get("room_id")) or {}
                names = []
                for request in all_requests(self.state):
                    name = str(request.get("agent_id") or "").split("(")[0].strip()
                    if request["run_id"] == run_id and request["status"] in request_states.ACTIVE and name and name not in names:
                        names.append(name)
                title = room.get("title") or server_text(None, "core_room_default")
                return server_text(None, "core_room_active", room=title, agents="·".join(names) or "AI")
            if not allow_unsaved and (self.pending_owners or self.pending_results):
                return server_text(None, "core_project_busy")
            state = self.snapshot() if allow_unsaved else self.state
            locks = all_locks(state) if isinstance(state, dict) else []
            if not locks:
                return None
            lock = locks[0]
            proposal = find_proposal(state, lock.get("proposal_id")) or {}
            from ..plan import document as plan_document
            try:
                title = plan_document.load(proposal)["title"]
            except (KeyError, OSError, ValueError):
                title = proposal.get("plan_path", "")
            return server_text(None, "core_task_locked", title=title or server_text(None, "core_task_default"))

    def switch_project_block(self, root=None):
        with self.project_context(self.root if root is None else root):
            if self.pending_owners or self.pending_results:
                return server_text(None, "core_project_busy")
            return None

    def offer_older_state(self, disk_revision):
        self.older_state = dict(token=uuid.uuid4().hex, project_root=self.root,
                                 revision=self.state["revision"], disk_revision=disk_revision)
        slot = self.current_slot()
        if self.older_state_ready(slot):
            self.events.put(dict(type="OLDER_STATE", **self.older_state_view(slot),
                                  error=server_text(None, "core_older_state")))
        self.publish()
        self._publish_older_state_after_runs(slot)

    def older_state_ready(self, slot):
        return bool(slot.older_state) and (slot is self.slot() or not slot.tasks)

    def older_state_view(self, slot):
        return dict(slot.older_state, project_name=self.parts.cli_runs.slot_project_meta(slot)[1],
                    unsaved_answers=len(slot.pending_results))

    def _publish_older_state_after_runs(self, slot):
        pending = slot.older_state

        def refresh(_):
            if slot.older_state is pending:
                self.publish()

        for task in slot.tasks.values():
            if isinstance(task, asyncio.Task):
                task.add_done_callback(refresh)

    async def load_project_state_async(self, root):
        try:
            return await asyncio.to_thread(self.store.load_state, root, recover=True)
        except DamagedStateError as err:
            self.offer_new_state(root, err)
            raise

    def offer_new_state(self, root, err):
        path = self.store.state_path(root)
        self.startup_error = server_text(None, "core_project_open_failed", err=err, path=path)
        self.startup_recovery = dict(token=uuid.uuid4().hex, project_root=root)
        self.publish()

    def open_new_state(self, token):
        return self.call(self.open_new_state_async(token))

    async def _open_new_state(self, token):
        pending = self.startup_recovery
        if not self.startup_error or not pending or pending["token"] != token:
            raise ValueError(server_text(None, "core_open_new_expired"))
        block = self.state_recovery_block()
        if block:
            raise RuntimeError(block)
        root = self.project_path(pending["project_root"])
        with project_access(self, root):
            state = await asyncio.to_thread(self.store.open_new_state, root)
            for key in ("pc_name", "pc_id"):
                state["settings"][key] = self.state["settings"][key]
            self.root, self.state = root, state
            state_edit.reloaded(self)
            self.startup_error = self.startup_recovery = None
            self.storage_error = self.older_state = None
            self.pending_owners.clear()
            self.pending_results.clear()
            self.parts.chat.clear_progress_buffer()
            try:
                await asyncio.to_thread(self.store.save_settings, state["settings"])
            except (StoreError, OSError) as err:
                self.record_storage_error(err)
                self.publish()
                raise
            self.parts.projects.ensure_project_map()
            self.publish()
        return {"ok": True}

    async def reload_from_disk_async(self, *, recover_pending=False):
        root = self.root
        with self.project_context(root):
            while True:
                before = self.state
                loaded = await asyncio.to_thread(self.store.load_state, root, recover=False)
                if self.state is before:
                    break
            self.apply_disk_state(loaded, recover_pending=recover_pending)

    def apply_disk_state(self, loaded, *, recover_pending=False):
        if loaded["revision"] < self.state["revision"]:
            self.offer_older_state(loaded["revision"])
            raise OlderStateDetected(server_text(None, "core_older_state"))
        if recover_pending:
            request_ids = {request["id"] for request in loaded["requests"]}
            if (self.pending_owners.keys() | self.pending_results.keys()) - request_ids:
                raise StoreError(server_text(None, "core_recovery_request_missing"))
        self.state = loaded
        state_edit.reloaded(self)
        self.parts.chat.prune_progress_buffer(loaded)
        self.storage_error = None
        self.older_state = None
        self.publish()

    def reload_state(self):
        return self.call(self.reload_state_async())

    async def _reload_state_action(self):
        if not self.root:
            raise ValueError(server_text(None, "core_no_project"))
        recovering = self.storage_error and not self.tasks and not self.state["locks"]
        block = None if recovering else self.state_recovery_block()
        if block:
            raise RuntimeError(block)
        try:
            await self.reload_from_disk_async(recover_pending=bool(recovering))
            if recovering:
                await self.flush_owners_async()
        except OlderStateDetected:
            raise
        except (StoreError, OSError) as err:
            self.record_storage_error(err)
            self.publish()
            raise
        return {"ok": True}

    def resolve_older_state(self, token, choice):
        return self.call(self.resolve_older_state_async(token, choice))

    async def _resolve_older_state(self, token, choice):
        slot = next((slot for slot in self.open_slots()
                     if slot.older_state and slot.older_state["token"] == token), None)
        if slot is None:
            raise ValueError(server_text(None, "core_older_state_expired"))
        with self.project_context(slot.root):
            async with self.project_save_lock():
                pending = self.older_state
                if not pending or pending["token"] != token or pending["revision"] != self.state["revision"]:
                    raise ValueError(server_text(None, "core_older_state_expired"))
                if choice not in ("keep", "disk"):
                    raise ValueError(server_text(None, "core_older_state_choice"))
                block = self.state_recovery_block(allow_unsaved=True)
                if block:
                    raise RuntimeError(block)
                if choice == "keep":
                    await state_edit.edit_async(self, lambda state: None, app=True, project=True,
                                                rooms=[room["id"] for room in self.state["rooms"]],
                                                older_revision=pending["disk_revision"])
                    await self.flush_owners_async()
                else:
                    await self._use_older_disk()
        return {"ok": True}

    async def _use_older_disk(self):
        loaded = await self.load_project_state_async(self.root)
        self.pending_owners.clear()
        self.pending_results.clear()
        self.parts.chat.clear_progress_buffer()
        self.state = loaded
        state_edit.reloaded(self)
        self.storage_error = None
        self.older_state = None
        self.publish()

    open_new_state_async = _open_new_state
    reload_state_async = _reload_state_action
    resolve_older_state_async = _resolve_older_state
