from __future__ import annotations

from ..conversation import request_states
import asyncio
import uuid

from ..texts import server_text

from ..project.project_lock import project_access
from ..storage.store import DamagedStateError, OlderStateDetected, StoreError
from . import state_edit


class ControllerRecoveryMixin:

    def state_recovery_block(self, root=None):
        with self.project_context(self.root if root is None else root):
            locks = self.state.get("locks", []) if isinstance(self.state, dict) else []
            if not (self.tasks or self.pending_owners or self.pending_results or locks):
                return None
            for run_id in self.tasks:
                run = self.parts.chat.find_run(run_id) or {}
                room = next((r for r in self.state.get("rooms", []) if r["id"] == run.get("room_id")), {})
                names = []
                for request in self.state.get("requests", []):
                    name = str(request.get("agent_id") or "").split("(")[0].strip()
                    if request["run_id"] == run_id and request["status"] in request_states.ACTIVE and name and name not in names:
                        names.append(name)
                title = room.get("title") or server_text(None, "core_room_default")
                return server_text(None, "core_room_active", room=title, agents="·".join(names) or "AI")
            if self.pending_owners or self.pending_results:
                return server_text(None, "core_project_busy")
            lock = locks[0]
            proposal = next((p for p in self.state.get("proposals", []) if p["id"] == lock.get("proposal_id")), {})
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
        self.events.put(dict(type="OLDER_STATE", **self.older_state,
                              error=server_text(None, "core_older_state")))
        self.publish()

    def load_project_state(self, root):
        try:
            return self.store.load_state(root, recover=True)
        except DamagedStateError as err:
            self.offer_new_state(root, err)
            raise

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
            state = self.store.open_new_state(root)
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
                self.store.save_settings(state["settings"])
            except (StoreError, OSError) as err:
                self.record_storage_error(err)
                self.publish()
                raise
            self.parts.projects.ensure_project_map()
            self.publish()
        return {"ok": True}

    def reload_from_disk(self, *, recover_pending=False):
        self.apply_disk_state(self.store.load_state(self.root, recover=False), recover_pending=recover_pending)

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
                self.flush_owners()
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
        pending = self.older_state
        if (not pending or pending["token"] != token or pending["project_root"] != self.root
                or pending["revision"] != self.state["revision"]):
            raise ValueError(server_text(None, "core_older_state_expired"))
        if choice not in ("keep", "disk"):
            raise ValueError(server_text(None, "core_older_state_choice"))
        block = self.state_recovery_block()
        if block:
            raise RuntimeError(block)
        if choice == "keep":
            state_edit.edit(self, lambda state: None, app=True, project=True,
                            rooms=[room["id"] for room in self.state["rooms"]],
                            older_revision=pending["disk_revision"])
        else:
            try:
                loaded = self.store.load_state(self.root, recover=False)
            except DamagedStateError:
                loaded = self.load_project_state(self.root)
            self.state = loaded
            state_edit.reloaded(self)
            self.storage_error = None
            self.older_state = None
            self.publish()
        return {"ok": True}

    open_new_state_async = _open_new_state
    reload_state_async = _reload_state_action
    resolve_older_state_async = _resolve_older_state
