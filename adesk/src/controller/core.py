from __future__ import annotations

import asyncio
import contextvars
import os
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import queue
import threading

from ..texts import server_text

from ..message_rules import is_request_answer
from ..fileio import file_mutex
from ..cli_runner import CliRunner
from ..conversation import ConversationEngine
from ..conversation.basics import all_messages, all_requests, find_request, require_request, set_messages
from ..plan.proposals_state import all_proposals, set_proposals
from ..project.rooms_state import active_room_id
from ..storage.store import LocalStore, DEFAULT_WEB_NAMES
from ..storage.store_settings import has_settings, state_settings
from ..task.start_guard import TaskManager

from .core_background import ControllerBackgroundMixin
from .core_slots import ControllerSlotsMixin
from .core_state import ControllerStateMixin
from .core_recovery import ControllerRecoveryMixin
from .core_slot_locks import ControllerSlotLocksMixin
from .core_view import ControllerViewMixin
from .loop_watch import LoopWatch

SHUTDOWN_WAIT_SECONDS = 10


def now_iso():
    return datetime.now(timezone.utc).isoformat()


_SLOT_ROOT: contextvars.ContextVar[str | None] = contextvars.ContextVar("adesk_slot_root", default=None)
_STATE_SCALARS = frozenset((str, int, bool, float, type(None)))


def _copy_snapshot(value, memo):
    value_type = type(value)
    if value_type in _STATE_SCALARS:
        return value
    key = id(value)
    if key in memo:
        return memo[key]
    if value_type is dict and all(type(field) is str for field in value):
        result = memo[key] = value.copy()
        for field, item in value.items():
            if type(item) not in _STATE_SCALARS:
                result[field] = _copy_snapshot(item, memo)
        return result
    if value_type is list:
        result = memo[key] = []
        result.extend(_copy_snapshot(item, memo) for item in value)
        return result
    return deepcopy(value, memo)


def _norm_slot_root(root) -> str | None:
    if not root or not str(root).strip():
        return None
    text = str(root).strip()
    try:
        return os.path.normcase(str(Path(text).resolve()))
    except OSError:
        return os.path.normcase(text)


class ControllerCore(ControllerSlotsMixin, ControllerViewMixin, ControllerBackgroundMixin,
                     ControllerSlotLocksMixin, ControllerRecoveryMixin, ControllerStateMixin):
    PART_DEPENDENCIES = (
        "chat", "cli_runs", "hub", "plan_records", "plan_review", "projects", "task_execution", "usage", "window",
    )

    def __init__(self, parts, store=None, runner=None, profiles=None):
        self.parts = parts
        self.ensure_slots()
        self.store = store if store is not None else LocalStore()
        self.runner = runner if runner is not None else CliRunner()
        self.profiles = profiles or {}
        self.engine = ConversationEngine(self.store.data_dir)
        self.task_manager = TaskManager()
        self.events = queue.Queue()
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
        self.app_lock = file_mutex(self.store.data_dir / "app.lock", timeout=0)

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

    def call(self, coroutine, timeout=30):
        if self.closed:
            coroutine.close()
            raise RuntimeError(server_text(None, "core_closed"))
        name = coroutine.cr_code.co_name.lstrip("_")
        future = asyncio.run_coroutine_threadsafe(self.dispatch_call(coroutine), self.loop)
        try:
            return future.result(timeout=timeout)
        except TimeoutError:
            if future.done():
                raise
            message = server_text(None, "core_call_timeout", name=name, timeout=timeout)
            root = self.root
            self.store.records.error("app_call_timeout", message, project_root=root)
            future.add_done_callback(lambda done: self.report_late_failure(done, name, root))
            raise TimeoutError(message) from None

    def report_late_failure(self, future, name, root):
        if future.cancelled() or future.exception() is None:
            return
        late = f"앱 호출 {name}이(가) 시간 초과 뒤 실패했습니다: {future.exception()}"
        self.store.records.error("app_call_late_failure", late, project_root=root)
        self.events.put({"type": "ERROR", "error": late})

    async def dispatch_call(self, coroutine):
        name = coroutine.cr_code.co_name
        allowed = name in ("_begin_update", "_end_update", "_update_blockers", "_update_ready", "_shutdown", "_get_state")
        update_pending, update_closing = self.parts.window.update_gate()
        if update_pending and not allowed:
            allowed = (not update_closing and name.startswith(
                ("_save_", "_stop_", "_read_", "_list_", "_preview_")))
            if not allowed:
                coroutine.close()
                raise RuntimeError(server_text(None, "core_update_pending"))
        calls = self.bridge_calls
        task = asyncio.current_task()
        calls.add(task)
        try:
            return await coroutine
        finally:
            calls.discard(task)

    def snapshot(self, *, message_view=None, proposal_view=None):
        source = self.state
        if message_view is not None and not self.pending_results:
            source = dict(source, messages=message_view(all_messages(source)))
            if proposal_view is not None:
                set_proposals(source, proposal_view(all_proposals(source)))
            message_view = None
        state = _copy_snapshot(source, {})
        pending_owners = self.pending_owners
        pending_results = self.pending_results
        for request in all_requests(state):
            owner = pending_owners.get(request["id"])
            if owner is not None:
                request["process_owner"] = deepcopy(owner)
                request["pid"] = owner["pid"]
        for request_id, result in pending_results.items():
            if result.get("kind") == "task" and not result.get("storage_failure"):
                trial = _copy_snapshot(state, {})
                try:
                    self.parts.task_execution.apply_task_result(trial, request_id, result)
                except Exception as err:
                    request = require_request(state, request_id)
                    self.parts.task_execution.record_task_result_error(request, err)
                    result = self.parts.task_execution.preserve_failed_task_result(request, result, err)
                    pending_results[request_id] = result
                else:
                    state = trial
                    continue
            if result.get("storage_failure"):
                self.parts.task_execution.apply_failed_task_result(state, request_id, result)
                continue
            req = find_request(state, request_id)
            if req is not None and "billing" in result:
                req["billing"] = result["billing"]
            if req is not None and "usage" in result:
                req["usage"] = deepcopy(result["usage"])
            message_stamp = None
            if "message_id" in result and "created_at" in result:
                message_stamp = (result["message_id"], result["created_at"])
            if self.engine.complete(state, request_id, result["agent_id"], result["text"],
                                    failed=result["failed"],
                                    message_stamp=message_stamp):
                message = next(item for item in all_messages(state) if is_request_answer(item, request_id))
                if result.get("chat"):
                    self.parts.chat.apply_chat_outcome(state, message, result["chat"])
                self.parts.plan_review.apply_message_effects(state, message, result.get("executor_usage"))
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
