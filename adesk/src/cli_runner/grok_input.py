from __future__ import annotations

import asyncio
import time
import uuid

from .acp_stream import AcpStream
from .process import exit_future


INTERJECT = "_x.ai/interject"


def queued(reason):
    return dict(status="queued", reason=reason, delivery_id=None)


class Interjection:
    def __init__(self, request_id, delivery_id, text):
        self.request_id = request_id
        self.delivery_id = delivery_id
        self.text = text
        self.ready = asyncio.get_running_loop().create_future()
        self.result = None
        self.returned = False
        self.reflected = False
        self.text_separated = False

    def resolve(self, status, reason=""):
        self.result = queued(reason) if status == "queued" else dict(
            status=status, reason=reason, delivery_id=self.delivery_id)
        if not self.ready.done():
            self.ready.set_result(None)


class GrokInput(AcpStream):
    input_mode = "same_turn"
    interjection = None

    async def deliver(self, text, attachments):
        self.changed.set()
        async with self.lock:
            reason = self.unavailable() or ("session_not_ready" if self.last_prompt_id is None else "")
            if reason:
                return queued(reason)
            if self.interruption is not None or self.cancel_sent:
                return queued("interrupt_pending")
            delivery_id = str(uuid.uuid4())
            try:
                if not self.turn_open:
                    if not self.background.holding or self.pending_tasks:
                        return queued("turn_boundary")
                    await self.send_prompt(self.prompt_blocks(text, attachments), delivery_id=delivery_id)
                    return dict(status="next_turn", reason="turn_boundary", delivery_id=delivery_id)
                if attachments or getattr(self.client, "interject_unsupported", False):
                    return queued("unsupported")
                if self.interjection and not self.interjection.ready.done():
                    return queued("input_pending")
                request_id = await self.client.send(INTERJECT, dict(sessionId=self.returned_session_id, text=text))
            except (OSError, ValueError, RuntimeError) as err:
                return queued(f"write_failed: {err}")
            self.interjection = item = Interjection(request_id, delivery_id, text)
        return await self._wait_delivery(item)

    async def _wait_delivery(self, item):
        exited = exit_future(self.process.raw)
        try:
            await asyncio.wait((item.ready, exited), timeout=self.runner.interrupt_timeout,
                               return_when=asyncio.FIRST_COMPLETED)
            async with self.lock:
                if item.result is None:
                    reason = "process_ended" if exited.done() else "input_timeout"
                    self._reject_input(reason)
                item.returned = True
                return item.result
        finally:
            exited.cancel()

    def _reject_input(self, reason):
        item = self.interjection
        if item and item.result is None:
            item.resolve("queued", reason)
            self.interjection = None
            self.changed.set()

    def _interrupt_sent(self):
        self._reject_input("interrupt_pending")

    async def close_stdin(self):
        self._reject_input("stdin_closed")
        await super().close_stdin()

    def _input_response(self, request_id, event):
        error = event.get("error")
        if isinstance(error, dict) and error.get("code") == -32601:
            self.client.interject_unsupported = True
        item = self.interjection
        if not item or item.request_id != request_id:
            return
        if "error" in event or "result" not in event:
            self._reject_input("unsupported")
        else:
            item.resolve("same_turn")

    def _input_notice(self, params):
        item = self.interjection
        if (item and isinstance(params, dict) and params.get("sessionId") == self.returned_session_id
                and params.get("text") == item.text):
            item.resolve("same_turn")

    def _remote_delivery(self):
        item = self.interjection
        if not item:
            return None
        status = "queued" if self.task_turn is not None else "next_turn"
        if item.returned:
            self.emit("LIVE_INPUT_DELIVERY", delivery_id=item.delivery_id, status=status, reason="turn_boundary")
        else:
            item.resolve(status, "turn_boundary")
        self.interjection = None
        if self.idle_deadline is not None and not self.turn_cancelled:
            self.idle_deadline = time.monotonic()
            self.changed.set()
        return item.delivery_id if status == "next_turn" else None

    async def _end_turn(self):
        item = self.interjection
        if item and not item.reflected and not self.request.get("stopped_by_user"):
            self.idle_deadline = time.monotonic() + self.background.wake_output_seconds
            return
        await super()._end_turn()

    async def _idle_expired(self):
        if self.turn_cancelled:
            await super()._idle_expired()
            return
        self._reject_input("turn_boundary")
        await super()._end_turn()
