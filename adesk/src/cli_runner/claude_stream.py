from __future__ import annotations

from ..texts import server_text
from .live_input import interrupt_grace

import asyncio
import base64
import json
from pathlib import Path
import time
import uuid

from ..storage.attachment_prompt import prompt_section
from .acp_client import encode_message
from .cli_paths import claude_output_args
from .winjob import remaining_processes
from .background_wait import RESUME_PROMPT, BackgroundWait
from .call_usage import ClaudeCallUsage, json_output_event, json_output_events
from .engine_io import claude_result_fields
from .stream_process import StreamProcess


def user_message(text, attachments=(), message_id=None):
    if attachments:
        text += "\n\n" + prompt_section(attachments, "Claude")
    images = [item for item in attachments if item["kind"] == "image"]
    content = ([dict(type="text", text=text), *[dict(type="image", source=dict(
        type="base64", media_type=item["mime"], data=base64.b64encode(Path(item["path"]).read_bytes()).decode("ascii")))
        for item in images]] if images else text)
    return dict(type="user", uuid=message_id or str(uuid.uuid4()),
                message=dict(role="user", content=content), parent_tool_use_id=None)


def prepare_claude_stream(executable, model, effort, prompt, session_mode, session_id, *, task, billing=None, cwd="."):
    options = ["--model", model, "--effort", effort, "--permission-mode", "bypassPermissions"]
    session = (["--no-session-persistence"] if session_mode is None else
               ["--session-id" if session_mode == "new" else "--resume", session_id])
    if session_mode == "resume" and billing in ("api", "subscription"):
        session.append("--allow-account-switch")
    settings = ["--setting-sources", "user,project,local", *claude_output_args(cwd)]
    input_format = ["--input-format", "stream-json"]
    output_format = ["--output-format", "stream-json"]
    if task:
        command = [executable, "-p", *options, "--disallowedTools", "Agent", *input_format,
                   *output_format, "--replay-user-messages", "--verbose", *session, *settings]
    else:
        command = [executable, *options, *session, *settings, *input_format,
                   "--replay-user-messages", *output_format, "--verbose", "-p"]
    return command, encode_message(user_message(prompt))


def empty_notification_result(event):
    root = event.get("output") if isinstance(event.get("output"), dict) else event
    origin = root.get("origin")
    return (root.get("type") == "result" and isinstance(origin, dict) and origin.get("kind") == "task-notification"
            and root.get("num_turns") == 0 and root.get("is_error") is False
            and not str(root.get("result") or "").strip())


class ClaudeStream(StreamProcess):
    cli_name = "Claude"
    input_mode = "same_turn"
    wakes_after_background = True
    reports_stdin_closed = True

    shutdown_timeout = 1.0
    child_grace_seconds = 1.0

    def __init__(self, runner, request, model, effort, session_mode, session_id, on_event,
                 *, task_turn=None):
        self.runner, self.request = runner, request
        self.on_event = on_event
        self.process = self.job = None
        self.lock = asyncio.Lock()
        self.pending = {}
        self.turn_open = True
        self.turn_delivery_id = None
        self.idle_deadline = None
        self.close_deadline = None
        self.closing = False
        self.model, self.effort = model, effort
        self.session_mode, self.session_id = session_mode, session_id
        self.turn_usage = ClaudeCallUsage() if task_turn is None else None
        self.task_turn = task_turn
        self.turn_lines = []
        self.last_result = None
        self.usage_limits = None
        self.error = None
        self.result_count = 0
        self.interruption = None
        self.stopped_turn = False
        self.terminated_after_result = False
        self.terminated_processes = []
        self._terminated_in_close_deadline = False
        self.turn_after_wait = False
        self.background = BackgroundWait(wakes=self.wakes_after_background,
                                         on_change=self._wait_changed)

    async def start(self, data):
        async with self.lock:
            try:
                if self.connection:
                    self.connection.sent = True
                await self.write(data)
            except (OSError, ValueError):
                if self.connection:
                    raise

    async def deliver(self, text, attachments):
        self.changed.set()
        async with self.lock:
            reason = self.unavailable()
            if reason:
                return dict(status="queued", reason=reason, delivery_id=None)
            delivery_id = str(uuid.uuid4())
            status = "same_turn" if self.turn_open else "next_turn"
            self.pending[delivery_id] = status
            try:
                await self.write(encode_message(user_message(text, attachments, delivery_id)))
            except (OSError, ValueError) as err:
                self.pending.pop(delivery_id, None)
                return dict(status="queued", reason=f"write_failed: {err}", delivery_id=None)
            self.idle_deadline = None
            return dict(status=status, reason="turn_boundary" if status == "next_turn" else "",
                        delivery_id=delivery_id)

    def consume_replay(self, root):
        if root.get("type") != "user" or root.get("uuid") not in self.pending:
            return
        delivery_id = root["uuid"]
        status = self.pending.pop(delivery_id)
        if not self.turn_open:
            self.turn_open = True
            self.turn_delivery_id = delivery_id
            self.turn_after_wait = False
            self.background.turn_started(fresh=True)
            if status != "next_turn":
                self.emit("LIVE_INPUT_DELIVERY", delivery_id=delivery_id,
                          status="next_turn", reason="turn_boundary")
        elif status == "next_turn":
            self.emit("LIVE_INPUT_DELIVERY", delivery_id=delivery_id, status="same_turn", reason="")

    def display(self, kind, **fields):
        if not (self.stopped_turn and kind in ("PROGRESS_TEXT", "TOOL_ACTIVITY", "TEXT_DELTA")):
            super().display(kind, **fields)

    async def _close_stopped(self):
        if self.closing or self.interruption is not None and self.interruption["response"] is None:
            return
        self.background.turn_started()
        self.idle_deadline = None
        await self.close_stdin()
        if self.pending and self.process.returncode is None:
            self.terminated_after_result = True
            getattr(self.process, "raw", self.process).kill()
            self.changed.set()

    async def interrupt(self):
        owned_state = None

        async def wait():
            nonlocal owned_state
            async with self.lock:
                reason = self.unavailable()
                if reason:
                    return dict(interrupted=False, reason=reason)
                if self.interruption is not None:
                    return dict(interrupted=False, reason="interrupt_pending")
                if not self.turn_open:
                    return dict(interrupted=False, reason="no_active_turn")
                state = dict(id=str(uuid.uuid4()), response=None, result=False,
                             future=asyncio.get_running_loop().create_future())
                self.interruption = state
                owned_state = state
                try:
                    await self.write(encode_message(dict(type="control_request", request_id=state["id"],
                                                         request=dict(subtype="interrupt"))))
                except (OSError, ValueError) as err:
                    self.interruption = None
                    return dict(interrupted=False, reason=f"write_failed: {err}")
            return await state["future"]
        try:
            return await asyncio.wait_for(wait(), self.runner.interrupt_timeout)
        except asyncio.TimeoutError:
            self.idle_deadline = None
            return dict(interrupted=False, reason="interrupt_timeout")
        finally:
            if owned_state is not None and self.interruption is owned_state:
                self.interruption = None
                if not owned_state["future"].done() or owned_state["future"].cancelled():
                    self.idle_deadline = None
            self.changed.set()

    def _interrupt_response(self):
        state = self.interruption
        if state is None or state["future"].done():
            return
        response = state["response"]
        if response and response.get("subtype") != "success":
            state["future"].set_result(dict(interrupted=False, reason=str(response.get("error") or "interrupt_rejected")))
        elif response and state["result"]:
            state["future"].set_result(dict(interrupted=True, reason=""))

    async def feed(self, decoded, *, event=...):
        self.changed.set()
        if self.task_turn is None:
            self.turn_lines.append(decoded)
        if event is ...:
            event = json_output_event(decoded)
        if event is None:
            return
        root = event.get("output") if isinstance(event.get("output"), dict) else event
        async with self.lock:
            kind = root.get("type")
            if self.stopped_turn and kind != "control_response":
                return
            if kind == "rate_limit_event":
                self.usage_limits = root.get("rate_limit_info")
            self.background.output()
            if empty_notification_result(root):
                if self.task_turn is None:
                    self.turn_lines.pop()
                return
            if self.turn_usage is not None:
                self.turn_usage.feed(event)
            if kind == "assistant":
                self.background.activity()
                if self.background.holding and not self.turn_open:
                    self.turn_open = True
                    self.turn_after_wait = True
                    self.background.turn_started()
            if kind == "user":
                self.consume_replay(root)
            elif kind == "control_response":
                response = root.get("response")
                if (self.interruption is not None and isinstance(response, dict)
                        and response.get("request_id") == self.interruption["id"]):
                    self.interruption["response"] = response
                    self._interrupt_response()
            elif kind == "result":
                interrupted = self.interruption is not None
                if self.connection and (interrupted or root.get("is_error") or root.get("subtype") != "success"):
                    self.connection.invalid = True
                held = False
                try:
                    self.last_result = (await self.task_turn.parse_async(root) if self.task_turn else
                                        self.parse(root, self.turn_lines, interrupted=interrupted))
                except RuntimeError as err:
                    self.error = err
                else:
                    held = (not interrupted and self.job is not None and self._holds_background()
                            and self.background.hold(self.job, self.process.pid, self.changed))
                    if self.task_turn is None:
                        self._complete_turn(self.last_result)
                self.result_count += 1
                self.turn_open = False
                self.turn_delivery_id = None
                self.turn_lines = []
                if self.turn_usage is not None:
                    self.turn_usage = ClaudeCallUsage()
                if interrupted:
                    self.stopped_turn = self.task_turn is None and bool(self.request.get("stopped_by_user"))
                    self.interruption["result"] = True
                    self.idle_deadline = time.monotonic() + interrupt_grace(self.runner, self.request)
                    self._interrupt_response()
                elif not held:
                    await self._retry_report()
            if self.stopped_turn:
                await self._close_stopped()
            elif (not self.turn_open and not self.pending and self.idle_deadline is None
                    and not self.background.holding
                    and (self.task_turn is None or self.task_turn.should_close())):
                await self.close_stdin()

    async def _retry_report(self):
        if self.task_turn is None or self.pending or self.unavailable():
            return
        prompt = self.task_turn.retry_prompt()
        if prompt:
            try:
                await self.write(encode_message(user_message(prompt)))
                self.turn_open = True
            except (OSError, ValueError):
                self.task_turn.waiting = False

    async def _after_background(self):
        if not self.unavailable():
            try:
                await self.write(encode_message(user_message(RESUME_PROMPT)))
                self.turn_open = True
                self.turn_after_wait = True
                return
            except (OSError, ValueError):
                pass
        if self.task_turn is not None:
            await self._retry_report()

    def parse(self, root, lines, *, interrupted=False):
        if root.get("is_error") and not interrupted:
            raise RuntimeError(server_text(None, "cli_claude_returned_error", detail=root.get("result") or chr(10).join(lines)))
        text, usage = claude_result_fields(root)
        if text is None and interrupted:
            text = "[Request interrupted by user]"
        if not isinstance(text, str):
            raise RuntimeError(server_text(None, "cli_claude_result_not_string", kind=type(text)))
        if not text.strip():
            if self.request.get("attachments"):
                raise RuntimeError(server_text(None, "cli_attachment_empty_response"))
            raise RuntimeError(server_text(None, "cli_empty_output"))
        result = dict(text=text.strip(), model=self.model, effort=self.effort,
                      usage=self.turn_usage.result(usage))
        if self.usage_limits:
            result["usage_limits"] = self.usage_limits
        if self.session_mode is not None:
            result["session"] = self.turn_usage.session(self.session_id)
            self.session_id = result["session"]["session_id"] or self.session_id
        return result

    def finish(self, lines):
        if self.error is not None:
            raise self.error
        if not self.stopped_turn and (self.pending or self.turn_open and self.result_count):
            raise RuntimeError(server_text(None, "cli_live_input_unanswered"))
        if self.last_result is not None:
            return self.last_result
        raw = "\n".join(lines).strip()
        if not raw:
            if self.request.get("attachments"):
                raise RuntimeError(server_text(None, "cli_attachment_empty_response"))
            raise RuntimeError(server_text(None, "cli_empty_output"))
        try:
            parsed = json.loads(raw)
        except ValueError as err:
            raise RuntimeError(server_text(None, "cli_claude_output_not_json", raw=raw)) from err
        if not isinstance(parsed, dict):
            raise RuntimeError(server_text(None, "cli_claude_output_not_object"))
        root = parsed.get("output") if isinstance(parsed.get("output"), dict) else parsed
        self.turn_usage = ClaudeCallUsage(json_output_events(lines))
        result = self.parse(root, lines)
        self.emit("TURN_COMPLETED", delivery_id=None, result=result)
        return result

    async def watch_process(self, owner):
        while self.process.returncode is None:
            now = time.monotonic()
            async with self.lock:
                if self.stopped_turn:
                    await self._close_stopped()
                if self.idle_deadline is not None and now >= self.idle_deadline and not self.pending:
                    self.idle_deadline = None
                    await self.close_stdin()
                if self.background.holding and not self.turn_open and not self.closing:
                    if self.background.poll(self.job, self.process.pid):
                        await self._after_background()
                    elif not self.background.holding and self.task_turn is not None:
                        await self._retry_report()
                if (not self.turn_open and not self.pending and self.idle_deadline is None and self.interruption is None
                        and not self.background.holding
                        and (self.task_turn is None or self.task_turn.should_close())):
                    await self.close_stdin()
            if self.close_deadline is not None and now >= self.close_deadline:
                self.terminated_after_result = self.last_result is not None and not self.pending and not self.turn_open
                if self.job:
                    if self.collects_leftovers:
                        root_pid = self.process.pid if self.process is not None else None
                        self.terminated_processes = remaining_processes(self.job, root_pid)
                        self._terminated_in_close_deadline = True
                    self.job.terminate()
                else:
                    await self.runner.cancel(self.request["id"])
                break
            await self.wait_change()
        if self.job and self.collects_leftovers:
            record = self.runner._active_processes.get(self.request["id"])
            if record:
                async with record["cancel_lock"]:
                    await self.reap_job(owner)
        if self.interruption is not None and not self.interruption["future"].done():
            self.interruption["future"].set_result(dict(interrupted=False, reason="process_ended"))
