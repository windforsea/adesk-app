from __future__ import annotations

import asyncio
import time
import uuid

from .winjob import remaining_processes
from .background_wait import BackgroundWait
from .stream_process import StreamProcess


class AgyStream(StreamProcess):
    cli_name = "Antigravity"
    wakes_after_background = False
    shutdown_timeout = 1.0
    child_grace_seconds = 1.0

    def __init__(self, runner, request, model, effort, session_mode, session_id, session_parser, on_event,
                 *, task_turn=None):
        self.runner, self.request = runner, request
        self.model, self.effort = model, effort
        self.session_mode, self.session_id = session_mode, session_id
        self.on_event = on_event
        self.task_turn = task_turn
        self.process = self.job = None
        self.lock = asyncio.Lock()
        self.turn_delivery_id = None
        self.turn_open = True
        self.returned_session_id = None
        self.last_result = self.error = None
        self.result_count = 0
        self.closing = False
        self.close_deadline = None
        self.terminated_after_result = False
        self.terminated_processes = []
        self._terminated_in_close_deadline = False
        self.background = BackgroundWait(wakes=self.wakes_after_background, chat=task_turn is None,
                                         on_change=self._wait_changed)

    def emit(self, kind, **fields):
        if self.on_event:
            self.on_event(dict(type=kind, event_id=uuid.uuid4().hex, request_id=self.request["id"],
                               run_id=self.request.get("run_id"), **fields))

    async def close_stdin(self):
        if self.closing:
            return
        self.closing = True
        self.close_deadline = time.monotonic() + self.shutdown_timeout
        if self.process.stdin:
            try:
                if self.job:
                    await asyncio.to_thread(self.process.stdin.close)
                else:
                    self.process.stdin.close()
            except (OSError, ValueError):
                pass

    async def close_input(self):
        async with self.lock:
            self.background.turn_started()
            self.idle_deadline = None
            await self.close_stdin()

    def _terminate_at_deadline(self):
        if self.job.closed:
            return
        if self.collects_leftovers:
            root_pid = self.process.pid if self.process is not None else None
            self.terminated_processes = remaining_processes(self.job, root_pid)
            self._terminated_in_close_deadline = True
        self.job.terminate()

    async def watch_process(self, owner):
        while self.process.returncode is None:
            if self.close_deadline is not None and time.monotonic() >= self.close_deadline:
                self.terminated_after_result = self.last_result is not None and not self.turn_open and self.error is None
                if self.job:
                    record = self.runner._active_processes.get(self.request["id"])
                    if record:
                        async with record["cancel_lock"]:
                            self._terminate_at_deadline()
                    else:
                        self._terminate_at_deadline()
                else:
                    await self.runner.cancel(self.request["id"])
                break
            await asyncio.sleep(.02)
        if self.job and self.collects_leftovers:
            record = self.runner._active_processes.get(self.request["id"])
            if record:
                async with record["cancel_lock"]:
                    await self.reap_job(owner)
