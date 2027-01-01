# -*- coding: utf-8 -*-
from __future__ import annotations

from ...conversation import request_states
import asyncio
from contextlib import contextmanager

from ...texts import server_text

from ... import finish_trace
from ...conversation.basics import find_run, require_run
from ...storage.chat_record import deliveries
from .. import state_edit
from ..core import now_iso
from .reply_results import _trace_id
from .session_discard import OWN_HOLDS

PROCESS_END_WAIT_SECONDS = 60.0


class CallHold:
    def __init__(self):
        self._sessions = []
        self._lock_exit = None
        self._pending = None
        self.released = False
        self.process_ended = False

    async def enter(self, manager):
        await manager.__aenter__()
        self._lock_exit = manager.__aexit__

    @contextmanager
    def session(self, controller, session_id):
        state = dict(held=True)

        def release():
            if state["held"]:
                state["held"] = False
                controller.release_session(session_id)

        release.session_id, release.state = session_id, state
        controller.acquire_session(session_id)
        self._sessions.append(release)
        token = OWN_HOLDS.set(OWN_HOLDS.get() + (self,))
        try:
            yield
        finally:
            OWN_HOLDS.reset(token)
            self._sessions.remove(release)
            release()

    def ended_uses(self, session_id):
        if not self.process_ended:
            return 0
        return sum(1 for release in self._sessions if release.session_id == session_id and release.state["held"])

    def mark_ended(self, controller):
        if self.process_ended:
            return
        self.process_ended = True
        for release in list(self._sessions):
            if release.session_id:
                controller.wake_session_waiters(release.session_id)

    def _release_sessions_and_take_lock_exit(self):
        self.released = True
        for release in list(self._sessions):
            release()
        exit_lock, self._lock_exit = self._lock_exit, None
        return exit_lock

    def release(self):
        if self.released:
            return False
        exit_lock = self._release_sessions_and_take_lock_exit()
        if exit_lock is not None:
            self._pending = asyncio.ensure_future(exit_lock(None, None, None))
        return True

    async def aclose(self):
        exit_lock = self._release_sessions_and_take_lock_exit()
        if exit_lock is not None:
            await exit_lock(None, None, None)
        if self._pending is not None:
            pending, self._pending = self._pending, None
            await pending


class ChatCloseMixin:
    def request_input_open(self, request):
        status = request.get("status")
        return status == request_states.RUNNING or (
            status == request_states.COMPLETED and self._live_input_open(request["id"]))

    def _live_input_open(self, process_id):
        entry = getattr(self.core, 'live_inputs', {}).get(process_id)
        task = (entry or {}).get("task")
        if entry is None or task is None or task.done() or entry.get("input_closed"):
            return False
        check = getattr(self.core.runner, "live_input_unavailable", None)
        return not check(process_id) if callable(check) else True

    async def _drop_live_input(self, request):
        run = self.find_run(request["run_id"])
        if not run.get("live_input_active") or run.get("live_input_request_id") not in (None, request["id"]):
            return

        def drop(candidate):
            saved = require_run(candidate, request["run_id"])
            if not saved.get("live_input_active") or saved.get("live_input_request_id") not in (None, request["id"]):
                return state_edit.SKIP
            saved.pop("live_input_active", None)
            saved.pop("live_input_request_id", None)

        await state_edit.edit_async(self.core, drop, rooms=[request["room_id"]])

    def _mark_live_input_closed(self, request, entry, reason):
        ended = reason == "process_ended"
        if entry.get("input_closed") and (entry.get("process_ended") or not ended):
            return False
        if not entry.get("input_closed"):
            finish_trace.mark(request["id"], "input_closed")
        entry["input_closed"] = True
        if ended:
            entry["process_ended"] = True
            if entry.get("hold") is not None:
                entry["hold"].mark_ended(self)
            retry = entry.get("marker_retry")
            if retry is not None and not retry.done():
                retry.set_exception(RuntimeError("표시 재요청의 답을 받기 전에 실행이 끝났습니다."))
        return True

    async def _finish_live_input_closed(self, request, entry, ended):
        root = request.get("project_root") or self.core.root
        try:
            with self.core.project_context(root):
                await self._drop_live_input(request)
                await self._settle_live_close(request, entry)
                if ended:
                    self.core.publish()
        except Exception as err:
            self._record_drive_failure(request["run_id"], err, root)

    def _command_wait_changed(self, request, entry, active, processes=(), commands=(), details=()):
        shown = dict(wait_processes=list(processes), wait_commands=list(commands)) if active else {}
        changed = bool(entry.get("command_wait")) != active
        if not changed and all(entry.get(key) == value for key, value in shown.items()):
            return
        for key in ("wait_processes", "wait_commands"):
            entry.pop(key, None)
        entry.update(shown)
        if changed:
            entry["command_wait"] = active
            entry["wait_started_at" if active else "turn_started_at"] = now_iso()
            finish_trace.command_wait(request["id"], active, details)
        else:
            finish_trace.command_wait_processes(request["id"], details)
        root = request.get("project_root") or self.core.root
        try:
            with self.core.project_context(root):
                self.core.publish()
        except Exception as err:
            self._record_drive_failure(request["run_id"], err, root)

    async def _live_turn_saved(self, request, entry=None):
        entry = entry or getattr(self.core, 'live_inputs', {}).get(_trace_id(request))
        if entry is None or not entry.get("saving"):
            return
        entry["saving"] = False
        entry["unsaved"] = max(0, entry["unsaved"] - 1)
        entry["saved"] += 1
        await self._settle_live_close(entry["request"], entry)

    async def _skip_live_turn(self, request, entry):
        entry["unsaved"] = max(0, entry["unsaved"] - 1)
        await self._settle_live_close(request, entry)

    async def _settle_live_close(self, request, entry):
        if entry.get("relay"):
            return
        if entry["unsaved"] or not entry["saved"]:
            return
        if entry.get("input_closed") and not entry.get("settled"):
            entry["settled"] = True
            await self._close_live_input(request, False, entry)
            finish_trace.mark(request["id"], "live_closed")
            await self.resend_queued_inputs_async(request["run_id"])
        hold = entry.get("hold")
        if entry.get("process_ended") and hold is not None and hold.release():
            finish_trace.mark(request["id"], "lock_released")

    async def _close_live_input(self, request, failed, entry=None, *, clear_mode=False):
        entry = entry if entry is not None else {}
        if entry.get("process_ended") and entry.get("hold") is not None:
            entry["hold"].mark_ended(self)
        async with self.core.project_save_lock():
            if not (self.find_run(request["run_id"]).get("live_input_active") or entry.get("live")):
                return
            has_owner = "process_owner" in request
            owner = request["process_owner"] if has_owner else None
            if has_owner:
                self.core.pending_owners[request["id"]] = owner

            def close(candidate):
                run = require_run(candidate, request["run_id"])
                if run.get("live_input_request_id") in (None, request["id"]):
                    run.pop("live_input_active", None)
                    run.pop("live_input_request_id", None)
                if clear_mode:
                    run.pop("live_input_mode", None)
                pending = any(d.get("request_id") == request["id"] and d["status"] == "next_turn"
                              and not d.get("reply_request_id") for m in candidate["messages"] for d in deliveries(m))
                already_closed = entry.get("closed_status") and not failed
                if run["status"] == request_states.RUNNING and not already_closed:
                    if run.get("stopped_by_user"):
                        self.core.engine.stop(candidate, run["id"])
                    elif failed or pending:
                        request_states.transition_run(run, request_states.FAILED, error=server_text(None, "chat_live_result_missing"))
                    else:
                        request_states.transition_run(
                            run, request_states.COMPLETED if run["turn"] >= run["max_turns"] else request_states.RUNNING)
                    entry["closed_status"] = True

            await state_edit.edit_async(self.core, close, rooms=[request["room_id"]])
            if has_owner and self.core.pending_owners.get(request["id"]) is owner:
                self.core.pending_owners.pop(request["id"], None)

    async def _await_live_process_end(self, task):
        if task is None or task.done():
            return
        await asyncio.wait({task}, timeout=PROCESS_END_WAIT_SECONDS)
        if not task.done():
            raise RuntimeError("이전 호출의 프로세스가 끝나지 않아 표시 재요청을 보내지 못했습니다.")

    def _finish_chat_trace(self, request):
        trace = _trace_id(request)
        finish_trace.mark(trace, "run_closed")
        finish_trace.close(trace)

    async def _fail_driven_run(self, run_id, err):
        def fail(candidate):
            run = find_run(candidate, run_id)
            if run is None or run["status"] not in request_states.ACTIVE or run.get("stopped_by_user"):
                return state_edit.SKIP
            text = str(err) or type(err).__name__
            request_states.transition_run(run, request_states.FAILED, error=text)
            run.pop("live_input_active", None)
            run.pop("live_input_request_id", None)
            for request in candidate["requests"]:
                if request["run_id"] == run_id and request["status"] in request_states.ACTIVE:
                    request_states.transition_request(request, request_states.FAILED, error=text)

        try:
            room_id = (find_run(self.core.state, run_id) or {}).get("room_id")
            if room_id is not None:
                await state_edit.edit_async(self.core, fail, rooms=[room_id])
        except Exception as save_error:
            self._record_drive_failure(run_id, save_error, self.core.root)
