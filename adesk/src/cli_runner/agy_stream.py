from __future__ import annotations

import asyncio
import time

from .winjob import remaining_processes
from .background_wait import BackgroundWait
from .stream_process import StreamProcess


class AgyStream(StreamProcess):
    cli_name = "Antigravity"
    wakes_after_background = False
    shutdown_timeout = 1.0
    child_grace_seconds = 1.0

    def __init__(self, runner, request, model, effort, session_mode, session_id, on_event,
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
        self.background = BackgroundWait(wakes=self.wakes_after_background,
                                         on_change=self._wait_changed)

    def _terminate_at_deadline(self):
        if self.job.closed:
            return
        if self.collects_leftovers:
            root_pid = self.process.pid if self.process is not None else None
            self.terminated_processes = remaining_processes(self.job, root_pid)
            self._terminated_in_close_deadline = True
        self.job.terminate()

    async def _tick(self):
        pass

    async def watch_process(self, owner):
        while self.process.returncode is None:
            await self._tick()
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
            await self.wait_change()
        if self.job and self.collects_leftovers:
            record = self.runner._active_processes.get(self.request["id"])
            if record:
                async with record["cancel_lock"]:
                    await self.reap_job(owner)
