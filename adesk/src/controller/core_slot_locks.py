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

    def retain_project_lock(self, root=None) -> bool:
        slot = self.slot(root, create=False)
        if slot is None:
            return False
        locks = all_locks(slot.state) if isinstance(slot.state, dict) else []
        hub = getattr(self.parts, "hub", None)
        return bool((hub and hub.retains_project(slot.root)) or slot.tasks or slot.pending_owners or slot.pending_results
                    or locks or slot.storage_error or slot.older_state or slot.chat_delegations)

    def release_idle_project_lock(self, root):
        slot = self.slot(root, create=False)
        if slot and slot.project_lock and not self.is_active_slot(root) and not self.retain_project_lock(root):
            slot.project_lock.release()
            slot.project_lock = None

    def release_all_project_locks(self):
        self.ensure_slots()
        for slot in [*self.projects.values(), self.default_slot]:
            if slot.project_lock is not None:
                slot.project_lock.release()
                slot.project_lock = None
