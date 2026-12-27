import asyncio
import json

from .acp_client import encode_message
from .agy_plugin_mcp import with_plugin_mcp
from .stream_process import write_stream
from . import process as cli_process
from .call_usage import json_output_event
from .claude_stream import user_message


class StreamConnection:
    def __init__(self, live):
        self.process, self.job = live.process, live.job
        self.client = getattr(live, "client", None)
        if self.client:
            self.client.write = self.write
        self.options = (live.cwd, live.directories, live.model, live.effort) if self.client else None
        self.open_session = getattr(live, "open_session", None)
        self.failed = False
        self.queue = self.errors = None
        self.readers = [asyncio.create_task(self._pump(stream, error))
                        for stream, error in ((self.process.stdout, False), (self.process.stderr, True))]

    async def _pump(self, stream, error):
        try:
            while line := await stream.readline():
                target = self.errors if error else self.queue
                if target is not None:
                    target.put_nowait(line)
                elif not error and line.strip():
                    self._idle_output(line)
        except (OSError, ValueError, RuntimeError):
            self.failed = True
        finally:
            if not error:
                self.failed = True
                if self.queue is not None:
                    self.queue.put_nowait(b"")

    def alive(self):
        return not self.failed and self.process.returncode is None and not (self.job and self.job.closed)

    def attach(self, live, entry):
        self.queue, self.errors = asyncio.Queue(), asyncio.Queue()
        live.process, live.job = self.process, self.job
        live.connection = entry
        live.finished = asyncio.Event()
        if self.options:
            live.client = self.client
            live.returned_session_id = entry.sid if self.client.sequence else None
        elif entry.sid:
            live.session_id = entry.sid

    def detach(self, live):
        if self.client and self.client.pending:
            self.failed = True
        while not self.queue.empty():
            self._idle_output(self.queue.get_nowait())
        self.queue = self.errors = None

    def _idle_output(self, line):
        event = json_output_event(line.decode("utf-8", errors="replace")) or {}
        method = event.get("method")
        if "id" not in event and isinstance(method, str) and method.startswith("_x.ai/"):
            return
        if event.get("type") not in ("keep_alive", "command_lifecycle"):
            self.failed = True

    async def write(self, data):
        await write_stream(self.process, self.job, data)

    async def _next(self):
        line = await self.queue.get()
        if not line:
            raise EOFError()
        return json.loads(line.decode("utf-8"))

    async def _rpc(self, method, **params):
        request_id = await self.client.send(method, params)
        while True:
            event = await self._next()
            if event.get("id") == request_id and "method" not in event:
                self.client.pending.pop(request_id)
                return event["result"]

    async def reset_session(self, old):
        self.queue = asyncio.Queue()
        try:
            if self.open_session:
                return await self.open_session(self._rpc, old)
            if self.options:
                cwd, dirs, model, effort = self.options
                params = await asyncio.to_thread(with_plugin_mcp, dict(cwd=cwd, additionalDirectories=dirs))
                result = await self._rpc("session/new", **params)
                sid = result["sessionId"]
                if sid == old:
                    raise ValueError()
                for key, value in (("model", model), ("thought_level", effort)):
                    await self._rpc("session/set_config_option", sessionId=sid, configId=key, value=value)
                return sid
            await self.write(encode_message(user_message("/clear")))
            sid = None
            reset = False
            while True:
                event = await self._next()
                if "conversation_reset" in (event.get("type"), event.get("subtype")):
                    reset = True
                    sid = event.get("session_id")
                if reset and event.get("type") == "system" and event.get("subtype") == "init":
                    sid = event.get("session_id")
                if event.get("type") == "result":
                    if event.get("subtype") == "success" and not event.get("is_error") and event.get("session_id") == sid:
                        return sid
                    raise ValueError()
        finally:
            self.queue = None

    async def close(self):
        try:
            if self.process.returncode is None:
                try:
                    if self.job:
                        await asyncio.wait_for(asyncio.to_thread(self.process.stdin.close), 1)
                    else:
                        self.process.stdin.close()
                    await asyncio.wait_for(self.process.wait(), 1)
                except (OSError, ValueError, TimeoutError):
                    if self.process.returncode is None:
                        if self.job and not self.job.closed:
                            self.job.terminate()
                        elif not self.job:
                            self.process.kill()
                        await asyncio.wait_for(self.process.wait(), 5)
            if self.job and not self.job.closed:
                if self.job.evidence()["active_processes"]:
                    self.job.terminate()
                async with asyncio.timeout(5):
                    while self.job.evidence()["active_processes"]:
                        await cli_process.cleanup_pause("connection")
                self.job.final_evidence = self.job.evidence()
        finally:
            if self.job:
                if not self.job.closed:
                    self.job.close()
                await asyncio.to_thread(self.process.close)
            for task in self.readers:
                task.cancel()
            await asyncio.gather(*self.readers, return_exceptions=True)
