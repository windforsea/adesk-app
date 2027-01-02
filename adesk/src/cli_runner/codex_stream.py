from __future__ import annotations

from ..texts import server_text
import asyncio
import contextlib
import json
from pathlib import Path
import time
import uuid

from ..storage.attachment_prompt import prompt_section
from .. import finish_trace
from .background_wait import RESUME_PROMPT, BackgroundWait
from .call_usage import CodexCallUsage, merge_call_usage
from .codex_app_server import CodexAppServerClosed, CodexAppServerError, CodexAppServerTimeout
from .process import clear_cleanup_error, mark_cleanup_failed
from . import process as cli_process
from .progress import CodexProgressTracker
from .engine_io import display_failed
from .stream_process import StreamEvents
from .live_input import interrupt_grace
from . import cli_paths
from . import codex_app_server


def _valid_notification(method, params):
    if method in ("turn/started", "turn/completed"):
        turn = params.get("turn")
        if not isinstance(turn, dict) or turn.get("id") is None:
            return False
        items = turn.get("items", [])
        return method == "turn/started" or (isinstance(turn.get("status"), str) and isinstance(items, list)
                                            and all(isinstance(item, dict) for item in items))
    if method == "thread/tokenUsage/updated":
        usage = params.get("tokenUsage")
        return isinstance(usage, dict) and all(isinstance(usage.get(key, {}), dict) for key in ("total", "last"))
    if method == "item/completed":
        return isinstance(params.get("item"), dict)
    return True


def user_input(text, attachments=()):
    if attachments:
        text += "\n\n" + prompt_section(attachments, "Codex")
    return [dict(type="text", text=text), *[dict(type="localImage", path=item["path"])
            for item in attachments if item["kind"] == "image"]]


class CodexStream(StreamEvents):
    connection = None
    input_mode = "same_turn"
    wakes_after_background = True

    def __init__(self, runner, request, request_id, model, effort, session_mode, session_id, on_event, *, task_turn=None):
        self.runner, self.request, self.request_id = runner, request, request_id
        self.model, self.effort = model, effort
        self.session_mode, self.session_id, self.on_event = session_mode, session_id, on_event
        self.client = None
        self.lock = asyncio.Lock()
        self.turn_id = None
        self.turn_delivery_id = None
        self.last_result = None
        self.usage_limits = {}
        self.messages = {}
        self.interruption = None
        self.idle_deadline = None
        self.closing = False
        self.usage = CodexCallUsage(resumed=session_mode == "resume")
        self.progress = CodexProgressTracker()
        self.stdout_log = self.stderr_log = self.log_error = None
        self.logged_lines = 0
        self.denied_count = 0
        self.task_turn = task_turn
        self.project_root = request.get("project_root")
        self.turn_after_wait = False
        self.compacted = False
        self.background = BackgroundWait(wakes=self.wakes_after_background,
                                         on_change=self._wait_changed)

    @property
    def event_request_id(self):
        return self.request_id

    def unavailable(self):
        if self.closing or self.client is None or self.client._closing:
            return "stdin_closed"
        if self.client._failure is not None:
            return "process_ended"
        return ""

    async def deliver(self, text, attachments):
        async with self.lock:
            reason = self.unavailable()
            if reason:
                return dict(status="queued", reason=reason, delivery_id=None)
            delivery_id = str(uuid.uuid4())
            try:
                inputs = user_input(text, attachments)
                if self.turn_id is not None:
                    turn_id = self.turn_id
                    if self.client.current_turn_id != turn_id:
                        return dict(status="queued", reason="turn_boundary", delivery_id=None)
                    response = await self.client.steer_turn(inputs, client_user_message_id=delivery_id)
                    if response.get("turnId") != turn_id or self.client.current_turn_id != turn_id:
                        return dict(status="queued", reason="turn_boundary", delivery_id=None)
                    return dict(status="same_turn", reason="", delivery_id=delivery_id)
                if ((self.task_turn is None or self.task_turn.should_close()) and not self.background.holding
                        and (self.idle_deadline is None or time.monotonic() >= self.idle_deadline)):
                    return dict(status="queued", reason="no_active_turn", delivery_id=None)
                await self.start_turn(inputs, delivery_id)
                return dict(status="next_turn", reason="turn_boundary", delivery_id=delivery_id)
            except (RuntimeError, TimeoutError, OSError, ValueError) as err:
                return dict(status="queued", reason=f"delivery_rejected: {err}", delivery_id=None)

    async def interrupt(self):
        state = None

        async def wait():
            nonlocal state
            async with self.lock:
                reason = self.unavailable()
                if reason:
                    return dict(interrupted=False, reason=reason)
                if self.interruption is not None:
                    return dict(interrupted=False, reason="interrupt_pending")
                if self.turn_id is None or self.client.current_turn_id != self.turn_id:
                    return dict(interrupted=False, reason="no_active_turn")
                state = dict(turn_id=self.turn_id, future=asyncio.get_running_loop().create_future())
                self.interruption = state
                await self.client.interrupt_turn()
            return await state["future"]
        try:
            return await asyncio.wait_for(wait(), self.runner.interrupt_timeout)
        except asyncio.TimeoutError:
            return dict(interrupted=False, reason="interrupt_timeout")
        except (RuntimeError, OSError, ValueError) as err:
            return dict(interrupted=False, reason=f"interrupt_rejected: {err}")
        finally:
            if state is not None and self.interruption is state:
                self.interruption = None
                if not state["future"].done() or state["future"].cancelled():
                    self.idle_deadline = None
                if not state["future"].done():
                    state["future"].cancel()

    async def start_turn(self, inputs, delivery_id=None, *, after_wait=False):
        params = dict(model=self.model, effort=self.effort)
        if delivery_id is not None:
            params["clientUserMessageId"] = delivery_id
        if self.connection:
            self.connection.sent = True
            self.connection.sid = self.client.thread_id
        response = await self.client.start_turn(inputs, **params)
        self.turn_id = response["turn"]["id"]
        self.turn_delivery_id = delivery_id
        self.turn_after_wait = after_wait
        self.compacted = False
        self.messages = {}
        self.idle_deadline = None
        self.background.turn_started(fresh=True)

    def denied_warnings(self):
        new = self.client.denied_requests[self.denied_count:]
        self.denied_count += len(new)
        for request in new:
            self._log_line(json.dumps(dict(method="adesk/serverRequestDenied", params=request), ensure_ascii=False))
        return [server_text(None, "cli_codex_request_denied", method=request["method"]) for request in new]

    async def feed(self, message):
        params = message.get("params")
        if message.get("method") == "account/rateLimits/updated" and isinstance(params, dict):
            limits = params.get("rateLimits")
            if isinstance(limits, dict):
                self.usage_limits.update({k: v for k, v in limits.items() if v is not None})
            return
        if not isinstance(params, dict) or params.get("threadId") != self.client.thread_id:
            return
        method = message["method"]
        if not _valid_notification(method, params):
            turn = params.get("turn")
            event_turn = params.get("turnId") or (turn.get("id") if isinstance(turn, dict) else None)
            if self.turn_id is None or event_turn in (None, self.turn_id):
                raise RuntimeError(server_text(None, "cli_codex_notification_invalid", method=method))
            return
        async with self.lock:
            self.background.output()
            if method == "turn/started" and self.turn_id is None and self.background.holding:
                self.turn_id = params["turn"]["id"]
                self.turn_delivery_id = None
                self.turn_after_wait = True
                self.compacted = False
                self.messages = {}
                self.background.turn_started()
            if method == "thread/tokenUsage/updated" and self.turn_id is None and not self.connection:
                self.usage.feed(params["tokenUsage"])
                self.usage.next_turn()
                return
            event_turn = params.get("turnId") or (params.get("turn") or {}).get("id")
            if event_turn != self.turn_id or self.turn_id is None:
                return
            if method in ("item/started", "item/completed"):
                self.background.activity()
            if method == "thread/tokenUsage/updated":
                self.usage.feed(params["tokenUsage"])
            elif method == "item/completed":
                item = params["item"]
                if item.get("type") == "agentMessage":
                    self.messages[item.get("id")] = item.get("text", "")
                elif item.get("type") == "contextCompaction":
                    self.compacted = True
            elif method == "thread/compacted":
                self.compacted = True
            elif method == "turn/completed":
                await self._finish_turn(params["turn"])
            if self.on_event:
                for operation, kind in ((lambda: self.progress.feed(message), "PROGRESS_TEXT"),
                                        (lambda: self.progress.activities(message, self.project_root),
                                         "TOOL_ACTIVITY")):
                    try:
                        for text in operation():
                            self.emit(kind, text=text)
                    except Exception as err:
                        display_failed(kind, err)

    async def _finish_turn(self, turn):
        if turn["status"] == "failed" and self.task_turn is None:
            raise RuntimeError(server_text(None, "cli_codex_chat_failed", detail=turn.get("error")))
        for item in turn.get("items", []):
            if item.get("type") == "agentMessage":
                self.messages[item.get("id")] = item.get("text", "")
            elif item.get("type") == "contextCompaction":
                self.compacted = True
        interrupted = turn["status"] == "interrupted"
        if self.connection and turn["status"] != "completed":
            self.connection.invalid = True
        text = next(reversed(self.messages.values()), "")
        if self.task_turn is not None:
            text = next((item.get("text", "") for item in reversed(turn.get("items", []))
                         if item.get("type") == "agentMessage"), text)
        if not text and interrupted:
            text = "[Request interrupted by user]"
        if (not isinstance(text, str) or not text.strip()) and not (self.task_turn and turn["status"] == "failed"):
            if self.request.get("attachments"):
                raise RuntimeError(server_text(None, "cli_attachment_empty_response"))
            raise RuntimeError(server_text(None, "cli_empty_output"))
        result = dict(text=text.strip(), model=self.model, effort=self.effort,
                      usage=self.usage.result(self.client.thread_id))
        if self.usage_limits:
            result["usage_limits"] = self.usage_limits.copy()
        if self.session_mode is not None:
            session = dict(session_id=self.client.thread_id, **self.usage.context_result())
            if self.compacted:
                session["compacted"] = True
            result["session"] = session
        if self.client.denied_requests:
            result["cli_warning"] = "\n".join(
                server_text(None, "cli_codex_request_denied", method=entry["method"]) for entry in self.client.denied_requests)
        if self.task_turn is not None:
            await self.task_turn.parse_async(dict(turn, text=text, usage=result["usage"]))
            self.task_turn.error = turn.get("error")
            self.task_turn.usage = merge_call_usage(self.task_turn.usage, result["usage"])
            result["usage"] = self.task_turn.usage
        held = (not interrupted
                and (self.task_turn is None or self.task_turn.holds_background())
                and self.background.hold(self.client.job, self.client.process.pid, self.changed))
        if self.task_turn is None:
            self._complete_turn(result)
        self.last_result = result
        self.turn_id = None
        self.turn_delivery_id = None
        state = self.interruption
        if state is not None and state["turn_id"] == turn["id"] and not state["future"].done():
            if interrupted:
                self.idle_deadline = time.monotonic() + interrupt_grace(self.runner, self.request)
            state["future"].set_result(dict(interrupted=interrupted,
                                            reason="" if interrupted else "turn_completed"))
        self.usage.next_turn()
        self.compacted = False
        if not held:
            await self._retry_report(interrupted)

    async def _retry_report(self, interrupted=False):
        prompt = self.task_turn.retry_prompt(interrupted=interrupted) if self.task_turn is not None else None
        if prompt:
            await self.start_turn(user_input(prompt))

    async def _after_background(self):
        await self.start_turn(user_input(RESUME_PROMPT), after_wait=True)

    async def execute(self, prompt, work_dir, process_cwd):
        if self.task_turn is not None:
            self.project_root = process_cwd
            await self.task_turn.start_codex(self, work_dir, process_cwd)
        else:
            await self.start_conversation(work_dir, process_cwd)
        if not self.connection or not self.connection.transport:
            await self.client.initialize()
        thread_params = dict(model=self.model, cwd=str(Path(self.request.get("work_root") or self.request.get("project_root") or process_cwd).resolve()),
                             config=dict(model_reasoning_effort=self.effort))
        if self.task_turn is not None:
            thread_params["cwd"] = str(process_cwd)
            thread_params["config"]["agents.enabled"] = False
        if self.connection and self.connection.transport:
            self.usage.baseline = self.client.usage_total
        elif self.session_mode == "resume":
            await self.client.resume_thread(self.session_id, **thread_params)
        else:
            await self.client.start_thread(ephemeral=self.session_mode is None, **thread_params)
        if self.connection:
            self.client.thread_options = thread_params
        async with self.lock:
            await self.start_turn([dict(type="text", text=prompt), *[dict(type="localImage", path=item["path"])
                                  for item in self.request.get("attachments", []) if item["kind"] == "image"]])
        while True:
            async with self.lock:
                if self.turn_id is None and self.background.holding:
                    if self.background.poll(self.client.job, self.client.process.pid):
                        await self._after_background()
                    elif not self.background.holding and self.task_turn is not None:
                        await self._retry_report()
                if self.turn_id is None and self.last_result is not None and not self.background.holding:
                    if ((self.idle_deadline is not None and time.monotonic() >= self.idle_deadline)
                            or self.idle_deadline is None and (self.task_turn is None or self.task_turn.should_close())):
                        self.closing = True
                        self.client.collect_terminated = self.task_turn is None or self.task_turn.complete
                        if self.task_turn is None:
                            self.display("LIVE_INPUT_CLOSED", reason="stdin_closed")
                        break
            timeout = cli_process.OUTPUT_WAIT_SECONDS
            if self.turn_id is None and not self.background.holding and self.idle_deadline is not None:
                timeout = max(0.0, min(timeout, self.idle_deadline - time.monotonic()))
            cli_process.count_wait("Codex", "output")
            try:
                message = await self.client.next_notification(timeout=timeout, changed=self.changed)
            except asyncio.TimeoutError:
                continue
            finally:
                self.changed.clear()
            self._log_line(json.dumps(message, ensure_ascii=False))
            for warning in self.denied_warnings():
                self.display("TOOL_ACTIVITY", text=warning)
            await self.feed(message)
        return self.last_result

    async def start_conversation(self, work_dir, process_cwd):
        if not self.connection or not self.connection.transport:
            await self.client.start()
        record = self.runner.register_conversation(self.request, self.client.process, self.client.job,
                                                   self, work_dir, process_cwd)
        self.emit("PROCESS_STARTED", owner=record["owner"])

    async def run(self, executable, prompt, work_dir, process_cwd, *, env=None, reader_grace=None, on_output=None):
        self.client = (self.connection and self.connection.transport) or codex_app_server.CodexAppServerClient(
            cli_paths.codex_app_server_command(executable), cwd=process_cwd, env=env,
            reader_grace_seconds=reader_grace, collect_terminated=self.task_turn is None)
        if self.connection:
            self.client.parked = False
            self.client.stderr_tail.clear()
            self.client.denied_requests.clear()
        if on_output is not None:
            self.client.on_output = on_output
        failure = None
        result = None
        try:
            try:
                self._open_logs(work_dir)
                result = await self.execute(prompt, work_dir, process_cwd)
            except (CodexAppServerTimeout, RuntimeError) as err:
                rpc_error = isinstance(err, (CodexAppServerTimeout, CodexAppServerError))
                process_error = rpc_error or isinstance(err, CodexAppServerClosed)
                error = RuntimeError(str(err)) if process_error else err
                error.usage = self.usage.result(self.client.thread_id)
                if self.task_turn is not None:
                    error.codex_process_error = process_error
                    error.codex_rpc_error = rpc_error
                failure = error
                if error is err:
                    raise
                raise error from err
        finally:
            if self.connection and result is not None:
                self.connection.transport = self.client
                self.client.usage_total = self.usage.total or self.usage.baseline
                record = self.runner.release_conversation(self.request_id)
                self._record_run_output(reader_grace, failure, record)
                self.client.park()
            else:
                await self._close_run(reader_grace, failure)
        if self.task_turn is None and not self.connection:
            self.display("LIVE_INPUT_CLOSED", reason="process_ended")
        if isinstance(result, dict) and getattr(self.client, "terminated_processes", None):
            return dict(result, terminated_processes=list(self.client.terminated_processes))
        return result

    async def _close_run(self, reader_grace, failure):
        self.closing = True
        record = self.runner._active_processes.get(self.request_id)
        if record and self.client.process is None and cli_process.never_started(self.client.job):
            cli_process.mark_never_started(record["owner"])
            record["cleanup_pending"] = False
            self.runner._active_processes.pop(self.request_id, None)
        try:
            async with record["cancel_lock"] if record else contextlib.nullcontext():
                try:
                    await self.archive_finished_thread()
                finally:
                    await self.client.close()
        except BaseException as err:
            if record and self.request_id in self.runner._active_processes:
                owner = record["owner"]
                scope = self.client.job.final_evidence if self.client.job else None
                if cli_process.scope_reaped(scope):
                    owner.update(cleanup_status="reaped", scope_evidence=scope)
                    clear_cleanup_error(owner)
                    record["cleanup_pending"] = False
                    self.runner._active_processes.pop(self.request_id, None)
                else:
                    record["cleanup_pending"] = True
                    mark_cleanup_failed(owner, err)
            raise
        else:
            if self.task_turn is None:
                finish_trace.mark(self.request_id, "cli_exit")
                finish_trace.mark(self.request_id, "readers_done")
                if self.client.job:
                    finish_trace.mark(self.request_id, "reaped")
            if record and self.request_id in self.runner._active_processes:
                owner = record["owner"]
                if self.client.job and self.client.job.final_evidence:
                    owner["scope_evidence"] = self.client.job.final_evidence
                scope = owner.get("scope_evidence", {})
                if self.task_turn and not cli_process.scope_reaped(scope):
                    record["cleanup_pending"] = True
                    owner["cleanup_status"] = "unresolved"
                else:
                    if self.task_turn or owner["cleanup_status"] == "reaped":
                        owner["cleanup_status"] = "reaped"
                    else:
                        owner["cleanup_status"] = "exited"
                    record["cleanup_pending"] = False
                    clear_cleanup_error(owner)
                    self.runner._active_processes.pop(self.request_id, None)
        finally:
            self._record_run_output(reader_grace, failure, record)

    def _open_logs(self, work_dir):
        try:
            self.stdout_log = open(work_dir / f"stdout_{self.request_id}.log", "w", encoding="utf-8", errors="replace")
            self.stderr_log = open(work_dir / f"stderr_{self.request_id}.log", "wb")
        except OSError as err:
            self._close_logs()
            raise RuntimeError(server_text(None, "cli_log_save_failed", detail=err)) from err
        self.client.on_stderr = self._log_stderr

    def _log_line(self, line):
        if self.stdout_log is None or self.log_error is not None:
            return
        try:
            self.stdout_log.write(("\n" if self.logged_lines else "") + line)
            self.logged_lines += 1
        except OSError as err:
            self.log_error = err

    def _log_stderr(self, chunk):
        if self.stderr_log is None or self.log_error is not None:
            return
        try:
            self.stderr_log.write(chunk)
        except OSError as err:
            self.log_error = err

    def _close_logs(self):
        if self.client is not None and self.client.on_stderr == self._log_stderr:
            self.client.on_stderr = None
        for stream in (self.stdout_log, self.stderr_log):
            if stream is None:
                continue
            try:
                stream.close()
            except OSError as err:
                self.log_error = self.log_error or err
        self.stdout_log = self.stderr_log = None

    def _record_run_output(self, reader_grace, failure, record):
        self.denied_warnings()
        stderr = self.client.stderr_tail.decode("utf-8", errors="replace")
        if failure is not None and self.client.process is not None and self.client.process.returncode and stderr:
            failure.args = (server_text(None, "cli_process_exit_detail", code=self.client.process.returncode,
                                        detail=stderr.strip()) + f"\n{failure}",)
        if record and self.task_turn is not None:
            record.pop("live_input", None)
        self._close_logs()
        if self.log_error is not None:
            if self.task_turn is not None:
                raise RuntimeError(server_text(None, "cli_log_save_failed", detail=self.log_error)) from self.log_error
            raise self.log_error
        if self.task_turn is not None:
            if self.client.output_timed_out:
                finish_trace.warn(self.request_id, server_text(None, "cli_output_pipe_grace", seconds=reader_grace))
            finish_trace.mark(self.request_id, "readers_done")
            if self.client.orphaned_children:
                scope = self.client.job.final_evidence
                if not (
                    cli_process.scope_reaped(scope)
                    and scope.get("assigned_before_resume") is True
                    and (self.task_turn.complete is True or getattr(self.task_turn, "failed", False) is True)
                ):
                    raise RuntimeError(server_text(None, "cli_orphan_reclaimed"))
                if self.task_turn.complete:
                    finish_trace.warn(self.request_id, cli_process.orphan_continued_warning(scope))

    async def archive_finished_thread(self):
        if self.connection or self.session_mode is None or not self.client.owns_thread or not self.client.thread_id:
            return
        process = self.client.process
        if process is None or process.poll() is not None:
            return
        try:
            async with asyncio.timeout(5.0):
                if self.client.current_turn_id is not None:
                    await self.client.interrupt_turn()
                    while self.client.current_turn_id is not None:
                        await self.client.next_notification()
                await self.client.archive_thread()
        except (RuntimeError, TimeoutError, OSError, ValueError) as err:
            warning = server_text(None, "cli_codex_archive_failed", detail=err)
            self._log_line(json.dumps(dict(method="adesk/archiveWarning", params=dict(text=warning)),
                                      ensure_ascii=False))
            self.display("TOOL_ACTIVITY", text=warning)
