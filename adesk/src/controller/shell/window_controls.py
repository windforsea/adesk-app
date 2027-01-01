# -*- coding: utf-8 -*-
from __future__ import annotations

from ...conversation import request_states
from ...texts import server_text
import asyncio
import json
import logging
import sys
from pathlib import Path
import threading
import time

from ...conversation.basics import all_requests, all_runs, find_request, find_run
from ...project.rooms_state import find_room
from ...shell import main_view_host
from ...storage.store import RevisionConflict, StoreError
from ...task.locks_state import has_locks
from .. import core, state_edit

from .input_delay_log import InputDelayLog
from .update_view import WindowUpdateView
from .webview_watch import WebViewWatch
from .window_pulse import WindowPulse

logger = logging.getLogger(__name__)


async def _finish_before_cancel(awaitable):
    task = asyncio.ensure_future(awaitable)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await asyncio.wait([task])
        raise

DECISION_KIND_TEXTS = {
    "plan": "decision_toast_plan",
    "question": "decision_toast_question",
    "boundary": "decision_toast_boundary",
}


class WindowPart(WindowUpdateView):
    PART_DEPENDENCIES = ("chat", "cli_runs", "git", "hub", "remote", "settings", "task_execution", "usage")

    def __init__(self, core, parts):
        self.core = core
        self.parts = parts
        self._window = None
        self._input_delays = InputDelayLog()
        self._window_pulse = None
        self._webview_watch = None
        self._disconnect_watch = None
        self._pulse_closed = False
        self._pulse_lock = threading.Lock()
        self._window_maximized = False
        self._host = None
        self.folder_dialog = None
        self._force_closing = False
        self.update_pending = False
        self.update_closing = False

    def update_gate(self):
        return self.update_pending, self.update_closing

    def bind_window(self, window):
        self._window = window

    def bind_host(self, host):
        self._host = host

    def request_attention(self):
        host, window = self._host, self._window
        if host is None:
            return
        try:
            host.post(window, lambda: host.flash(window))
        except Exception:
            pass

    def notify_decisions(self, decisions, settings=None):
        host, window = self._host, self._window
        if not decisions or host is None:
            return
        first = decisions[0]
        if len(decisions) == 1:
            title = server_text(settings, DECISION_KIND_TEXTS.get(first.get("kind"), "decision_toast_plan"))
        else:
            title = server_text(settings, "decision_toast_multiple", count=len(decisions))
        project_root = first.get("project_root") or ""
        project_name = Path(project_root).name if project_root else server_text(settings, "window_project_fallback")
        room_title = first.get("room_title") or server_text(settings, "window_room_fallback")
        body = f"{project_name} · {room_title}"
        room_id = first.get("room_id")

        def on_click():
            host.activate(window)
            if self.core is not None:
                self.core.events.put({
                    "type": "DECISION_NOTICE_OPEN",
                    "project_root": project_root,
                    "room_id": room_id,
                })

        def deliver():
            if host.is_foreground(window) is not False:
                return
            try:
                host.toast.show(title, body, on_click)
            except Exception as exc:
                logger.warning("Failed to show decision notification: %s", exc)

        try:
            host.post(window, deliver)
        except Exception as exc:
            logger.warning("Failed to schedule decision notification: %s", exc)

    def bind_folder_dialog(self, callback):
        self.folder_dialog = callback

    def set_window_maximized(self, maximized):
        self._window_maximized = maximized
        self._window.evaluate_js(
            "window.ADesk && window.ADesk.common.updateWindowState && "
            "window.ADesk.common.updateWindowState(" + json.dumps(self._window_state(), separators=(",", ":")) + ")"
        )

    def _ensure_window_pulse(self, records):
        if not records.collecting():
            return None
        with self._pulse_lock:
            if self._window_pulse is not None:
                return self._window_pulse
            host, window = self._host, self._window
            if host is None or window is None or self.core.closed or self._force_closing or self._pulse_closed:
                return None
            pulse = WindowPulse(lambda job: host.post(window, job))
            self._window_pulse = pulse
            pulse.start()
        if sys.platform == "win32" and getattr(host, "gui", None) == "edgechromium":
            try:
                host.post(window, lambda: self._connect_watch(window, records, pulse))
            except Exception:
                logger.debug("WebView2 watch unavailable")
        return pulse

    def _connect_watch(self, window, records, pulse):
        with self._pulse_lock:
            if pulse is not self._window_pulse or not records.collecting():
                return
            watch = WebViewWatch(lambda data: self._input_delays.failure(records, data))
            try:
                self._disconnect_watch = main_view_host.watch_processes(window, watch.update, watch.failed)
            except Exception:
                logger.debug("WebView2 process events unavailable")
            self._webview_watch = watch
            watch.start()

    def _stop_window_pulse(self):
        with self._pulse_lock:
            pulse = self._window_pulse
            self._window_pulse = None
            self._pulse_closed = True
            watch, self._webview_watch = self._webview_watch, None
            disconnect, self._disconnect_watch = self._disconnect_watch, None
        if disconnect:
            try:
                self._host.post(self._window, disconnect)
            except Exception:
                logger.debug("WebView2 watch already closed")
        if watch:
            watch.stop()
        if pulse is not None:
            pulse.stop()

    def record_input_delays(self, items):
        received = time.monotonic()
        records = self.core.store.records
        pulse = self._ensure_window_pulse(records)
        return self._input_delays.record(records, items, received=received, window_pulse=pulse,
                                         watch=self._webview_watch)

    def window_get_state(self):
        host = self._host
        foreground = None if host is None else host.is_foreground(self._window)
        return dict(self._window_state(), foreground=foreground)

    def _window_state(self):
        return {"ok": True, "maximized": self._window_maximized,
                "resizable": hasattr(self._window, "_begin_resize"),
                "movable": hasattr(self._window, "_begin_move")}

    def window_start_resize(self, direction):
        if direction not in ("n", "s", "e", "w", "ne", "nw", "se", "sw"):
            return {"ok": False, "error": server_text(None, "window_resize_direction_invalid")}
        if self._window_state()["maximized"] or not hasattr(self._window, "_begin_resize"):
            return {"ok": False, "error": server_text(None, "window_resize_unavailable")}
        self._window._begin_resize(direction)
        return {"ok": True}

    def window_start_move(self):
        if not hasattr(self._window, "_begin_move"):
            return {"ok": False, "error": server_text(None, "window_move_unavailable")}
        self._window._begin_move()
        return {"ok": True}

    def window_minimize(self):
        self._window.minimize()
        return {"ok": True}

    def window_toggle_maximize(self):
        maximized = not self._window_state()["maximized"]
        if maximized:
            self._window.maximize()
        else:
            self._window.restore()
        self.set_window_maximized(maximized)
        return self._window_state()

    def window_close(self):
        self._window.destroy()
        return {"ok": True}

    async def _begin_update(self):
        self.update_pending = True
        self.update_closing = False
        self.core.events.put({"type": "ERROR", "error": server_text(None, "window_update_waiting")})

    async def _end_update(self):
        self.update_pending = self.update_closing = False

    async def _update_ready(self):
        if await self._update_blockers():
            return False
        self.update_closing = True
        return True

    def _update_project(self, slot):
        return Path(slot.root).name if slot.root else server_text(None, "window_project_fallback")

    def update_running_items(self):
        slots = list(self.core.open_slots())
        active_rooms = set()

        def room(slot, room_id):
            found = find_room(slot.state, room_id)
            return f"{self._update_project(slot)} · {(found or {}).get('title') or server_text(None, 'window_room_fallback')}"

        def request_room(request_id):
            for slot in slots:
                request = find_request(slot.state, request_id)
                if request is not None:
                    return slot, request.get("room_id")
            return None, None

        blockers = []
        if self.parts.settings.cli_setup_jobs:
            blockers.append(server_text(None, "window_blocker_cli_setup"))
        blockers += [server_text(None, "window_blocker_git_init", name=Path(root).name) for root in self.parts.git.git_initializing]
        if any(task is not asyncio.current_task() and not task.done()
               for task in getattr(self.core, 'bridge_calls', set())):
            blockers.append(server_text(None, "window_blocker_bridge"))
        work = []
        for slot in slots:
            runs = {run.get("id"): run for run in all_runs(slot.state)}
            for run_id in slot.tasks:
                room_id = runs.get(run_id, {}).get("room_id")
                active_rooms.add((slot.root, room_id))
                work.append(server_text(None, "window_blocker_task", room=room(slot, room_id)))
            for (room_id, _agent), call in slot.chat_calls.items():
                if call["lock"].locked():
                    active_rooms.add((slot.root, room_id))
                    work.append(server_text(None, "window_blocker_chat", room=room(slot, room_id)))
            if slot.task_committing:
                work.append(server_text(None, "window_blocker_task_commit", project=self._update_project(slot)))
        for request_id, record in getattr(self.core.runner, "_active_processes", {}).items():
            owner = record.get("owner") if isinstance(record, dict) else None
            unresolved = isinstance(owner, dict) and owner.get("cleanup_status") == "unresolved"
            slot, room_id = request_room(request_id)
            if not unresolved and room_id and (slot.root, room_id) in active_rooms:
                continue
            label = server_text(None, "window_blocker_cli_cleanup" if unresolved else "window_blocker_cli_run")
            where = room(slot, room_id) if slot is not None else ""
            blockers.append(f"{label}: {where}" if where else label)
        return list(dict.fromkeys(blockers + work))

    async def _update_blockers(self):
        blockers = self.update_running_items()
        if blockers:
            return blockers
        project = self._update_project
        for slot in list(self.core.open_slots()):
            with self.core.project_context(slot.root):
                await self.core.flush_owners_async()
                if self.core.storage_error:
                    raise StoreError(server_text(None, "window_update_storage_error", project=project(slot), detail=self.core.storage_error))
                if slot.older_state:
                    raise StoreError(server_text(None, "window_update_older_state", project=project(slot)))
                owned = server_text(None, "window_update_owned", project=project(slot))
                state = slot.state
                if has_locks(state):
                    raise StoreError(owned)
                for request in all_requests(state):
                    owner = request.get("process_owner") or {}
                    scope = owner.get("scope_evidence") or {}
                    if (request.get("status") in request_states.ACTIVE
                            or owner and owner.get("cleanup_status") not in ("exited", "reaped")
                            or request.get("pid") and not owner
                            or scope.get("active_processes", 0) != 0 or scope.get("root_ended") is False):
                        raise StoreError(owned)
        return []

    begin_update = _begin_update
    end_update = _end_update
    update_blockers = _update_blockers
    update_ready = _update_ready

    async def _shutdown(self):
        if self.parts.settings.cli_setup_jobs:
            raise RuntimeError(server_text(None, "window_close_cli_setup"))
        pool = getattr(self.core.runner, "connections", None)
        try:
            await self._shutdown_services(pool)
        except BaseException:
            if not self._force_closing:
                self._resume_services(pool)
            raise

    def _resume_services(self, pool):
        hub = getattr(self.parts, "hub", None)
        remote = getattr(self.parts, "remote", None)
        restores = [
            pool.resume_after_shutdown if pool else None,
            self.parts.usage.usage_manager.resume_after_shutdown,
            self.parts.cli_runs.resume_managed_programs,
            hub.resume_after_shutdown if hub is not None else None,
            self.core.resume_plan_view_refresh,
            remote.resume if remote is not None else None,
        ]
        for restore in filter(None, restores):
            try:
                restore()
            except Exception:
                logger.warning("Failed to restore a service after shutdown failure", exc_info=True)

    async def _shutdown_services(self, pool):
        self._close_remote()
        usage_task = asyncio.create_task(self.parts.usage.usage_manager.shutdown())
        try:
            _, pending = await asyncio.wait([usage_task], timeout=core.SHUTDOWN_WAIT_SECONDS)
        except asyncio.CancelledError:
            usage_task.cancel()
            await asyncio.wait([usage_task])
            raise
        if pending:
            usage_task.cancel()
            raise TimeoutError(server_text(None, "window_close_usage_timeout"))
        if not usage_task.cancelled():
            usage_task.exception()
        if self._force_closing:
            return
        if pool:
            await _finish_before_cancel(pool.close(shutdown=True))
        delegations = await self.parts.chat.cancel_chat_delegations()
        for slot in self.core.open_slots():
            async with self.core.project_save_lock(slot.root):
                for run_id in list(self.core.tasks):
                    for attempt in range(2):
                        candidate = self.core.snapshot()
                        run = find_run(candidate, run_id)
                        if run is None:
                            break
                        self.core.engine.stop(candidate, run_id)
                        try:
                            await state_edit.put_async(self.core, candidate, rooms=[run["room_id"]])
                            break
                        except RevisionConflict:
                            if attempt:
                                raise
                            self.core.state = self.core.store.load_state(self.core.root, recover=False)
                            state_edit.reloaded(self.core)
        tasks = ([task for slot in self.core.open_slots() for task in list(slot.tasks.values())]
                 + list(self.parts.task_execution.user_accept_relays))
        for task in tasks:
            task.cancel()
        tasks.extend(delegations)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + core.SHUTDOWN_WAIT_SECONDS
        while tasks:
            done, pending = await asyncio.wait(tasks, timeout=max(0, deadline - loop.time()))
            if pending:
                raise TimeoutError(server_text(None, "window_close_task_timeout"))
            for task in done:
                if not task.cancelled():
                    task.exception()
            if self._force_closing:
                return
            tasks = await self.parts.chat.cancel_chat_delegations()
        if self._force_closing:
            return
        for slot in self.core.open_slots():
            with self.core.project_context(slot.root):
                await self.core.flush_owners_async()
                if self.core.storage_error:
                    raise StoreError(server_text(None, "window_close_unsaved"))
        hub = getattr(self.parts, "hub", None)
        if hub is not None:
            await hub.shutdown()
        await self.core.stop_plan_view_refresh()
        managed = await _finish_before_cancel(asyncio.to_thread(
            self.parts.cli_runs.shutdown_managed_programs,
            timeout=core.SHUTDOWN_WAIT_SECONDS,
        ))
        if not managed.get("ok"):
            errors = managed.get("errors") or []
            detail = "; ".join(str(item.get("error") or item) for item in errors)
            raise RuntimeError(server_text(None, "window_close_managed_programs_failed", detail=detail))

    shutdown = _shutdown

    def _close_remote(self):
        remote = getattr(self.parts, "remote", None)
        if remote is not None:
            remote.close()

    def close(self):
        if self.core.closed or self._force_closing:
            return
        self.core.call(self._shutdown(), cancel_on_timeout=True)
        if self._force_closing:
            return
        try:
            self.parts.chat.flush_session_cleanup(timeout=core.SHUTDOWN_WAIT_SECONDS)
        except Exception as err:
            if self._force_closing:
                return
            self.core.call(self._resume_after_close_failure())
            raise TimeoutError(server_text(None, "window_close_session_cleanup_failed")) from err
        self.parts.chat.session_cleanup_executor.shutdown(wait=False)
        self._stop_window_pulse()
        self.core.loop.call_soon_threadsafe(self.core.loop.stop)
        self.core.thread.join(timeout=5)
        if self.core.thread.is_alive():
            raise TimeoutError(server_text(None, "window_close_thread_timeout"))
        self.core.loop.close()
        self.core.closed = True
        self.core.release_all_project_locks()
        self.core.app_lock.__exit__(None, None, None)

    async def _resume_after_close_failure(self):
        self._resume_services(getattr(self.core.runner, "connections", None))

    def force_close(self):
        self._force_closing = True
        self.core.closed = True
        self._stop_window_pulse()
        self._close_remote()
        for record in list(getattr(self.core.runner, "_active_processes", {}).values()):
            job = record.get("job")
            if job is not None:
                try:
                    job.close()
                except OSError as err:
                    self.core.events.put({"type": "ERROR", "error": str(err)})
        cli_runs = getattr(self.parts, "cli_runs", None)
        if cli_runs is not None:
            managed = cli_runs.force_shutdown_managed_programs(timeout=core.SHUTDOWN_WAIT_SECONDS)
            if not managed.get("ok"):
                for item in managed.get("errors") or []:
                    self.core.events.put({"type": "ERROR", "error": server_text(None, "window_force_close_failed", detail=item.get("error") or item)})
        loop = getattr(self.core, 'loop', None)
        if loop is not None and loop.is_running():
            try:
                asyncio.run_coroutine_threadsafe(self._force_cancel(), loop).result(timeout=core.SHUTDOWN_WAIT_SECONDS)
            except (TimeoutError, RuntimeError) as err:
                self.core.events.put({"type": "ERROR", "error": server_text(None, "window_force_close_failed", detail=err)})
        self.parts.chat.session_cleanup_executor.shutdown(wait=False, cancel_futures=True)
        self.core.release_all_project_locks()

    async def _force_cancel(self):
        pool = getattr(self.core.runner, "connections", None)
        if pool:
            await pool.close(shutdown=True)
        delegations = await self.parts.chat.cancel_chat_delegations()
        tasks = [task for slot in self.core.open_slots() for task in list(slot.tasks.values())] + list(
            self.parts.settings.cli_setup_jobs.values())
        for task in tasks:
            task.cancel()
        tasks.extend(delegations)
        for request_id, record in list(getattr(self.core.runner, "_active_processes", {}).items()):
            if not record.get("job"):
                tasks.append(asyncio.create_task(self.core.runner.cancel(request_id)))
        if tasks:
            done, pending = await asyncio.wait(tasks, timeout=core.SHUTDOWN_WAIT_SECONDS)
            for task in pending:
                task.cancel()
            for task in done:
                if not task.cancelled():
                    task.exception()

        hub = getattr(self.parts, "hub", None)
        if hub is not None:
            await hub.shutdown()

    force_cancel = _force_cancel
