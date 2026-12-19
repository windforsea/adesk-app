from __future__ import annotations

from ..texts import server_text
import asyncio
import base64
import json
from pathlib import Path
import time
import uuid

from ..storage.attachment_prompt import prompt_section
from .agy_stream import AgyStream
from .background_wait import RESUME_PROMPT
from .live_input import interrupt_grace
from .agy_transcript import last_call_usage
from .call_usage import call_usage_from_events, json_output_event, split_context_usage
from .engine_io import display_failed
from .progress import AcpProgressTracker, agy_error_text, agy_executor_error


FINISHED_TOOL = ("completed", "failed")


def prompt_blocks(text, attachments, *, include_files=False):
    files = [item for item in attachments if item["kind"] != "image"]
    if include_files and files:
        text += "\n\n" + prompt_section(files, "Antigravity")
    blocks = [dict(type="text", text=text)]
    for item in attachments:
        if item["kind"] == "image":
            blocks.append(dict(type="image", mimeType=item.get("mime", "image/png"),
                               data=base64.b64encode(Path(item["path"]).read_bytes()).decode("ascii")))
    return blocks


class AcpClient:
    def __init__(self, write):
        self.write = write
        self.sequence = 0
        self.pending = {}

    async def send(self, method, params, *, notification=False):
        message = dict(jsonrpc="2.0", method=method, params=params)
        if not notification:
            self.sequence += 1
            message["id"] = self.sequence
        await self.write((json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8"))
        if not notification:
            self.pending[message["id"]] = (method, params)
        return message.get("id")


class AgyAcp(AgyStream):
    input_mode = "same_turn"
    reports_stdin_closed = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.client = AcpClient(self.write)
        self.progress = AcpProgressTracker()
        self.prompt_outputs = []
        self.messages = []
        self.last_prompt_id = None
        self.interruption = None
        self.idle_deadline = None
        self.cwd = None
        self.directories = []
        self.last_progress_text = ""
        self.context_used = None
        self.context_window_size = None
        self.turn_usage = None
        self.last_call_tokens = None
        self.tool_states = {}
        self.active_calls = set()
        self.waiting_calls = set()
        self.last_update_kind = None
        self.turn_after_wait = False
        self.turn_notified = False
        self.cleanup_wait = False

    async def start(self, data):
        self.initial_prompt = data
        async with self.lock:
            if self.returned_session_id:
                await self.send_prompt(prompt_blocks(data, self.request.get("attachments", [])))
                return
            await self.client.send("initialize", dict(protocolVersion=1,
                clientCapabilities={}, clientInfo=dict(name="ADesk", version="1")))

    async def send_prompt(self, blocks, delivery_id=None, *, after_wait=False, notified=False):
        if self.connection:
            self.connection.sent = True
            self.connection.sid = self.returned_session_id
        prompt_id = await self.client.send("session/prompt", dict(sessionId=self.returned_session_id, prompt=blocks))
        fresh = not self.turn_open
        if not self.turn_open or self.last_prompt_id is None:
            self.context_used = None
            self.context_window_size = None
            self.turn_usage = None
            self.last_call_tokens = None
        if not self.turn_open:
            self.messages = []
            self.progress.reset()
            if self.task_turn is None:
                self.prompt_outputs = []
        self.last_prompt_id = prompt_id
        self.turn_delivery_id = delivery_id
        self.turn_after_wait = after_wait
        self.turn_notified = notified
        self.cleanup_wait = False
        self.turn_open = True
        self.last_update_kind = None
        self.idle_deadline = None
        self.background.turn_started(fresh=fresh)

    async def deliver(self, text, attachments):
        blocks = prompt_blocks(text, attachments, include_files=True)
        self.changed.set()
        async with self.lock:
            reason = self.unavailable() or ("session_not_ready" if self.last_prompt_id is None else "")
            if reason:
                return dict(status="queued", reason=reason, delivery_id=None)
            if self.interruption is not None:
                return dict(status="queued", reason="interrupt_pending", delivery_id=None)
            delivery_id = str(uuid.uuid4())
            waiting = self.background.holding and not self.turn_open
            try:
                await self.send_prompt(blocks, delivery_id)
            except (OSError, ValueError) as err:
                return dict(status="queued", reason=f"write_failed: {err}", delivery_id=None)
            if waiting:
                return dict(status="next_turn", reason="turn_boundary", delivery_id=delivery_id)
            return dict(status="same_turn", reason="", delivery_id=delivery_id)

    async def interrupt(self):
        async with self.lock:
            reason = self.unavailable()
            if reason:
                return dict(interrupted=False, reason=reason)
            if self.interruption is not None:
                return dict(interrupted=False, reason="interrupt_pending")
            if not self.turn_open or self.last_prompt_id is None:
                return dict(interrupted=False, reason="no_active_turn")
            future = asyncio.get_running_loop().create_future()
            self.interruption = future
            try:
                await self.client.send("session/cancel", dict(sessionId=self.returned_session_id), notification=True)
            except (OSError, ValueError) as err:
                self.interruption = None
                return dict(interrupted=False, reason=f"interrupt_rejected: {err}")
        try:
            return await asyncio.wait_for(asyncio.shield(future), self.runner.interrupt_timeout)
        except asyncio.TimeoutError:
            return dict(interrupted=False, reason="interrupt_timeout")
        finally:
            if self.interruption is future:
                self.interruption = None
            if not future.done():
                future.cancel()
            self.changed.set()

    async def feed(self, decoded, *, event=None):
        if event is None:
            event = json_output_event(decoded)
        if event is None or self.error is not None:
            return
        self.changed.set()
        async with self.lock:
            self.background.output()
            try:
                await self.handle(event, decoded)
            except (RuntimeError, OSError, ValueError) as err:
                self.error = err if isinstance(err, RuntimeError) else RuntimeError(str(err))
                if self.task_turn is not None:
                    self.task_turn.failed = True
                if self.interruption is not None and not self.interruption.done():
                    self.interruption.set_result(dict(interrupted=False, reason="turn_failed"))
                await self.close_stdin()

    @staticmethod
    def server_response(method, params):
        if method != "session/request_permission":
            return dict(error=dict(code=-32601, message="ADesk에서 지원하지 않는 서버 요청입니다."))
        options = params.get("options") if isinstance(params, dict) else None
        for kind in ("allow_once", "allow_always"):
            for option in options if isinstance(options, list) else []:
                if isinstance(option, dict) and option.get("kind") == kind and option.get("optionId"):
                    return dict(result=dict(outcome=dict(outcome="selected", optionId=option["optionId"])))
        return dict(result=dict(outcome=dict(outcome="cancelled")))

    async def handle(self, event, decoded):
        method = event.get("method")
        if method is not None:
            if "id" in event:
                response = dict(jsonrpc="2.0", id=event["id"], **self.server_response(method, event.get("params")))
                await self.write((json.dumps(response, ensure_ascii=False) + "\n").encode("utf-8"))
                return
            params = event.get("params")
            if (method != "session/update" or not isinstance(params, dict)
                    or params.get("sessionId") != self.returned_session_id):
                return
            update = params.get("update", {})
            content = update.get("content", {}) if isinstance(update, dict) else None
            if not isinstance(update, dict) or (update.get("sessionUpdate") == "agent_message_chunk"
                                                and not isinstance(content, dict)):
                raise RuntimeError(server_text(None, "cli_acp_response_invalid", operation=method))
            kind = update.get("sessionUpdate")
            if not self.turn_open:
                await self._background_update(update)
                return
            self._track_tool(update)
            if kind in ("agent_message_chunk", "agent_thought_chunk", "tool_call"):
                self.background.activity()
            starts_message = kind == "agent_message_chunk" and self.last_update_kind != kind
            self.last_update_kind = kind
            if starts_message:
                self._hold_in_turn()
            if kind == "agent_message_chunk":
                if content.get("type") == "text" and isinstance(content.get("text"), str):
                    self.messages.append(content["text"])
            elif kind == "tool_call":
                self.messages = []
            elif kind == "usage_update":
                used = update.get("used")
                size = update.get("size")
                if type(used) is int and used >= 0:
                    self.context_used = used
                    self._record_turn_usage(update)
                if type(size) is int and size >= 0:
                    self.context_window_size = size
            for operation, event_type in ((lambda: self.progress.feed(event), "PROGRESS_TEXT"),
                (lambda: self.progress.activities(event, self.request.get("project_root")), "TOOL_ACTIVITY")):
                try:
                    for text in operation():
                        if event_type == "PROGRESS_TEXT":
                            self.last_progress_text = text or self.last_progress_text
                        self.emit(event_type, text=text)
                except Exception as err:
                    display_failed(event_type, err)
            return
        request_id = event.get("id")
        if isinstance(request_id, bool) or not isinstance(request_id, (int, str)):
            if self.client.pending and "id" in event:
                raise RuntimeError(server_text(None, "cli_acp_response_invalid", operation="response"))
            return
        entry = self.client.pending.pop(request_id, None)
        if entry is None:
            return
        operation, params = entry
        if operation == "session/prompt":
            self.prompt_outputs.append(event)
        result = event.get("result", {})
        if "error" in event:
            error = event["error"]
            message = server_text(None, "cli_acp_operation_error", operation=operation, error=error)
            if operation == "session/prompt" and "".join(self.messages).strip():
                message += server_text(None, "cli_acp_received_response", response="".join(self.messages).strip())
            raise RuntimeError(message)
        if not isinstance(result, dict):
            raise RuntimeError(server_text(None, "cli_acp_response_invalid", operation=operation))
        if operation == "initialize":
            if result.get("protocolVersion") != 1:
                raise RuntimeError(server_text(None, "cli_acp_protocol_unsupported"))
            session = dict(cwd=self.cwd, additionalDirectories=self.directories)
            if self.session_mode == "resume":
                session["sessionId"] = self.session_id
            await self.client.send("session/resume" if self.session_mode == "resume" else "session/new", session)
        elif operation in ("session/new", "session/resume"):
            returned_id = result.get("sessionId") or (self.session_id if operation == "session/resume" else None)
            if not isinstance(returned_id, str) or not returned_id:
                raise RuntimeError(server_text(None, "cli_acp_no_session_id"))
            self.returned_session_id = returned_id
            if self.session_mode == "resume" and returned_id != self.session_id:
                raise RuntimeError(server_text(None, "cli_agy_session_mismatch"))
            await self.client.send("session/set_config_option", dict(sessionId=returned_id, configId="model", value=self.model))
        elif operation == "session/set_config_option":
            if params["configId"] == "model":
                await self.client.send(operation, dict(sessionId=self.returned_session_id, configId="thought_level", value=self.effort))
            elif params["configId"] == "thought_level" and self.task_turn is not None:
                await self.client.send(operation, dict(sessionId=self.returned_session_id, configId="mode", value="accept-edits"))
            else:
                await self.send_prompt(prompt_blocks(self.initial_prompt, self.request.get("attachments", [])))
        elif operation == "session/prompt":
            if event["id"] != self.last_prompt_id:
                return
            reason = result.get("stopReason")
            if reason not in ("end_turn", "cancelled"):
                raise RuntimeError(server_text(None, "cli_acp_turn_incomplete", reason=reason))
            text = "".join(self.messages).strip()
            error = agy_executor_error(text) if self.task_turn is None else None
            if error is not None:
                message = agy_error_text(error, "cli_agy_send_again")
                if before := text[:len(text) - len(error)].strip():
                    message += server_text(None, "cli_acp_received_response", response=before)
                raise RuntimeError(message)
            if not text and reason != "cancelled":
                prefix = server_text(None, "cli_attachment_unread_prefix") if self.request.get("attachments") else ""
                raise RuntimeError(prefix + server_text(None, "cli_empty_output"))
            usage = call_usage_from_events("Antigravity", self.prompt_outputs, {})
            if usage:
                usage["session_id"] = self.returned_session_id
            value = dict(text=text or server_text(None, "cli_user_interrupted"), model=self.model, effort=self.effort, usage=usage)
            if self.session_mode is not None:
                if self.context_used is not None:
                    session = dict(session_id=self.returned_session_id, context_tokens=self.context_used)
                    if self.context_window_size is not None:
                        session["context_window_size"] = self.context_window_size
                    raw_details = (self.last_call_tokens if self.last_call_tokens is not None
                                   else last_call_usage(self.returned_session_id))
                    details = split_context_usage("Antigravity", raw_details).get("context_usage")
                    if details is not None:
                        session["context_usage"] = details
                    value["session"] = session
                else:
                    value["session"] = dict(session_id=self.returned_session_id, context_tokens=None)
            self.last_result = value
            if self.task_turn is not None:
                self.task_turn.parse(dict(stopReason=reason, text=value["text"], usage=usage))
            self.turn_open = False
            self.result_count += 1
            interrupted = reason == "cancelled"
            if interrupted and self.connection:
                self.connection.invalid = True
            held = (not interrupted and self.job is not None and self._holds_background()
                    and self.background.hold(self.job, self.process.pid, self.changed))
            if not held and self.background.holding:
                self.background.turn_started()
            self.waiting_calls = self.active_calls.copy() if held else set()
            self.cleanup_wait = held and self.turn_notified and not self.waiting_calls
            if self.task_turn is None:
                self._complete_turn(self.last_result)
            if self.interruption is not None and not self.interruption.done():
                self.interruption.set_result(dict(interrupted=interrupted, reason="" if interrupted else "turn_completed"))
            if interrupted:
                self.idle_deadline = time.monotonic() + interrupt_grace(self.runner, self.request)
            elif not held:
                await self._end_turn()

    def _record_turn_usage(self, update):
        meta = update.get("_meta")
        agy = meta.get("antigravity") if isinstance(meta, dict) else None
        raw = agy.get("turnUsage") if isinstance(agy, dict) else None
        if not isinstance(raw, dict):
            self.last_call_tokens = None
            return
        keys = ("inputTokens", "cachedReadTokens", "cachedWriteTokens", "outputTokens")
        current = {key: raw[key] for key in keys if type(raw.get(key)) is int and raw[key] >= 0}
        if not current:
            self.last_call_tokens = None
            return
        previous = self.turn_usage or {}
        delta = {key: value - previous.get(key, 0) for key, value in current.items()}
        self.turn_usage = current
        self.last_call_tokens = delta if all(value >= 0 for value in delta.values()) else None

    def _track_tool(self, update):
        key = update.get("toolCallId")
        if update.get("sessionUpdate") not in ("tool_call", "tool_call_update") or not isinstance(key, str):
            return None
        status = update.get("status")
        if isinstance(status, str) and status:
            self.tool_states[key] = status
        else:
            self.tool_states.setdefault(key, "pending")
        if self.tool_states[key] in FINISHED_TOOL:
            self.active_calls.discard(key)
        else:
            self.active_calls.add(key)
        return key

    def _hold_in_turn(self):
        if (self.job is not None and not self.background.holding and self._holds_background()
                and self.active_calls):
            self.background.hold(self.job, self.process.pid, self.changed)

    async def _background_update(self, update):
        key = update.get("toolCallId")
        if update.get("sessionUpdate") != "tool_call_update" or not isinstance(key, str) or key not in self.waiting_calls:
            return
        key = self._track_tool(update)
        if key in self.active_calls:
            return
        self.waiting_calls.discard(key)
        if self.background.holding and not self.closing:
            await self._after_background(notified=True)

    async def _end_turn(self):
        if self.task_turn is not None and (prompt := self.task_turn.retry_prompt()):
            try:
                await self.send_prompt(prompt_blocks(prompt, []))
                return
            except (OSError, ValueError):
                self.task_turn.waiting = False
        await self.close_stdin()

    async def _after_background(self, *, notified=False):
        if not self.cleanup_wait and not self.unavailable():
            try:
                await self.send_prompt(prompt_blocks(RESUME_PROMPT, []), after_wait=True, notified=notified)
                return
            except (OSError, ValueError):
                pass
        await self._end_turn()

    def finish(self, lines):
        if self.error is not None:
            raise self.error
        if self.last_result is None or self.turn_open and not (self.task_turn and self.task_turn.waiting):
            raise RuntimeError(server_text(None, "cli_acp_last_prompt_missing"))
        turn = self.task_turn
        if turn is not None and turn.executor_error and not turn.complete and not turn.waiting:
            raise RuntimeError(agy_error_text(turn.executor_error, "cli_agy_retry_gave_up"))
        return self.last_result

    async def _tick(self):
        async with self.lock:
            if self.closing:
                return
            if self.idle_deadline is not None and time.monotonic() >= self.idle_deadline:
                self.idle_deadline = None
                await self.close_stdin()
            elif self.background.holding:
                if self.background.poll(self.job, self.process.pid) and not self.turn_open:
                    await self._after_background()
                elif not self.background.holding and not self.turn_open:
                    await self._end_turn()
