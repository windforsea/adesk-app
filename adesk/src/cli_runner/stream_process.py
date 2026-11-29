from __future__ import annotations

from ..texts import server_text
import asyncio
import os
import time

from .winjob import remaining_processes
from . import winjob


class _Reader:
    def __init__(self, stream, limit, cli_name):
        self.stream, self.limit, self.cli_name = stream, limit, cli_name

    async def readline(self):
        line = await asyncio.to_thread(self.stream.readline, self.limit + 1)
        if len(line) > self.limit:
            raise ValueError(server_text(None, "cli_output_line_too_long", name=self.cli_name))
        return line


class _Process:
    def __init__(self, process, limit, cli_name):
        self.raw = process
        self.pid, self.stdin = process.pid, process.stdin
        self.stdout = _Reader(process.stdout, limit, cli_name)
        self.stderr = _Reader(process.stderr, limit, cli_name)

    @property
    def returncode(self):
        return self.raw.poll()

    async def wait(self):
        while self.returncode is None:
            await asyncio.sleep(.02)
        return self.returncode


class StreamProcess:
    cli_name = ""
    line_limit = 16 * 1024 * 1024

    @property
    def collects_leftovers(self):
        return self.task_turn is None or self.task_turn.complete

    def _holds_background(self):
        return self.task_turn is None or self.task_turn.holds_background()

    def _wait_changed(self, active, processes, commands):
        self.emit("BACKGROUND_WAIT", active=active, processes=processes, commands=commands)

    async def spawn(self, command, **kwargs):
        if os.name == "nt":
            self.job = winjob.WindowsJob()
            try:
                self.process = _Process(self.job.launch(command, **kwargs), self.line_limit, self.cli_name)
            except BaseException:
                self.job.close()
                raise
        else:
            self.process = await asyncio.create_subprocess_exec(*command, **kwargs)
        return self.process

    def unavailable(self):
        if self.process.returncode is not None:
            return "process_ended"
        if self.closing or self.process.stdin is None:
            return "stdin_closed"
        stream = self.process.stdin
        if (stream.closed if self.job else stream.is_closing()):
            return "stdin_closed"
        return ""

    async def write(self, data):
        if self.job:
            def send():
                self.process.stdin.write(data)
                self.process.stdin.flush()
            await asyncio.to_thread(send)
        else:
            self.process.stdin.write(data)
            await self.process.stdin.drain()

    async def reap_job(self, owner):
        if self.job.closed:
            return
        if self.job.evidence()["active_processes"]:
            if self.collects_leftovers and not self._terminated_in_close_deadline and self.child_grace_seconds > 0:
                grace_deadline = time.monotonic() + self.child_grace_seconds
                while self.job.evidence()["active_processes"] and time.monotonic() < grace_deadline:
                    await asyncio.sleep(.02)
            if self.job.evidence()["active_processes"]:
                if self.collects_leftovers and not self._terminated_in_close_deadline:
                    root_pid = self.process.pid if self.process is not None else None
                    self.terminated_processes = remaining_processes(self.job, root_pid)
                self.job.terminate()
        deadline = time.monotonic() + 5
        while True:
            scope = self.job.evidence()
            if scope["root_ended"] and scope["active_processes"] == 0:
                owner["scope_evidence"] = scope
                self.job.final_evidence = scope
                return
            if time.monotonic() >= deadline:
                raise RuntimeError(server_text(None, "cli_job_scope_unconfirmed"))
            await asyncio.sleep(.02)

    def close(self):
        if self.job:
            if not self.job.closed and self.job.final_evidence:
                self.job.close()
            if self.job.closed:
                for stream in (self.process.stdin, self.process.raw.stdout, self.process.raw.stderr):
                    stream.close()
