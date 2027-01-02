from __future__ import annotations

from ..task.locks_state import all_locks


class ControllerSlotLocksMixin:

    def slot_lock(self, root):
        slot = self.slot(root, create=False)
        return slot.project_lock if slot is not None else None

    def set_slot_lock(self, root, lock):
        if not root:
            self.ensure_slots()
            self.default_slot.project_lock = lock
            return
        self.slot(root, create=True).project_lock = lock

    def retain_project_lock(self, root=None, *, ignore_room_access=False) -> bool:
        slot = self.slot(root, create=False)
        if slot is None:
            return False
        locks = all_locks(slot.state) if isinstance(slot.state, dict) else []
        hub = getattr(self.parts, "hub", None)
        execution = getattr(self.parts, "task_execution", None)
        accessing = not ignore_room_access and slot.__dict__.get("room_access_count", 0) > 0
        return bool((hub and hub.retains_project(slot.root)) or slot.tasks or slot.pending_owners or slot.pending_results
                    or locks or slot.storage_error or slot.older_state or slot.chat_delegations or accessing
                    or slot.relay_switching or (execution and execution.user_accept_relay_running(root=slot.root)))

    def release_idle_project_lock(self, root):
        slot = self.slot(root, create=False)
        if not slot or not slot.project_lock or self.is_active_slot(root):
            return
        if self.retain_project_lock(root, ignore_room_access=True):
            return
        if slot.__dict__.get("room_access_count", 0) > 0:
            slot.__dict__["room_access_release_pending"] = True
            return
        slot.__dict__.pop("room_access_release_pending", None)
        slot.project_lock.release()
        slot.project_lock = None

    def release_all_project_locks(self):
        self.ensure_slots()
        for slot in [*self.projects.values(), self.default_slot]:
            if slot.project_lock is not None:
                slot.project_lock.release()
                slot.project_lock = None
