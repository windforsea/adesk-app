from __future__ import annotations

import asyncio
import itertools
import os
from contextlib import asynccontextmanager, contextmanager

from ..conversation import session_resume


_STATE_EPOCHS = itertools.count(1)


class _ProjectSlot:

    def __init__(self, root: str | None = None, state: dict | None = None):
        self.__dict__.update(
            root=root, _state=state if isinstance(state, dict) else {}, state_epoch=next(_STATE_EPOCHS), tasks={},
            pending_owners={}, pending_results={}, project_lock=None, storage_error=None,
            older_state=None, live_inputs={}, chat_calls={}, task_committing=False,
            progress_buffer={}, chat_delegations={}, chat_followups=[],
            project_revision=0, room_revisions={}, session_waits={},
            relay_switching=set(), deferred_attention=set(),
        )

    @property
    def state(self):
        return self._state

    @state.setter
    def state(self, value):
        self._state = value
        self.state_epoch = next(_STATE_EPOCHS)

    def commit_state(self, value):
        self._state = value


def _slot_property(attr: str):
    return property(lambda self: getattr(self.current_slot(), attr),
                    lambda self, value: setattr(self.current_slot(), attr, value))



class ControllerSlotsMixin:

    def ensure_slots(self):
        if not hasattr(self, "projects"):
            self.projects = {}
            self.default_slot = _ProjectSlot()
            self.active_root = None

    def slot(self, root=None, *, create=True) -> _ProjectSlot | None:
        self.ensure_slots()
        target = self.active_root if root is None else self._slot_key(root)
        return self._slot_for_key(target, root, create)

    def _slot_for_key(self, target, root, create):
        if not target:
            return self.default_slot if create else None
        slot = self.projects.get(target)
        if slot is None and create:
            slot = self.projects.setdefault(target, _ProjectSlot(str(root or target), {}))
        elif slot is not None and slot.root is None and root is not None:
            slot.root = str(root)
        return slot

    def _slot_key(self, root):
        from . import core

        if isinstance(root, str):
            if root in self.projects:
                return root
            target = core._SLOT_ROOT.get() or self.active_root
            slot = self.projects.get(target)
            if slot and root == slot.root and os.path.isabs(root):
                return target
        return core._norm_slot_root(root)

    def current_slot(self) -> _ProjectSlot:
        from . import core

        self.ensure_slots()
        target = core._SLOT_ROOT.get() or self.active_root
        return self.projects.get(target) or (self.slot(target) if target else self.default_slot)

    @contextmanager
    def project_context(self, root=None):
        from . import core

        self.ensure_slots()
        raw = self.root if root is None else root
        target = self._slot_key(raw)
        if target:
            self._slot_for_key(target, raw, True)
        token = core._SLOT_ROOT.set(target)
        try:
            yield target
        finally:
            core._SLOT_ROOT.reset(token)

    def create_project_task(self, coro, *, root=None):
        with self.project_context(self.root if root is None else root):
            return asyncio.create_task(coro)

    def is_active_slot(self, root=None) -> bool:
        from . import core

        self.ensure_slots()
        active = self.active_root
        target = (core._SLOT_ROOT.get() or active) if root is None else self._slot_key(root)
        return target == active

    def open_slots(self) -> list[_ProjectSlot]:
        self.ensure_slots()
        slots = list(self.projects.values())
        default_slot = self.default_slot
        if (default_slot.root or default_slot.tasks or default_slot.pending_owners
                or default_slot.pending_results or default_slot.storage_error or not slots):
            slots.append(default_slot)
        return slots

    @property
    def root(self):
        return self.current_slot().root

    @root.setter
    def root(self, value):
        from . import core

        self.ensure_slots()
        norm = core._norm_slot_root(value)
        default_slot = self.default_slot
        if norm is None:
            self.active_root = default_slot.root = None
            return
        prev_active = self.active_root
        slot = self._slot_for_key(norm, value, True)
        slot.root = str(value)
        if prev_active is None and not slot.state and default_slot.state:
            slot.state = default_slot.state
        if prev_active is None and slot.project_lock is None and default_slot.project_lock is not None:
            slot.project_lock, default_slot.project_lock = default_slot.project_lock, None
        self.active_root = norm

    state = _slot_property("state")
    tasks = _slot_property("tasks")
    pending_owners = _slot_property("pending_owners")
    pending_results = _slot_property("pending_results")
    project_lock = _slot_property("project_lock")
    storage_error = _slot_property("storage_error")
    older_state = _slot_property("older_state")
    live_inputs = _slot_property("live_inputs")
    chat_calls = _slot_property("chat_calls")
    task_committing = _slot_property("task_committing")
    progress_buffer = _slot_property("progress_buffer")
    chat_delegations = _slot_property("chat_delegations")
    project_revision = _slot_property("project_revision")
    room_revisions = _slot_property("room_revisions")
    state_epoch = _slot_property("state_epoch")
    session_waits = _slot_property("session_waits")
    relay_switching = _slot_property("relay_switching")
    deferred_attention = _slot_property("deferred_attention")

    def session_call_key(self, agent_id, model):
        model = model or (self.profiles.get(agent_id) or {}).get("model")
        return session_resume.session_slot(agent_id, model), model

    def expect_chat_call(self, request_id, run_id, room_id, session_key):
        self.session_waits[request_id] = dict(run_id=run_id, call=(room_id, session_key))

    def waiting_for_session(self, request_id, slot=None):
        slot = self.current_slot() if slot is None else slot
        wait = slot.session_waits.get(request_id)
        call = slot.chat_calls.get(wait["call"]) if wait else None
        return bool(call) and call["lock"].locked()

    def drop_session_waits(self, run_id):
        waits = self.session_waits
        for request_id in [key for key, wait in waits.items() if wait["run_id"] == run_id]:
            waits.pop(request_id, None)

    def _end_session_wait(self, request_id, shown):
        if request_id is not None and self.session_waits.pop(request_id, None) is not None and shown:
            self.publish()

    @asynccontextmanager
    async def chat_call(self, room_id, session_key, request_id=None):
        slots = self.chat_calls
        slot = slots.setdefault((room_id, session_key), dict(lock=asyncio.Lock(), owner=None))
        caller = asyncio.current_task()
        if slot["owner"] is caller:
            self._end_session_wait(request_id, False)
            yield
            return
        shown = request_id is not None and slot["lock"].locked()
        try:
            await slot["lock"].acquire()
        except BaseException:
            self._end_session_wait(request_id, shown)
            raise
        try:
            slot["owner"] = caller
            self._end_session_wait(request_id, shown)
            yield
        finally:
            slot["owner"] = None
            slot["lock"].release()
