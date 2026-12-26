from __future__ import annotations

import base64
from pathlib import Path

from ..texts import server_text
from .acp_stream import AcpStream
from .call_usage import call_usage_from_events


AUTH_REQUIRED_CODE = -32000
AUTH_MARKERS = ("not authenticated", "not signed in", "not logged in", "unauthenticated", "authentication required")
MODEL_MARKERS = ("cannot use this model",)
EXHAUSTION_MARKERS = ("usage limit", "rate limit", "quota exceeded", "out of credits")


class GrokError(RuntimeError):
    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind


def grok_command(executable):
    return [str(executable), "--no-auto-update", "agent", "stdio"]


def prompt_blocks(text, attachments):
    blocks = [dict(type="text", text=text)]
    for item in attachments:
        try:
            blocks.append(_attachment_block(item))
        except (OSError, ValueError) as err:
            raise GrokError("attachment", server_text(None, "cli_grok_attachment_failed",
                                                      name=item.get("name") or item.get("path"), detail=err)) from err
    return blocks


def _attachment_block(item):
    path = Path(item["path"]).resolve()
    if item["kind"] == "image":
        return dict(type="image", mimeType=item.get("mime", "image/png"),
                    data=base64.b64encode(path.read_bytes()).decode("ascii"))
    if item["kind"] not in ("file", "text"):
        raise ValueError(item["kind"])
    if not path.is_file():
        raise FileNotFoundError(str(path))
    return dict(type="resource_link", uri=path.as_uri(), name=item.get("name") or path.name)


def model_params(session_id, model, effort):
    params = dict(sessionId=session_id, modelId=model)
    if effort and effort != "none":
        params["_meta"] = dict(reasoningEffort=effort)
    return params


def request_error(operation, error):
    detail = str(error)
    lowered = detail.casefold()
    code = error.get("code") if isinstance(error, dict) else None
    if code == AUTH_REQUIRED_CODE or any(marker in lowered for marker in AUTH_MARKERS):
        return GrokError("auth", server_text(None, "cli_grok_auth", detail=detail))
    if any(marker in lowered for marker in EXHAUSTION_MARKERS):
        return GrokError("exhausted", server_text(None, "cli_grok_exhausted", detail=detail))
    if operation == "session/set_model" or any(marker in lowered for marker in MODEL_MARKERS):
        return GrokError("model", server_text(None, "cli_grok_model", detail=detail))
    kind = "session" if operation == "session/resume" else "failed"
    return GrokError(kind, server_text(None, "cli_grok_operation_error", operation=operation, error=detail))


def permission_option(params, kind):
    options = params.get("options") if isinstance(params, dict) else None
    for option in options if isinstance(options, list) else []:
        if isinstance(option, dict) and option.get("kind") == kind and option.get("optionId"):
            return option["optionId"]
    return None


def permission_reply(option_id):
    outcome = dict(outcome="selected", optionId=option_id) if option_id else dict(outcome="cancelled")
    return dict(result=dict(outcome=outcome))


def permission_decision(method, params, session_id):
    if method != "session/request_permission":
        return dict(error=dict(code=-32601, message=server_text(None, "cli_grok_request_unsupported"))), None
    own = isinstance(params, dict) and params.get("sessionId") == session_id
    allowed = permission_option(params, "allow_once") if own else None
    denied = None
    if own and not allowed:
        call = params.get("toolCall")
        title = call.get("title") if isinstance(call, dict) else None
        title = title if isinstance(title, str) and title.strip() else server_text(None, "cli_tool_unknown")
        denied = " ".join(title.split())
    return permission_reply(allowed or permission_option(params, "reject_once")), denied


class GrokAcp(AcpStream):
    cli_name = "Grok"
    input_mode = ""
    prompt_blocks = staticmethod(prompt_blocks)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.body = []
        self.denied = []
        self.turn_cancelled = False

    @staticmethod
    def _wrap_error(message):
        return GrokError("failed", message)

    async def send_prompt(self, blocks, *, after_wait=False):
        if self.connection:
            self.connection.sent = True
            self.connection.sid = self.returned_session_id
        fresh = not self.turn_open or self.last_prompt_id is None
        self.last_prompt_id = await self.client.send("session/prompt",
            dict(sessionId=self.returned_session_id, prompt=blocks))
        if fresh:
            self.progress.reset()
            if self.task_turn is None:
                self.prompt_outputs = []
        self.messages = []
        self.body = []
        self.denied = []
        self.cancel_sent = False
        self.turn_cancelled = False
        self.turn_after_wait = after_wait
        self.turn_delivery_id = None
        self.turn_open = True
        self.idle_deadline = None
        self.background.turn_started(fresh=fresh)

    async def deliver(self, text, attachments):
        return dict(status="queued", reason=self.unavailable() or "unsupported", delivery_id=None)

    async def handle(self, event):
        method = event.get("method")
        if method is None:
            await self._handle_response(event)
        elif "id" in event:
            await self._handle_request(event["id"], method, event.get("params"))
        elif method == "session/update":
            self._handle_update(event)

    async def _handle_request(self, request_id, method, params):
        if method == "session/request_permission" and self.cancel_sent:
            await self.client.reply(request_id, permission_reply(None))
            return
        response, denied = permission_decision(method, params, self.returned_session_id)
        if denied:
            self.denied.append(denied)
        await self.client.reply(request_id, response)

    def _handle_update(self, event):
        params = event.get("params")
        if not isinstance(params, dict) or params.get("sessionId") != self.returned_session_id or not self.turn_open:
            return
        update = params.get("update")
        content = update.get("content") if isinstance(update, dict) else None
        kind = update.get("sessionUpdate") if isinstance(update, dict) else None
        if not isinstance(update, dict) or kind == "agent_message_chunk" and not isinstance(content, dict):
            raise GrokError("protocol", server_text(None, "cli_grok_response_invalid", operation="session/update"))
        if kind in ("agent_message_chunk", "agent_thought_chunk", "tool_call"):
            self.background.activity()
        if kind == "agent_message_chunk":
            if content.get("type") == "text" and isinstance(content.get("text"), str):
                self.messages.append(content["text"])
                self.body.append(content["text"])
        elif kind == "tool_call":
            self.messages = []
        self._emit_progress(event)

    async def _handle_response(self, event):
        request_id = event.get("id")
        if isinstance(request_id, bool) or not isinstance(request_id, (int, str)):
            return
        entry = self.client.pending.pop(request_id, None)
        if entry is None:
            return
        operation = entry[0]
        if operation == "session/prompt":
            self.prompt_outputs.append(event)
        if "error" in event:
            error = request_error(operation, event["error"])
            received = "".join(self.body).strip()
            if operation == "session/prompt" and received:
                error = GrokError(error.kind,
                                  str(error) + server_text(None, "cli_acp_received_response", response=received))
            raise error
        result = event.get("result", {})
        if not isinstance(result, dict):
            raise GrokError("protocol", server_text(None, "cli_grok_response_invalid", operation=operation))
        if operation == "initialize":
            await self._open_session(result)
        elif operation in ("session/new", "session/resume"):
            await self._select_model(operation, result)
        elif operation == "session/set_model":
            await self.send_prompt(self._initial_blocks())
        elif operation == "session/prompt" and request_id == self.last_prompt_id:
            await self._finish_turn(result)

    async def _open_session(self, result):
        if result.get("protocolVersion") != 1:
            raise GrokError("protocol", server_text(None, "cli_grok_protocol_unsupported"))
        session = dict(cwd=self.cwd, mcpServers=[])
        if self.session_mode == "resume":
            session["sessionId"] = self.session_id
        await self.client.send("session/resume" if self.session_mode == "resume" else "session/new", session)

    async def _select_model(self, operation, result):
        resumed = operation == "session/resume"
        returned_id = result.get("sessionId") or (self.session_id if resumed else None)
        if not isinstance(returned_id, str) or not returned_id:
            raise GrokError("protocol", server_text(None, "cli_grok_no_session_id"))
        if resumed and returned_id != self.session_id:
            raise GrokError("session", server_text(None, "cli_grok_session_mismatch"))
        self.returned_session_id = returned_id
        self._record_window(result.get("models"))
        await self.client.send("session/set_model", model_params(returned_id, self.model, self.effort))

    async def open_session(self, rpc, old):
        result = await rpc("session/new", cwd=self.cwd, mcpServers=[])
        session_id = result["sessionId"]
        if session_id == old:
            raise ValueError(session_id)
        params = model_params(session_id, self.model, self.effort)
        await rpc("session/set_model", **params)
        return session_id

    def _record_window(self, models):
        available = models.get("availableModels") if isinstance(models, dict) else None
        for item in available if isinstance(available, list) else []:
            meta = item.get("_meta") if isinstance(item, dict) and item.get("modelId") == self.model else None
            size = meta.get("totalContextTokens") if isinstance(meta, dict) else None
            if type(size) is int and size > 0:
                self.context_window_size = size

    async def _finish_turn(self, result):
        reason = result.get("stopReason")
        cancelled = self.cancel_sent
        received = "".join(self.body).strip()
        if not cancelled and reason == "cancelled" and self.denied:
            message = server_text(None, "cli_grok_denied", tools=", ".join(dict.fromkeys(self.denied)))
            if received:
                message += server_text(None, "cli_acp_received_response", response=received)
            raise GrokError("denied", message)
        if not cancelled and reason != "end_turn":
            raise GrokError("failed", server_text(None, "cli_grok_turn_incomplete", reason=reason))
        text = "".join(self.messages).strip()
        if not text and not cancelled:
            raise GrokError("failed", server_text(None, "cli_empty_output"))
        meta = result.get("_meta")
        used = meta.get("totalTokens") if isinstance(meta, dict) else None
        self.context_used = used if type(used) is int and used > 0 else None
        usage = call_usage_from_events("Grok", self.prompt_outputs, {})
        if usage:
            usage["session_id"] = self.returned_session_id
        value = dict(text=text or server_text(None, "cli_user_interrupted"), model=self.model,
                     effort=self.effort, usage=usage)
        if self.session_mode is not None:
            session = dict(session_id=self.returned_session_id, context_tokens=self.context_used)
            if self.context_window_size is not None:
                session["context_window_size"] = self.context_window_size
            value["session"] = session
        self.turn_cancelled = cancelled
        await self._close_turn(value, "cancelled" if cancelled else reason, cancelled)

    def _report_parsed(self, interrupted):
        if interrupted:
            self.task_turn.complete, self.task_turn.failed = False, True

    def finish(self, lines):
        if self.error is not None:
            raise self.error
        if self.last_result is None or self.turn_open and not (self.task_turn and self.task_turn.waiting):
            raise GrokError("ended", server_text(None, "cli_grok_no_completion"))
        if self.task_turn is not None and self.turn_cancelled:
            raise GrokError("cancelled", server_text(None, "cli_user_interrupted"))
        return self.last_result
