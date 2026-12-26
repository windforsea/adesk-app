from __future__ import annotations

from ..texts import server_text
import asyncio
import base64
from pathlib import Path
import uuid

from ..storage.attachment_prompt import prompt_section
from .acp_stream import AcpStream
from .agy_plugin_mcp import with_plugin_mcp
from .call_usage import call_usage_from_events, split_context_usage
from .progress import agy_error_text, agy_executor_error, agy_exhausted_answer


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


class AgyAcp(AcpStream):
    input_mode = "same_turn"
    prompt_blocks = staticmethod(prompt_blocks)
    _wrap_error = RuntimeError

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.steered = False
        self.turn_usage = None
        self.last_call_tokens = None
        self.tool_states = {}
        self.active_calls = set()
        self.waiting_calls = set()
        self.last_update_kind = None
        self.turn_notified = False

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
            self.steered = False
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
            steering = self.turn_open
            try:
                await self.send_prompt(blocks, delivery_id)
            except (OSError, ValueError) as err:
                return dict(status="queued", reason=f"write_failed: {err}", delivery_id=None)
            self.steered = steering
            if waiting:
                return dict(status="next_turn", reason="turn_boundary", delivery_id=delivery_id)
            return dict(status="same_turn", reason="", delivery_id=delivery_id)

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

    async def handle(self, event):
        method = event.get("method")
        if method is not None:
            if "id" in event:
                await self.client.reply(event["id"], self.server_response(method, event.get("params")))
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
                    if self.steered:
                        self._report_steered_text()
                    self.messages.append(content["text"])
            elif kind == "tool_call":
                self.messages = []
                self.steered = False
            elif kind == "usage_update":
                used = update.get("used")
                size = update.get("size")
                if type(used) is int and used >= 0:
                    self.context_used = used
                    self._record_turn_usage(update)
                if type(size) is int and size >= 0:
                    self.context_window_size = size
            self._emit_progress(event)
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
            session = await asyncio.to_thread(with_plugin_mcp, session)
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
                await self.send_prompt(self._initial_blocks())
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
            if self.task_turn is None and agy_exhausted_answer(text):
                raise RuntimeError(text)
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
                    details = split_context_usage("Antigravity", self.last_call_tokens).get("context_usage")
                    if details is not None:
                        session["context_usage"] = details
                    value["session"] = session
                else:
                    value["session"] = dict(session_id=self.returned_session_id, context_tokens=None)
            await self._close_turn(value, reason, reason == "cancelled")

    def _hold_decided(self, held):
        self.waiting_calls = self.active_calls.copy() if held else set()
        self.cleanup_wait = held and self.turn_notified and not self.waiting_calls

    def _report_steered_text(self):
        text = "".join(self.messages).strip()
        self.messages = []
        self.steered = False
        self.progress.parts = []
        if text:
            self.last_progress_text = text
            self.emit("PROGRESS_TEXT", text=text)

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

    def finish(self, lines):
        if self.error is not None:
            raise self.error
        if self.last_result is None or self.turn_open and not (self.task_turn and self.task_turn.waiting):
            raise RuntimeError(server_text(None, "cli_acp_last_prompt_missing"))
        turn = self.task_turn
        if turn is not None and turn.exhausted:
            raise RuntimeError(turn.exhausted)
        if turn is not None and turn.executor_error and not turn.complete and not turn.waiting:
            raise RuntimeError(agy_error_text(turn.executor_error, "cli_agy_retry_gave_up"))
        return self.last_result
