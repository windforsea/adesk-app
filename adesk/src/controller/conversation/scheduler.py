import asyncio
from contextvars import Context
from datetime import datetime
import time

from ...conversation import schedule_rules as rules
from ...conversation.basics import append_message_item, new_uuid, require_message
from ...conversation.prompt_files import render_prompt
from ...project.rooms_state import all_rooms, find_room
from ...storage.chat_record import notice_message
from ...storage.store_settings import state_settings
from ...texts import server_text
from .. import state_edit


def _notice(state, room_id, purpose, item=None, **values):
    if item:
        values["summary"] = " ".join(item["prompt"].split())[:80]
        if purpose in ("schedule_created", "schedule_missed"):
            values["when"] = datetime.fromtimestamp(item["run_at"]).isoformat(" ", timespec="seconds")
    text = server_text(state_settings(state), "chat_" + purpose, **values)
    if purpose == "schedule_created_plan":
        purpose = "schedule_created"
    append_message_item(state, notice_message(room_id, text, purpose))


def _cancel(state, room, schedule_id, *, required=False):
    calls = room.get("scheduled_calls", [])
    item = next((item for item in calls if item["id"] == schedule_id), None)
    if item is None:
        if required:
            raise ValueError(server_text(state_settings(state), "chat_schedule_not_found"))
        return
    room["scheduled_calls"] = rules.cancel_scheduled_call(calls, schedule_id)
    _notice(state, room["id"], "schedule_cancelled", item)


def _timed(room):
    return (item for item in room.get("scheduled_calls", ()) if item["trigger"] == "time")


class ChatScheduleMixin:
    def cancel_schedule_timers(self, root=None):
        if root is None:
            for handle in self._schedule_timers.values():
                handle.cancel()
            self._schedule_timers.clear()
        elif handle := self._schedule_timers.pop(root, None):
            handle.cancel()

    def arm_schedule_timer(self, root=None, *, retry=False):
        slot = self.core.slot(root or self.core.root, create=False)
        if not slot or not slot.root:
            return
        self.cancel_schedule_timers(slot.root)
        if self.core.closed:
            return
        earliest = min((item["run_at"] for room in all_rooms(slot.state)
                        for item in _timed(room)), default=None)
        if earliest is None:
            return

        def wake():
            if not self.core.closed and self._schedule_timers.get(slot.root) is handle:
                asyncio.create_task(self._wake_schedules(slot))

        delay = earliest - time.time()
        if retry and delay <= 0:
            delay = 1
        handle = asyncio.get_running_loop().call_later(delay, wake, context=Context())
        self._schedule_timers[slot.root] = handle

    async def _wake_schedules(self, slot):
        if self.core.slot(slot.root, create=False) is not slot or self.core.closed:
            return
        try:
            await self.parts.rooms.in_room_project(slot.root, self.fire_due_schedules)
        except Exception as err:
            self.core.events.put(dict(type="ERROR", error=str(err)))
            if self.core.slot(slot.root, create=False) is slot:
                self.arm_schedule_timer(slot.root, retry=True)

    async def reconcile_schedules(self, root=None):
        slot = self.core.slot(root or self.core.root, create=False)
        if not slot or not slot.root:
            return
        async with self.core.project_save_lock(slot.root):
            now = time.time()
            live = slot.root in self._schedule_timers
            changes = {}
            for room in all_rooms(slot.state):
                calls = room.get("scheduled_calls")
                if not calls:
                    continue
                if room.get("deleted_at") or room.get("hub"):
                    changes[room["id"]] = ([], [])
                elif not live:
                    pending, missed = rules.split_missed(calls, now)
                    if missed:
                        changes[room["id"]] = (pending, missed)

            def recover(state):
                for room_id, (pending, missed) in changes.items():
                    find_room(state, room_id)["scheduled_calls"] = pending
                    for item in missed:
                        _notice(state, room_id, "schedule_missed", item)

            if changes:
                await state_edit.edit_async(self.core, recover, rooms=changes)
            self.arm_schedule_timer(slot.root)

    async def _edit_schedules(self, room_id, change, root):
        async with self.core.project_save_lock(root):
            def edit(state):
                room = find_room(state, room_id)
                if not room or room.get("deleted_at") or room.get("hub"):
                    raise ValueError(server_text(state_settings(state), "chat_room_missing"))
                return change(state, room)

            await state_edit.edit_async(self.core, edit, rooms=[room_id])
            self.arm_schedule_timer(self.core.root)

    async def apply_message_schedules(self, room_id, run, message, *, root=None):
        def apply(state, room):
            self.register_message_schedules(state, room, run, message)

        await self._edit_schedules(room_id, apply, root)

    def register_message_schedules(self, state, room, run, message):
        room_id = room["id"]
        for schedule_id in message.get("schedule_cancel_ids", ()):
            _cancel(state, room, schedule_id)
        requests = message.get("schedule_requests", ())
        count = run.get("schedule_chain_count", 0) + 1
        if requests and count > rules.AUTO_CHAIN_LIMIT:
            _notice(state, room_id, "schedule_chain_limit", limit=rules.AUTO_CHAIN_LIMIT)
            return
        for request in requests:
            calls = room.get("scheduled_calls", [])
            if len(calls) >= rules.MAX_ROOM_SCHEDULES:
                _notice(state, room_id, "schedule_limit_reached", limit=rules.MAX_ROOM_SCHEDULES)
                break
            item = rules.make_scheduled_call(
                request, schedule_id=new_uuid(), agent_id=message["sender"], model=message.get("model"),
                effort=message.get("effort"), now=time.time(), source_message_id=message["id"], chain_count=count)
            room["scheduled_calls"] = rules.add_scheduled_call(calls, item)
            purpose = "schedule_created_plan" if item["trigger"] == "plan_complete" else "schedule_created"
            _notice(state, room_id, purpose, item)

    def cancel_scheduled_call(self, room_id, schedule_id):
        def cancel(state, room):
            _cancel(state, room, schedule_id, required=True)

        async def remove():
            await self._edit_schedules(room_id, cancel, None)
            await self.parts.plan_queue.advance()

        self.core.call(remove())
        return {"ok": True}

    async def trigger_plan_complete_schedules(self, room_id, proposal_id, *, root=None, report_id=None):
        def trigger(state, room):
            pending = require_message(state, report_id).pop("relay_pending_schedules", None) if report_id else None
            if pending:
                self.register_message_schedules(state, room, {}, pending)
            calls = room.get("scheduled_calls", [])
            updated = rules.activate_plan_schedules(calls, proposal_id, time.time())
            if updated == calls and not pending:
                return state_edit.SKIP
            for old, new in zip(calls, updated):
                if old != new:
                    new["priority_proposal_id"] = proposal_id
            room["scheduled_calls"] = updated

        await self._edit_schedules(room_id, trigger, root)

    async def cancel_plan_schedules(self, room_id, proposal_id, *, root=None):
        def cancel(state, room):
            calls = room.get("scheduled_calls", [])
            pending = rules.drop_plan_schedules(calls, proposal_id)
            if pending == calls:
                return state_edit.SKIP
            room["scheduled_calls"] = pending
            for item in calls:
                if item not in pending:
                    _notice(state, room_id, "schedule_cancelled", item)

        await self._edit_schedules(room_id, cancel, root)

    def _consume_schedule(self, state, room, schedule_id):
        item = next((item for item in _timed(room) if item["id"] == schedule_id), None)
        if not item:
            return False
        room["scheduled_calls"] = rules.cancel_scheduled_call(room["scheduled_calls"], schedule_id)
        _notice(state, room["id"], "schedule_fired", item)
        return True

    async def fire_due_schedules(self, room_id=None, *, root=None):
        slot = self.core.slot(root or self.core.root, create=False)
        if not slot or slot.root not in self._schedule_timers or self.core.closed:
            return False
        async with self.core.project_save_lock(slot.root):
            if self.core.slot(slot.root, create=False) is not slot or self.core.closed:
                return False
            fired = False
            for room in list(all_rooms(slot.state)):
                rid = room["id"]
                if room_id is not None and rid != room_id:
                    continue
                item = min(_timed(room), key=lambda call: call["run_at"], default=None)
                if not item or item["run_at"] > time.time():
                    continue
                if room.get("deleted_at") or room.get("hub"):
                    await self.reconcile_schedules(slot.root)
                    continue
                if (slot.task_committing or self.parts.rooms.room_busy(rid, task_only=True)
                        or self._room_is_busy_for_followup(slot.state, rid)
                        or any(entry["room_id"] == rid for entry in slot.chat_followups)):
                    continue
                await self.enqueue_chat_followup(
                    slot, room_id=rid, agent_id=item["agent_id"], model=item["model"], effort=item["effort"],
                    text=render_prompt("2_chat.md", "scheduled_call_run", value_0=item["prompt"]),
                    schedule_id=item["id"], run_extra=dict(schedule_chain_count=item["chain_count"],
                                                          schedule_source_message_id=item["source_message_id"]))
                fired = True
            self.arm_schedule_timer(slot.root, retry=True)
            return fired
