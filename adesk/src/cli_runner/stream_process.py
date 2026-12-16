from __future__ import annotations

from ..texts import server_text
import asyncio
import os
import time

from .engine_io import cli_event, display_failed
from .process import close_pipes, start_pipe_reader
from . import process as cli_process
from .winjob import remaining_processes
from . import winjob


def emit_cli_event(on_event, kind, request, request_id, **fields):
    if on_event:
        on_event(cli_event(kind, request_id=request_id, run_id=request.get("run_id"), **fields))


def emit_display(on_event, kind, request, request_id, **fields):
    try:
        emit_cli_event(on_event, kind, request, request_id, **fields)
    except Exception as err:
        display_failed(kind, err)


async def write_stream(process, job, data):
    if job:
        def send():
            process.stdin.write(data)
            process.stdin.flush()
        await asyncio.to_thread(send)
    else:
        process.stdin.write(data)
        await process.stdin.drain()


class _Reader:
    def __init__(self, stream, limit, cli_name):
        self.limit, self.cli_name = limit, cli_name
        self.stream = stream
        self.queue = self.stop = None

    async def readline(self):
        if self.queue is None:
            self.queue, self.stop = start_pipe_reader(self.stream.readline, self.limit + 1, asyncio.get_running_loop())
        line, error = await self.queue.get()
        if error:
            raise error
        if len(line) > self.limit:
            raise ValueError(server_text(None, "cli_output_line_too_long", name=self.cli_name))
        return line


class _Process:
    def __init__(self, process, limit, cli_name):
        self.raw = process
        self.cli_name = cli_name
        self.pid, self.stdin = process.pid, process.stdin
        self.stdout = _Reader(process.stdout, limit, cli_name)
        self.stderr = _Reader(process.stderr, limit, cli_name)

    def close(self):
        for reader in (self.stdout, self.stderr):
            if reader.stop:
                reader.stop.set()
        close_pipes((self.stdin, self.raw.stdout, self.raw.stderr))

    @property
    def returncode(self):
        return self.raw.poll()

    async def wait(self):
        return await cli_process.wait_exit(self.raw, self.cli_name)


class StreamEvents:
    @property
    def event_request_id(self):
        return self.request["id"]

    @property
    def changed(self):
        event = self.__dict__.get("_changed")
        if event is None:
            event = self.__dict__["_changed"] = asyncio.Event()
        return event

    def emit(self, kind, **fields):
        emit_cli_event(self.on_event, kind, self.request, self.event_request_id, **fields)

    def display(self, kind, **fields):
        emit_display(self.on_event, kind, self.request, self.event_request_id, **fields)

    def _wait_changed(self, active, processes, commands):
        self.emit("BACKGROUND_WAIT", active=active, processes=processes, commands=commands)

    def _complete_turn(self, result):
        fields = dict(after_wait=True) if self.turn_after_wait else {}
        self.turn_after_wait = False
        self.emit("TURN_COMPLETED", delivery_id=self.turn_delivery_id, result=result, **fields)

    async def close_input(self):
        async with self.lock:
            self.background.turn_started()
            self.idle_deadline = None
            await self._after_input_closed()
        self.changed.set()

    async def _after_input_closed(self):
        pass


class StreamProcess(StreamEvents):
    connection = None
    cli_name = ""
    line_limit = 16 * 1024 * 1024
    reports_stdin_closed = False

    @property
    def collects_leftovers(self):
        return self.task_turn is None or self.task_turn.complete

    def _holds_background(self):
        return self.task_turn is None or self.task_turn.holds_background()

    async def _after_input_closed(self):
        await self.close_stdin()

    async def wait_change(self):
        now = time.monotonic()
        timeout = cli_process.OUTPUT_WAIT_SECONDS
        for deadline in (getattr(self, "idle_deadline", None), self.close_deadline):
            if deadline is not None:
                timeout = min(timeout, deadline - now)
        await cli_process.wait_change(self.cli_name, self.process, self.changed, timeout)

    async def close_stdin(self):
        if self.closing:
            return
        self.closing = True
        if self.connection:
            self.finished.set()
        else:
            self.close_deadline = time.monotonic() + self.shutdown_timeout
            self.changed.set()
        if not self.connection and self.process.stdin:
            try:
                if self.job:
                    await asyncio.to_thread(self.process.stdin.close)
                else:
                    self.process.stdin.close()
            except (OSError, ValueError):
                pass
        if self.reports_stdin_closed and self.task_turn is None:
            try:
                self.emit("LIVE_INPUT_CLOSED", reason="stdin_closed")
            except Exception:
                pass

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
        await write_stream(self.process, self.job, data)

    async def reap_job(self, owner):
        if self.job.closed:
            return
        if self.job.evidence()["active_processes"]:
            if self.collects_leftovers and not self._terminated_in_close_deadline and self.child_grace_seconds > 0:
                grace_deadline = time.monotonic() + self.child_grace_seconds
                while self.job.evidence()["active_processes"] and time.monotonic() < grace_deadline:
                    await cli_process.cleanup_pause(self.cli_name)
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
            await cli_process.cleanup_pause(self.cli_name)

    def close(self):
        if self.job:
            if not self.job.closed and self.job.final_evidence:
                self.job.close()
            if self.job.closed:
                self.process.close()
