from __future__ import annotations

from pathlib import Path

from ...texts import server_text

import psutil

from ...plan import lifecycle as plan_lifecycle
from .. import state_edit
from ...identity import PROCESS_SCOPE_KINDS
from ...cli_runner.process import clear_cleanup_error, same_process_start
from ...storage import runtime_paths


def _unreadable(pid, err):
    return RuntimeError(server_text(None, "cli_owner_psutil_failed", pid=pid, detail=repr(err)))


def process_unreaped(request):
    return request.get("process_owner", {}).get("cleanup_status") in ("running", "unresolved", "unverified")


class ProcessRestoreMixin:
    async def reclaim_stopped_run(self, run_id, request_id=None):
        try:
            for request in self.core.state["requests"]:
                if request_id not in (None, request["id"]):
                    continue
                if request["run_id"] == run_id and process_unreaped(request):
                    if self.job_scope_reaped(request["process_owner"]):
                        request["process_owner"].update(cleanup_status="reaped")
                        clear_cleanup_error(request["process_owner"])
                        self.core.pending_owners[request["id"]] = request["process_owner"]
                        await self.core.flush_owners_async()
                        continue
                    owner = self.restore_process(request)
                    try:
                        await self.core.runner.cancel(request["id"])
                    finally:
                        self.core.pending_owners[request["id"]] = owner
                        await self.core.flush_owners_async()
        finally:
            await self._release_reaped_lock(run_id)
            self.parts.rooms.run_attachments().finish_run(self.core.state, run_id)

    async def _release_reaped_lock(self, run_id):
        await state_edit.edit_async(self.core, lambda candidate: None if plan_lifecycle.release_reaped_lock(candidate, run_id)
                                    else state_edit.SKIP, project=True)

    def job_scope_reaped(self, owner):
        evidence = owner.get("scope_evidence") or {}
        if (owner.get("pc_id") != self.core.store.records.pc_id()
                or evidence.get("kind") not in PROCESS_SCOPE_KINDS
                or evidence.get("scope_id") != owner.get("scope_id")
                or evidence.get("root_pid") != owner.get("pid")
                or evidence.get("root_created_at") != owner.get("created_at")
                or evidence.get("root_ended") is not True
                or evidence.get("active_processes") != 0):
            return False
        try:
            return not same_process_start(psutil.Process(owner["pid"]).create_time(), owner["created_at"])
        except psutil.NoSuchProcess:
            return True
        except psutil.Error:
            return False

    def restore_process(self, request):
        owner = request["process_owner"]
        if owner.get("pc_id") != self.core.store.records.pc_id():
            raise RuntimeError(server_text(None, "chat_recovery_foreign_process"))
        record = self.core.runner._active_processes.get(request["id"])
        if record is not None:
            active = record.get("owner") or {}
            if all(active.get(key) == owner.get(key) for key in ("pc_id", "pid", "created_at", "executable")):
                return active
            return owner
        if request.get("kind") == "task":
            raise RuntimeError(server_text(None, "chat_recovery_handle_missing"))
        expected_dir = self.core.store.runtime_dir(self.core.root, request["agent_id"], request["id"])
        candidates = {Path(expected_dir).resolve()}
        runtime_base = getattr(self.core.store, "runtime_base", None)
        if callable(runtime_base) and runtime_paths.is_full_id(request.get("id")):
            base = runtime_base(self.core.root)
            candidates.update(
                path.resolve()
                for path in runtime_paths.runtime_dir_candidates(base, request["agent_id"], request["id"])
            )
        work_dir = Path(owner["work_dir"]).resolve()
        if work_dir not in candidates:
            raise RuntimeError(server_text(None, "chat_recovery_request_path"))
        expected_cwd = work_dir
        if "cwd" in owner:
            expected_cwd = Path(owner["cwd"]).resolve()
            allowed = {Path(p).resolve() for p in (self.core.root, request.get("work_root"), request.get("project_root")) if p}
            if expected_cwd not in allowed:
                raise RuntimeError(server_text(None, "chat_recovery_path_forbidden", expected_cwd=expected_cwd))
        try:
            actual_dir = Path(psutil.Process(owner["pid"]).cwd()).resolve()
        except psutil.NoSuchProcess:
            actual_dir = None
        except psutil.Error as err:
            raise _unreadable(owner["pid"], err) from err
        if actual_dir is not None and actual_dir != expected_cwd:
            raise RuntimeError(server_text(None, "chat_recovery_path_mismatch", actual_dir=actual_dir, expected_cwd=expected_cwd))
        children = []
        for child_owner in owner.get("children", []):
            try:
                child = psutil.Process(child_owner["pid"])
                matches = same_process_start(child.create_time(), child_owner["created_at"]) and child.exe() == child_owner["executable"]
            except psutil.NoSuchProcess:
                continue
            except psutil.Error as err:
                raise _unreadable(child_owner["pid"], err) from err
            if not matches:
                raise RuntimeError(server_text(None, "chat_recovery_children_mismatch"))
            children.append(child)
        self.core.runner._active_processes[request["id"]] = dict(
            owner, process=None, owner=owner, children=children, children_verified="children" in owner,
            cleanup_pending=True, project_root=self.core.root,
        )
        return owner
