import asyncio

from ...cli_runner.live_input import DEFAULT_INTERRUPT_TIMEOUT_SECONDS
from ...conversation import request_states, session_resume
from ...conversation.basics import require_run
from ...conversation.delivery import refresh_followup
from ...project.rooms_state import require_room
from ...storage.chat_record import deliveries
from ...texts import server_text
from .. import state_edit
from .process_restore import process_unreaped


def _queue_stopped_inputs(state, run):
    for message in state["messages"]:
        if message.get("deleted_at"):
            continue
        for item in deliveries(message, run_id=run["id"]):
            if item.get("kind") != "live":
                continue
            if item.get("status") == "queued" or not item.get("reply_request_id"):
                item.pop("reply_request_id", None)
                item.update(status="queued", reason="stopped_by_user")
    refresh_followup(state, run)


class StopRunMixin:
    def stop_run(self, run_id):
        return self.core.call(self._stop_run(run_id))

    async def _stop_run(self, run_id):
        return await self.stop_run_async(run_id)

    def _send_lock(self, room_id):
        return self._send_locks.setdefault((self.core.root, room_id), asyncio.Lock())

    async def stop_run_async(self, run_id, request_id=None, *, resend_unanswered=False):
        run = self.find_run(run_id)
        if not resend_unanswered or run.get("kind") != "mention":
            return await self._stop_and_wait(run_id, request_id)
        async with self._send_lock(run["room_id"]):
            if self.find_run(run_id).get("stopped_by_user") and not any(
                    q["run_id"] == run_id and process_unreaped(q) for q in self.core.state["requests"]):
                return self._confirm_run_reaped(run_id)
            result = await self._stop_and_wait(run_id, request_id, resend_unanswered=True)
            created = {}
            change = self._resend_queued_change(run_id, None, False, created, after_stop=True)
            await state_edit.edit_async(self.core, change, rooms=[run["room_id"]])
            self._start_resent_runs(created)
            return result

    async def _stop_and_wait(self, run_id, request_id, *, resend_unanswered=False):
        room_id = self.find_run(run_id)["room_id"]

        def begin(candidate):
            require_run(candidate, run_id).update(stopped_by_user=True, live_input_interrupting=True)

        await state_edit.edit_async(self.core, begin, rooms=[room_id])
        if resend_unanswered:
            for entry in getattr(self.core, "live_inputs", {}).values():
                if entry["request"]["run_id"] == run_id:
                    entry["user_stop"] = True
        try:
            return await self._stop_run_process(run_id, request_id, resend_unanswered)
        finally:
            await state_edit.edit_async(self.core, lambda candidate: require_run(candidate, run_id)
                                        .pop("live_input_interrupting", None), rooms=[room_id])

    async def _stop_run_process(self, run_id, request_id, resend_unanswered):
        if self.find_run(run_id).get("kind") == "task":
            state, request = await self._interrupt_task_run(run_id, request_id)
            if state == "waiting":
                await self.reclaim_stopped_run(run_id, request_id)
                return self._confirm_run_reaped(run_id, request_id)
            interrupted = state == "ended"
        else:
            interrupted, request = await self._interrupt_live_run(run_id)
        if interrupted:
            task = self.core.tasks.get(run_id)
            if task is not None:
                try:
                    await asyncio.wait_for(asyncio.shield(task), DEFAULT_INTERRUPT_TIMEOUT_SECONDS)
                except asyncio.TimeoutError:
                    interrupted = False
        def stop(candidate):
            self.core.engine.stop(candidate, run_id)
            run = require_run(candidate, run_id)
            run["stopped_by_user"] = True
            if resend_unanswered:
                _queue_stopped_inputs(candidate, run)

        await state_edit.edit_async(self.core, stop, rooms=[self.find_run(run_id)["room_id"]])
        task = self.core.tasks.get(run_id)
        if task is not None and not interrupted:
            try:
                if request is not None and request["id"] in self.core.runner._active_processes:
                    await self.core.runner.cancel(request["id"])
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        else:
            await self.reclaim_stopped_run(run_id)
        return self._confirm_run_reaped(run_id)

    def _confirm_run_reaped(self, run_id, request_id=None):
        self.core.assert_ready()
        for saved in self.core.snapshot()["requests"]:
            if saved["run_id"] == run_id and request_id in (None, saved["id"]) and process_unreaped(saved):
                raise RuntimeError(server_text(None, "chat_run_reap_unconfirmed"))
        return {"ok": True}

    async def _interrupt_task_run(self, run_id, request_id=None):
        stop_waiting = self.parts.task_execution.task_stop_waiting
        waiting = next((r for r in self.core.state["requests"] if r["id"] in stop_waiting
                        and r.get("run_id") == run_id and request_id in (None, r["id"])), None)
        if waiting is not None:
            return "cancel", waiting
        interrupted, request = await self._interrupt_live_run(run_id, request_id)
        if not interrupted:
            return "cancel", request
        task = self.core.tasks.get(run_id)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + DEFAULT_INTERRUPT_TIMEOUT_SECONDS
        while task is not None and not task.done():
            if request["id"] in self.parts.task_execution.task_stop_waiting:
                return "waiting", request
            if loop.time() >= deadline:
                return "cancel", request
            await asyncio.sleep(0.02)
        return "ended", request

    async def _interrupt_live_run(self, run_id, request_id=None):
        entry = next((e for e in getattr(self.core, 'live_inputs', {}).values()
                      if e["request"]["run_id"] == run_id and request_id in (None, e["request"]["id"])), None)
        request = entry["request"] if entry else next((r for r in self.core.state["requests"]
            if r["run_id"] == run_id and r["status"] == request_states.RUNNING and request_id in (None, r["id"])), None)
        interrupt = getattr(self.core.runner, "interrupt", None)
        if request is None or interrupt is None:
            return False, request
        request["stopped_by_user"] = True
        async with (entry["lock"] if entry and request.get("kind") == "task" else asyncio.Lock()):
            await state_edit.edit_async(self.core, lambda candidate: require_run(candidate, run_id)
                                        .update(live_input_interrupting=True), rooms=[request["room_id"]],
                                        needed=lambda state: not require_run(state, run_id).get("live_input_interrupting"))
            try:
                result = await asyncio.wait_for(interrupt(request["id"], stop=True), timeout=getattr(
                    self.core.runner, "interrupt_timeout", DEFAULT_INTERRUPT_TIMEOUT_SECONDS))
            except Exception as error:
                self._record_drive_failure(run_id, error, request.get("project_root"))
                return False, request
            if result["interrupted"] and entry:
                entry["interrupted"] = True
            return result["interrupted"], request

    async def _save_stopped_session(self, request, chat, task):
        if not chat or not request.get("chat_session"):
            return
        resumed = chat["plan"]["mode"] == "resume"
        error = None if task.cancelled() else task.exception()
        result = {} if error or task.cancelled() else task.result() or {}
        info = result.get("session") or getattr(error, "session", None) or {}
        if resumed and not info.get("session_id"):
            return
        sid = info.get("session_id") or getattr(error, "session_id", None) or request["chat_session"].get("session_id")
        if not sid:
            return
        from copy import deepcopy
        has_output = (self.has_request_output(request["id"])
                      or bool(result.get("text") or getattr(error, "partial_text", None)
                              or getattr(error, "last_progress", None)))
        chat_copy = deepcopy(chat)
        previous_blocks = (chat["plan"].get("record") or {}).get("blocks") if resumed else None
        chat_copy["blocks"] = session_resume.blocks_for_failed_call(
            previous_blocks, chat_copy["blocks"], has_output=has_output)
        outcome = self._chat_outcome(request, chat_copy, dict(session=dict(info, session_id=sid)))

        def save(candidate):
            room = require_room(candidate, request["room_id"])
            current = session_resume.get_record(room, chat["slot"], chat["model"])
            answered = {q["id"] for q in candidate["requests"] if request["id"] in (q["id"], q.get("process_request_id"))}
            if not outcome["record"] or current and current.get("last_request_id") in answered:
                return state_edit.SKIP
            record = outcome["record"]
            if resumed:
                if not current or current["session_id"] != chat["plan"]["session_id"]:
                    return state_edit.SKIP
                if record["context_estimated"]:
                    record = dict(record, **{key: current[key] for key in (
                        "context_tokens", "context_estimated", "context_usage") if key in current})
            session_resume.store_record(room, chat["slot"], record)

        await state_edit.edit_async(self.core, save, rooms=[request["room_id"]])
