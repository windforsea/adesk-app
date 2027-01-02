from __future__ import annotations

import asyncio
import time

from .acp_client import AcpClient, initialize_params
from .agy_stream import AgyStream
from .background_wait import RESUME_PROMPT
from .call_usage import json_output_event
from .engine_io import display_failed
from .live_input import interrupt_grace
from .progress import AcpProgressTracker


class AcpStream(AgyStream):
    reports_stdin_closed = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.client = AcpClient(self.write)
        self.progress = AcpProgressTracker()
        self.cwd = None
        self.directories = []
        self.prompt_outputs = []
        self.messages = []
        self.last_prompt_id = None
        self.interruption = None
        self.cancel_sent = False
        self.idle_deadline = None
        self.context_used = None
        self.context_window_size = None
        self.turn_after_wait = False
        self.cleanup_wait = False

    def _initial_blocks(self):
        return self.prompt_blocks(self.initial_prompt, self.request.get("attachments", []))

    async def start(self, data):
        self.initial_prompt = data.decode("utf-8", errors="replace") if isinstance(data, bytes) else data
        async with self.lock:
            if self.returned_session_id:
                await self.send_prompt(self._initial_blocks())
                return
            await self.client.send("initialize", initialize_params())

    def _interrupt_sent(self):
        pass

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
            self.cancel_sent = True
            try:
                await self.client.send("session/cancel", dict(sessionId=self.returned_session_id), notification=True)
                self._interrupt_sent()
            except (OSError, ValueError) as err:
                self.interruption = None
                self.cancel_sent = False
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
                await self.handle(event)
            except (RuntimeError, OSError, ValueError) as err:
                self.error = err if isinstance(err, RuntimeError) else self._wrap_error(str(err))
                if self.task_turn is not None:
                    self.task_turn.failed = True
                if self.interruption is not None and not self.interruption.done():
                    self.interruption.set_result(dict(interrupted=False, reason="turn_failed"))
                await self.close_stdin()

    def _emit_progress(self, event):
        for operation, event_type in ((lambda: self.progress.feed(event), "PROGRESS_TEXT"),
                (lambda: self.progress.activities(event, self.request.get("project_root")), "TOOL_ACTIVITY")):
            try:
                for text in operation():
                    self.emit(event_type, text=text)
            except Exception as err:
                display_failed(event_type, err)

    def _report_parsed(self, interrupted):
        pass

    def _hold_decided(self, held):
        pass

    async def _close_turn(self, value, reason, interrupted):
        self.last_result = value
        if self.task_turn is not None:
            await self.task_turn.parse_async(dict(stopReason=reason, text=value["text"], usage=value["usage"]))
            self._report_parsed(interrupted)
        self.turn_open = False
        self.result_count += 1
        if interrupted and self.connection:
            self.connection.invalid = True
        held = (not interrupted and self.job is not None and self._holds_background()
                and self.background.hold(self.job, self.process.pid, self.changed))
        if not held and self.background.holding:
            self.background.turn_started()
        self._hold_decided(held)
        if self.task_turn is None:
            self._complete_turn(value)
        if self.interruption is not None and not self.interruption.done():
            self.interruption.set_result(dict(interrupted=interrupted, reason="" if interrupted else "turn_completed"))
        if interrupted:
            self.idle_deadline = time.monotonic() + interrupt_grace(self.runner, self.request)
        elif not self.background.holding:
            await self._end_turn()

    async def _end_turn(self):
        if self.task_turn is not None and (prompt := self.task_turn.retry_prompt()):
            try:
                await self.send_prompt(self.prompt_blocks(prompt, []))
                return
            except (OSError, ValueError):
                self.task_turn.waiting = False
        await self.close_stdin()

    async def _after_background(self, **options):
        if not self.cleanup_wait and not self.unavailable():
            try:
                await self.send_prompt(self.prompt_blocks(RESUME_PROMPT, []), after_wait=True, **options)
                return
            except (OSError, ValueError):
                pass
        await self._end_turn()

    async def _idle_expired(self):
        await self.close_stdin()

    async def _tick(self):
        async with self.lock:
            if self.closing:
                return
            if self.idle_deadline is not None and time.monotonic() >= self.idle_deadline:
                self.idle_deadline = None
                await self._idle_expired()
            elif self.background.holding:
                if self.background.poll(self.job, self.process.pid) and not self.turn_open:
                    await self._after_background()
                elif not self.background.holding and not self.turn_open:
                    await self._end_turn()
