from __future__ import annotations

from ..texts import server_text
import asyncio
import json
from pathlib import Path
import time
import uuid

import psutil

from ..storage.attachments import prompt_section
from .. import finish_trace
from .background_wait import RESUME_PROMPT, WAIT_CHECK_SECONDS, BackgroundWait
from .call_usage import CodexCallUsage, merge_call_usage
from .codex_app_server import CodexAppServerClosed, CodexAppServerError
from .process import clear_cleanup_error, mark_cleanup_failed
from .progress import CodexProgressTracker
from .live_input import interrupt_grace
from . import cli_paths
from . import codex_app_server


def user_input(text, attachments=()):
    if attachments:
        text += "\n\n" + prompt_section(attachments, "Codex")
    return [dict(type="text", text=text), *[dict(type="localImage", path=item["path"])
            for item in attachments if item["kind"] == "image"]]


class CodexStream:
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
        self.messages = {}
        self.last_progress_text = ""
        self.interruption = None
        self.idle_deadline = None
        self.deadline = time.monotonic() + float(self.runner.timeout)
        self.timed_out = False
        self.closing = False
        self.usage = CodexCallUsage(resumed=session_mode == "resume")
        self.progress = CodexProgressTracker()
        self.lines = []
        self.denied_count = 0
        self.task_turn = task_turn
        self.project_root = request.get("project_root")
        self.turn_after_wait = False
        self.background = BackgroundWait(wakes=self.wakes_after_background, chat=task_turn is None,
                                         on_change=self._wait_changed)

    def _wait_changed(self, active, processes, commands):
        self.emit("BACKGROUND_WAIT", active=active, processes=processes, commands=commands)

    def _touch_activity(self):
        self.deadline = time.monotonic() + float(self.runner.timeout)

    def emit(self, kind, **fields):
        if self.on_event:
            self.on_event(dict(type=kind, event_id=uuid.uuid4().hex, request_id=self.request_id,
                               run_id=self.request.get("run_id"), **fields))

    def unavailable(self):
        if self.closing or self.client is None or self.client._closing:
            return "stdin_closed"
        if self.client._failure is not None:
            return "process_ended"
        return ""

    async def close_input(self):
        async with self.lock:
            self.background.turn_started()
            self.idle_deadline = None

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
                    self._touch_activity()
                    return dict(status="same_turn", reason="", delivery_id=delivery_id)
                if ((self.task_turn is None or self.task_turn.should_close()) and not self.background.holding
                        and (self.idle_deadline is None or time.monotonic() >= self.idle_deadline)):
                    return dict(status="queued", reason="no_active_turn", delivery_id=None)
                await self.start_turn(inputs, delivery_id)
                self._touch_activity()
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
        response = await self.client.start_turn(inputs, **params)
        self.turn_id = response["turn"]["id"]
        self.turn_delivery_id = delivery_id
        self.turn_after_wait = after_wait
        self.messages = {}
        self.idle_deadline = None
        self.background.turn_started(fresh=True)
        self._touch_activity()

    def denied_warnings(self):
        new = self.client.denied_requests[self.denied_count:]
        self.denied_count += len(new)
        for request in new:
            self.lines.append(json.dumps(dict(method="adesk/serverRequestDenied", params=request), ensure_ascii=False))
        return [server_text(None, "cli_codex_request_denied", method=request["method"]) for request in new]

    async def feed(self, message):
        params = message.get("params", {})
        if params.get("threadId") != self.client.thread_id:
            return
        method = message["method"]
        async with self.lock:
            self.background.output()
            if method == "turn/started" and self.turn_id is None and self.background.holding:
                self.turn_id = params["turn"]["id"]
                self.turn_delivery_id = None
                self.turn_after_wait = True
                self.messages = {}
                self.background.turn_started()
            if method == "thread/tokenUsage/updated" and self.turn_id is None:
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
                item = params.get("item", {})
                if item.get("type") == "agentMessage":
                    self.messages[item["id"]] = item.get("text", "")
            elif method == "turn/completed":
                await self._finish_turn(params["turn"])
            if self.on_event:
                for operation, kind in ((lambda: self.progress.feed(message), "PROGRESS_TEXT"),
                                        (lambda: self.progress.activities(message, self.project_root),
                                         "TOOL_ACTIVITY")):
                    try:
                        for text in operation():
                            if kind == "PROGRESS_TEXT" and text:
                                self.last_progress_text = text
                            self.emit(kind, text=text)
                    except Exception:
                        pass

    async def _finish_turn(self, turn):
        if turn["status"] == "failed" and self.task_turn is None:
            raise RuntimeError(server_text(None, "cli_codex_chat_failed", detail=turn.get("error")))
        for item in turn.get("items", []):
            if item.get("type") == "agentMessage":
                self.messages[item["id"]] = item.get("text", "")
        interrupted = turn["status"] == "interrupted"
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
        if self.session_mode is not None:
            result["session"] = dict(session_id=self.client.thread_id, **self.usage.context_result())
        if self.client.denied_requests:
            result["cli_warning"] = "\n".join(
                server_text(None, "cli_codex_request_denied", method=entry["method"]) for entry in self.client.denied_requests)
        if self.task_turn is not None:
            self.task_turn.parse(dict(turn, text=text, usage=result["usage"]), self.lines)
            self.task_turn.error = turn.get("error")
            self.task_turn.usage = merge_call_usage(self.task_turn.usage, result["usage"])
            result["usage"] = self.task_turn.usage
        job = self.client.job
        held = (not interrupted and job is not None
                and (self.task_turn is None or self.task_turn.holds_background())
                and self.background.hold(job, self.client.process.pid))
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
        if not held:
            await self._retry_report(interrupted)

    def _complete_turn(self, result):
        fields = dict(after_wait=True) if self.turn_after_wait else {}
        self.turn_after_wait = False
        self.emit("TURN_COMPLETED", delivery_id=self.turn_delivery_id, result=result, **fields)

    async def _retry_report(self, interrupted=False):
        prompt = self.task_turn.retry_prompt(interrupted=interrupted) if self.task_turn is not None else None
        if prompt:
            await self.start_turn(user_input(prompt))

    async def _after_background(self, action):
        if action == "resume":
            await self.start_turn(user_input(RESUME_PROMPT), after_wait=True)
            return
        await self._retry_report()

    async def execute(self, prompt, work_dir, process_cwd):
        if self.task_turn is not None:
            self.project_root = process_cwd
            await self.task_turn.start_codex(self, work_dir, process_cwd)
        else:
            await self.start_conversation(work_dir, process_cwd)
        await self.client.initialize()
        self._touch_activity()
        thread_params = dict(model=self.model, cwd=str(Path(self.request.get("work_root") or self.request.get("project_root") or process_cwd).resolve()),
                             config=dict(model_reasoning_effort=self.effort))
        if self.task_turn is not None:
            thread_params["cwd"] = str(process_cwd)
            thread_params["config"]["agents.enabled"] = False
        if self.session_mode == "resume":
            await self.client.resume_thread(self.session_id, **thread_params)
        else:
            await self.client.start_thread(ephemeral=self.session_mode is None, **thread_params)
        self._touch_activity()
        async with self.lock:
            await self.start_turn([dict(type="text", text=prompt), *[dict(type="localImage", path=item["path"])
                                  for item in self.request.get("attachments", []) if item["kind"] == "image"]])
        while True:
            async with self.lock:
                if self.turn_id is None and self.background.holding:
                    action = self.background.poll(self.client.job, self.client.process.pid)
                    if action:
                        await self._after_background(action)
                if self.turn_id is None and self.last_result is not None and not self.background.holding:
                    if ((self.idle_deadline is not None and time.monotonic() >= self.idle_deadline)
                            or self.idle_deadline is None and (self.task_turn is None or self.task_turn.should_close())):
                        self.closing = True
                        self.client.collect_terminated = self.task_turn is None or self.task_turn.complete
                        if self.task_turn is None:
                            try:
                                self.emit("LIVE_INPUT_CLOSED", reason="stdin_closed")
                            except Exception:
                                pass
                        break
            try:
                message = await self.client.next_notification(timeout=.02)
            except asyncio.TimeoutError:
                continue
            self._touch_activity()
            self.lines.append(json.dumps(message, ensure_ascii=False))
            for warning in self.denied_warnings():
                self.emit("TOOL_ACTIVITY", text=warning)
            await self.feed(message)
        return self.last_result

    async def start_conversation(self, work_dir, process_cwd):
        await self.client.start()
        process, job = self.client.process, self.client.job
        owner = dict(pid=process.pid, created_at=None, executable=None, work_dir=str(work_dir),
                     cleanup_status="unverified")
        if process_cwd != work_dir:
            owner["cwd"] = str(process_cwd)
        self.request.update(process_owner=owner, pid=process.pid)
        record = dict(process=process, pid=process.pid, work_dir=work_dir, owner=owner, cleanup_pending=True,
                      live_input=self, cancel_lock=asyncio.Lock(), project_root=self.request.get("project_root"))
        if job:
            record["job"] = job
            owner["scope_id"] = job.scope_id
        else:
            self.client._active_processes["app-server"] = record
        self.runner._active_processes[self.request_id] = record
        try:
            proc = psutil.Process(process.pid)
            owner["created_at"] = record["created_at"] = proc.create_time()
            owner["executable"] = record["executable"] = proc.exe()
            if not owner["executable"]:
                raise RuntimeError(server_text(None, "cli_process_exe_empty", pid=process.pid))
        except Exception as err:
            owner.update(cleanup_status="unresolved", cleanup_error=str(err))
            self.emit("PROCESS_STARTED", owner=owner)
            raise RuntimeError(server_text(None, "cli_process_owner_failed", pid=process.pid, detail=err)) from err
        owner["cleanup_status"] = "running"
        record["cleanup_pending"] = False
        self.emit("PROCESS_STARTED", owner=owner)

    async def run(self, executable, prompt, work_dir, process_cwd, *, env=None, reader_grace=None):
        self.client = codex_app_server.CodexAppServerClient([executable, "app-server", "--stdio"], cwd=process_cwd,
                                           env=env, reader_grace_seconds=reader_grace,
                                           collect_terminated=(self.task_turn is None))
        failure = None
        result = None
        try:
            try:
                if self.task_turn is not None:
                    result = await self.execute(prompt, work_dir, process_cwd)
                else:
                    result = await self._execute_conversation(prompt, work_dir, process_cwd)
            except codex_app_server.CodexAppServerTimeout as err:
                error = RuntimeError(str(err))
                error.usage = self.usage.result(self.client.thread_id)
                if self.task_turn is not None:
                    error.codex_process_error = error.codex_rpc_error = True
                failure = error
                raise error from err
            except asyncio.TimeoutError as err:
                if self.task_turn is not None:
                    raise
                self.timed_out = True
                resolved_session_id = getattr(self.client, "thread_id", None) or (
                    self.session_id if self.session_mode == "resume" else None
                )
                partial_text = (next(reversed(self.messages.values()), "") or self.last_progress_text).strip()
                timeout_err = TimeoutError(
                    server_text(None, "cli_timeout", seconds=self.runner.timeout, request_id=self.request_id)
                )
                timeout_err.session_id = resolved_session_id
                timeout_err.session = (
                    dict(session_id=resolved_session_id, **self.usage.context_result())
                    if resolved_session_id else None
                )
                timeout_err.usage = self.usage.result(resolved_session_id)
                timeout_err.partial_text = partial_text
                timeout_err.last_progress = self.last_progress_text or partial_text
                raise timeout_err from err
            except RuntimeError as err:
                error = RuntimeError(str(err)) if isinstance(err, (CodexAppServerClosed, CodexAppServerError)) else err
                error.usage = self.usage.result(self.client.thread_id)
                if self.task_turn is not None:
                    error.codex_process_error = isinstance(err, (CodexAppServerClosed, CodexAppServerError))
                    error.codex_rpc_error = isinstance(err, CodexAppServerError)
                failure = error
                if error is err:
                    raise
                raise error from err
        finally:
            await self._close_run(work_dir, reader_grace, failure)
        if self.task_turn is None:
            try:
                self.emit("LIVE_INPUT_CLOSED", reason="process_ended")
            except Exception:
                pass
        if isinstance(result, dict) and getattr(self.client, "terminated_processes", None):
            return dict(result, terminated_processes=list(self.client.terminated_processes))
        return result

    async def _execute_conversation(self, prompt, work_dir, process_cwd):
        self._touch_activity()
        exec_task = asyncio.create_task(self.execute(prompt, work_dir, process_cwd))
        try:
            while not exec_task.done():
                waiting = self.background.holding
                if waiting:
                    self._touch_activity()
                remaining = self.deadline - time.monotonic()
                if remaining <= 0:
                    exec_task.cancel()
                    await asyncio.gather(exec_task, return_exceptions=True)
                    raise asyncio.TimeoutError()
                done, _ = await asyncio.wait([exec_task], timeout=min(remaining, WAIT_CHECK_SECONDS)
                                             if waiting else remaining)
                if done:
                    break
            return await exec_task
        finally:
            if not exec_task.done():
                exec_task.cancel()
                await asyncio.gather(exec_task, return_exceptions=True)

    async def _close_run(self, work_dir, reader_grace, failure):
        self.closing = True
        record = self.runner._active_processes.get(self.request_id)
        try:
            if record:
                async with record["cancel_lock"]:
                    try:
                        await self.archive_finished_thread()
                    finally:
                        await self.client.close()
            else:
                try:
                    await self.archive_finished_thread()
                finally:
                    await self.client.close()
        except BaseException as err:
            if record:
                owner = record["owner"]
                scope = self.client.job.final_evidence if self.client.job else None
                if scope and scope.get("root_ended") is True and scope.get("active_processes") == 0:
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
            if record:
                owner = record["owner"]
                if self.client.job and self.client.job.final_evidence:
                    owner["scope_evidence"] = self.client.job.final_evidence
                scope = owner.get("scope_evidence", {})
                if self.task_turn and not (scope.get("root_ended") is True and scope.get("active_processes") == 0):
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
            self._record_run_output(work_dir, reader_grace, failure, record)

    def _record_run_output(self, work_dir, reader_grace, failure, record):
        self.denied_warnings()
        stderr = self.client.stderr_tail.decode("utf-8", errors="replace")
        if failure is not None and self.client.process is not None and self.client.process.returncode and stderr:
            failure.args = (server_text(None, "cli_process_exit_detail", code=self.client.process.returncode,
                                        detail=stderr.strip()) + f"\n{failure}",)
        if record and self.task_turn is not None:
            record.pop("live_input", None)
        try:
            (work_dir / f"stdout_{self.request_id}.log").write_text(
                "\n".join(self.lines), encoding="utf-8", errors="replace")
            (work_dir / f"stderr_{self.request_id}.log").write_text(
                stderr, encoding="utf-8", errors="replace")
        except OSError as err:
            if self.task_turn is not None:
                raise RuntimeError(server_text(None, "cli_log_save_failed", detail=err)) from err
            raise
        if self.task_turn is not None:
            if self.client.output_timed_out:
                finish_trace.warn(self.request_id, server_text(None, "cli_output_pipe_grace", seconds=reader_grace))
            finish_trace.mark(self.request_id, "readers_done")
            if self.client.orphaned_children:
                raise RuntimeError(server_text(None, "cli_orphan_reclaimed"))

    async def archive_finished_thread(self):
        if self.timed_out or self.session_mode is None or not self.client.owns_thread or not self.client.thread_id:
            return
        process = self.client.process
        if process is None or (process.poll() if self.client.job else process.returncode) is not None:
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
            self.lines.append(json.dumps(dict(method="adesk/archiveWarning", params=dict(text=warning)),
                                         ensure_ascii=False))
            try:
                self.emit("TOOL_ACTIVITY", text=warning)
            except Exception:
                pass


async def run_codex_conversation(runner, request, request_id, model, effort, session_mode, session_id, on_event,
                                 executable, prompt, work_dir, process_cwd):
    live = CodexStream(runner, request, request_id, model, effort, session_mode, session_id, on_event)
    return await live.run(executable, prompt, work_dir, process_cwd, env=cli_paths.cli_environment("Codex"))

