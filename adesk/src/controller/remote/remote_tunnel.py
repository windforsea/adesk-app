from __future__ import annotations

import asyncio
import threading
import time

from ...hub.tailcat import TailcatBlockedError
from ...remote.devices import TUNNEL_PORT

NEW_KEY = "remote_new_key"
REGION_KEY = "remote_region"


def _discard(opening):
    if not opening.cancelled() and opening.exception() is None:
        threading.Thread(target=opening.result().stop, daemon=True, name="remote-tunnel-discard").start()


class RemoteTunnel:
    restart_delays = (0, 5, 10, 20, 40)
    restart_interval = 60
    poll_seconds = 1
    retire_seconds = 600

    def __init__(self, core, open_server):
        self.core = core
        self._open_server = open_server
        self._lock = threading.Lock()
        self._generation = 0
        self._server = None
        self._task = None
        self._opening = None
        self._retiring = None
        self._status = "off"
        self._error = None

    @property
    def address(self):
        with self._lock:
            return self._server.address if self._server else ""

    def status(self):
        with self._lock:
            return self._status, self._error

    def start(self, port):
        self.stop()
        self._begin(port)

    def rotate(self, port, saved=None):
        server = self._reset(dict(saved or {}, **{NEW_KEY: True}))
        if server is not None:
            self._retire_later(server)
        if port is not None:
            self._begin(port)

    def _begin(self, port):
        with self._lock:
            generation = self._generation
            self._status = "opening"
        self.core.loop.call_soon_threadsafe(self._launch, generation, port)

    def stop(self):
        server = self._reset()
        if server is not None:
            server.stop()

    def _reset(self, saved=None):
        with self._lock:
            if saved:
                self.core.store.records.save_pc(saved)
            self._generation += 1
            server, self._server = self._server, None
            task, self._task = self._task, None
            self._status, self._error = "off", None
        if task is not None and not self.core.loop.is_closed():
            self.core.loop.call_soon_threadsafe(task.cancel)
        self._end_retiring()
        return server

    def _retire_later(self, server):
        timer = threading.Timer(self.retire_seconds, self._end_retiring, args=(server,))
        timer.daemon = True
        with self._lock:
            self._retiring = server, timer
        timer.start()

    def _end_retiring(self, expected=None):
        with self._lock:
            if self._retiring is None or expected not in (None, self._retiring[0]):
                return
            (server, timer), self._retiring = self._retiring, None
        timer.cancel()
        server.stop()

    def _current(self, generation):
        with self._lock:
            return generation == self._generation

    def _set(self, generation, status, error=None):
        with self._lock:
            if generation == self._generation:
                self._status, self._error = status, error

    def _launch(self, generation, port):
        if not self._current(generation):
            return
        task = asyncio.create_task(self._run(generation, port))
        task.add_done_callback(lambda done: self._done(generation, done))
        with self._lock:
            if generation == self._generation:
                self._task = task

    def _done(self, generation, task):
        if not task.cancelled() and (exc := task.exception()) is not None:
            self._set(generation, "error", str(exc))

    async def _open(self, port):
        record = self.core.store.records.pc()
        new_key = record.get(NEW_KEY) is True
        self._opening = opening = asyncio.ensure_future(self._open_server(
            f"{TUNNEL_PORT}:127.0.0.1:{port}", record.get(REGION_KEY, ""), new_key))
        try:
            server = await asyncio.shield(opening)
        except asyncio.CancelledError:
            opening.add_done_callback(_discard)
            raise
        return server, new_key

    def _adopt(self, generation, server, new_key):
        with self._lock:
            if generation != self._generation:
                return False
            if new_key:
                self.core.store.records.save_pc({NEW_KEY: False})
            self._server, self._status, self._error = server, "ready", None
        return True

    async def _run(self, generation, port):
        attempt = 0
        wait = 0
        while True:
            await asyncio.sleep(wait)
            while self._opening is not None and not self._opening.done():
                await asyncio.wait([self._opening])
            if not self._current(generation):
                return
            self._set(generation, "opening", self.status()[1])
            try:
                server, new_key = await self._open(port)
            except TailcatBlockedError as exc:
                self._set(generation, "error", str(exc))
                return
            except (OSError, ValueError, RuntimeError) as exc:
                self._set(generation, "error", str(exc))
            else:
                if not self._adopt(generation, server, new_key):
                    await asyncio.to_thread(server.stop)
                    return
                started = time.monotonic()
                while not await asyncio.to_thread(server.wait, self.poll_seconds):
                    if not self._current(generation):
                        return
                with self._lock:
                    if generation != self._generation:
                        return
                    self._server, self._status = None, "opening"
                self.core.store.records.error("remote_tunnel_exit", f"exit={server.exit_code}")
                await asyncio.to_thread(server.stop)
                if time.monotonic() - started >= self.restart_interval:
                    attempt = 0
            wait = self.restart_delays[attempt] if attempt < len(self.restart_delays) else self.restart_interval
            attempt += 1
