from __future__ import annotations

import asyncio
import contextvars
import os
from concurrent.futures import Future
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import queue
import threading
import time

from ..texts import server_text

from ..fileio import file_mutex
from ..cli_runner import CliRunner
from ..conversation import ConversationEngine
from ..conversation.basics import all_messages, all_requests, all_runs, set_messages, set_requests, set_runs
from ..plan.proposals_state import all_proposals, set_proposals
from ..project.rooms_state import active_room_id
from ..storage.store import LocalStore, DEFAULT_WEB_NAMES, store_data_dir, store_records
from ..storage.store_settings import has_settings, state_settings
from ..task.start_guard import TaskManager

from .core_background import ControllerBackgroundMixin
from .core_slots import ControllerSlotsMixin
from .core_state import ControllerStateMixin
from .core_recovery import ControllerRecoveryMixin
from .core_slot_locks import ControllerSlotLocksMixin
from .core_view import ControllerViewMixin
from ..storage.state_copy import copy_state
from .loop_watch import LoopWatch

SHUTDOWN_WAIT_SECONDS = 10
_CANCELLABLE_READS = frozenset(("_get_state", "_get_project_map"))


def now_iso():
    return datetime.now(timezone.utc).isoformat()


_SLOT_ROOT: contextvars.ContextVar[str | None] = contextvars.ContextVar("adesk_slot_root", default=None)


def _norm_slot_root(root) -> str | None:
    if not root or not str(root).strip():
        return None
    text = str(root).strip()
    try:
        return os.path.normcase(str(Path(text).resolve()))
    except OSError:
        return os.path.normcase(text)


class EventQueue(queue.Queue):
    def __init__(self):
        super().__init__()
        self._recorder = contextvars.ContextVar("adesk_event_recorder", default=None)

    @contextmanager
    def recording(self):
        types = set()
        token = self._recorder.set(types)
        try:
            yield types
        finally:
            self._recorder.reset(token)

    def put(self, item, block=True, timeout=None):
        types = self._recorder.get()
        if types is not None and isinstance(item, dict):
            types.add(item.get("type"))
        super().put(item, block, timeout)


class ControllerCore(ControllerSlotsMixin, ControllerViewMixin, ControllerBackgroundMixin,
                     ControllerSlotLocksMixin, ControllerRecoveryMixin, ControllerStateMixin):
    PART_DEPENDENCIES = (
        "chat", "cli_runs", "hub", "plan_review", "projects", "remote", "task_execution", "usage", "window",
    )

    def __init__(self, parts, store=None, runner=None, profiles=None):
        self.parts = parts
        self.ensure_slots()
        self.store = store if store is not None else LocalStore()
        self.runner = runner if runner is not None else CliRunner()
        self.profiles = profiles or {}
        self.engine = ConversationEngine(store_data_dir(self.store))
        self.task_manager = TaskManager()
        self.events = EventQueue()
        self._publish_seq = time.time_ns() // 1_000_000
        self.tasks = {}
        self.pending_owners = {}
        self.web_names = deepcopy(DEFAULT_WEB_NAMES)
        self.pending_results = {}
        self.storage_error = None
        self.older_state = None
        self.project_lock = None
        self.startup_error = None
        self.startup_recovery = None
        self.closed = False
        self.bridge_calls = set()
        self.plan_view_cache = {}
        self.operator_name = ""
        self._feed_window = None
        self.archive_feed = None
        self.app_lock = file_mutex(store_data_dir(self.store) / "app.lock", timeout=0)

    @property
    def feed_window(self):
        return self._feed_window

    @feed_window.setter
    def feed_window(self, value):
        self._feed_window = value
        archive = self.archive_feed
        if archive is not None:
            active = active_room_id(self.state) if isinstance(self.state, dict) else None
            if (archive.get("root"), archive.get("room_id")) != (self.root, active):
                self.archive_feed = None

    def start(self):
        self.app_lock.__enter__()
        executor = loop = thread = watch = None
        try:
            executor = self.parts.chat.initialize_session_cleanup()
            self.loop = loop = asyncio.new_event_loop()
            self.thread = thread = threading.Thread(target=self.run_loop, daemon=True, name="local-controller")
            self.loop_watch = watch = LoopWatch(loop, thread, self.record_loop_stall)
            thread.start()
            watch.start()
            self.call(self.initialize())
            self.parts.cli_runs.last_cli_runs = deepcopy(self.parts.cli_runs.cli_runs())
        except BaseException as error:
            cleanup = []
            if watch is not None:
                cleanup.append(watch.stop)
            cleanup.append(self.release_all_project_locks)
            if executor is not None:
                cleanup.append(executor.shutdown)
            if thread is not None and thread.ident is not None:
                cleanup.extend((lambda: loop.call_soon_threadsafe(loop.stop), lambda: thread.join(timeout=5)))
            if loop is not None:
                cleanup.append(loop.close)
            cleanup.append(lambda: self.app_lock.__exit__(None, None, None))
            for release in cleanup:
                try:
                    release()
                except BaseException as cleanup_error:
                    error.add_note(str(cleanup_error))
            raise

    def call(self, coroutine, timeout=30, cancel_on_timeout=False):
        if self.closed:
            coroutine.close()
            raise RuntimeError(server_text(None, "core_closed"))
        method = coroutine.cr_code.co_name
        name = method.lstrip("_")
        reader = Future() if cancel_on_timeout or method in _CANCELLABLE_READS else None
        future = asyncio.run_coroutine_threadsafe(self.dispatch_call(coroutine, reader), self.loop)
        try:
            return future.result(timeout=timeout)
        except TimeoutError:
            if future.done():
                return future.result()
            root = self.root
            if reader is not None:
                finished = threading.Event()
                future.add_done_callback(lambda done: finished.set())
                if not reader.cancel():
                    reader.add_done_callback(lambda started: self.loop.call_soon_threadsafe(started.result().cancel))
                finished.wait(None if cancel_on_timeout else 0.1)
            if cancel_on_timeout and not future.cancelled() and future.exception() is None:
                return future.result()
            cancelled = cancel_on_timeout or reader is not None and future.cancelled()
            key = "core_call_read_cancelled" if cancelled else "core_call_timeout"
            if cancel_on_timeout:
                key = "core_call_timeout_cancelled"
            message = server_text(None, key, name=name, timeout=timeout)
            store_records(self.store).error("app_call_timeout", message, project_root=root)
            if not cancelled:
                future.add_done_callback(lambda done: self.report_late_failure(done, name, root))
            raise TimeoutError(message) from None

    def report_late_failure(self, future, name, root):
        if future.cancelled() or future.exception() is None:
            return
        late = server_text(None, "core_call_late_failure", name=name, detail=str(future.exception()))
        store_records(self.store).error("app_call_late_failure", late, project_root=root)
        self.events.put({"type": "ERROR", "error": late})

    async def dispatch_call(self, coroutine, reader=None):
        name = coroutine.cr_code.co_name
        allowed = name in ("_begin_update", "_end_update", "_update_blockers", "_update_ready", "_shutdown",
                           "_resume_after_close_failure", "_get_state")
        update_pending, update_closing = self.parts.window.update_gate()
        if update_pending and not allowed:
            allowed = (not update_closing and name.startswith(
                ("_save_", "_stop_", "_read_", "_list_", "_preview_")))
            if not allowed:
                coroutine.close()
                items = [] if update_closing else self.parts.window.update_running_items()
                if not items:
                    raise RuntimeError(server_text(None, "core_update_closing"))
                lines = "\n".join(f"· {item}" for item in items)
                raise RuntimeError(server_text(None, "core_update_pending", items=lines))
        calls = self.bridge_calls
        task = asyncio.current_task()
        calls.add(task)
        try:
            if reader is not None:
                if not reader.set_running_or_notify_cancel():
                    coroutine.close()
                    raise asyncio.CancelledError
                reader.set_result(task)
            return await coroutine
        finally:
            calls.discard(task)

    def snapshot(self, *, message_view=None, proposal_view=None, room_view=None):
        source = self.state
        if message_view is not None and not self.pending_results:
            source = dict(source, messages=message_view(all_messages(source)))
            if proposal_view is not None:
                set_proposals(source, proposal_view(all_proposals(source)))
            if room_view is not None:
                set_runs(source, room_view(all_runs(source)))
                set_requests(source, room_view(all_requests(source)))
            message_view = None
        state = copy_state(source)
        pending_owners = self.pending_owners
        pending_results = self.pending_results
        for request in all_requests(state):
            owner = pending_owners.get(request["id"])
            if owner is not None:
                request["process_owner"] = deepcopy(owner)
                request["pid"] = owner["pid"]
        for request_id, result in pending_results.items():
            if result.get("kind") == "task":
                state = self.parts.task_execution.apply_pending_task_result(state, request_id, result)
            else:
                self.parts.chat.apply_pending_reply(state, request_id, result)
        if has_settings(state):
            settings = state_settings(state)
            settings["web_urls"] = deepcopy(self.web_urls)
            settings["web_names"] = deepcopy(self.web_names)
            settings["text_scale"] = self.text_scale
        if message_view is not None:
            set_messages(state, message_view(all_messages(state)))
        if self.storage_error:
            state["runtime_error"] = self.storage_error
        if self.startup_error:
            state["startup_error"] = self.startup_error
        return state

    def get_state(self):
        return self.call(self.get_state_async())

    async def _get_state(self):
        changed, _ = await self.prepare_plan_views()
        if changed:
            return self.publish()
        return self.public_snapshot()

    get_state_async = _get_state

    def drain_events(self):
        events = []
        while True:
            try:
                events.append(self.events.get_nowait())
            except queue.Empty:
                return events
