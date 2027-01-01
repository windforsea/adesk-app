import asyncio
from contextlib import asynccontextmanager
import hashlib
import json
import logging
from pathlib import Path
import re
import time

from ..texts import server_text
from . import process as cli_process


def session_valid(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9A-Za-z][0-9A-Za-z_-]{0,127}", value)


def eligible(request):
    return (request.get("chat_session") and request.get("kind", "chat") in ("chat", "mention", "task_relay")
            and request.get("project_root") and request.get("room_id") and request.get("agent_id"))


def connection_key(request, prepared, env, profile):
    _, engine, model, effort, _, _, _, cwd, executable, _ = prepared
    path = Path(executable).resolve()
    stat = path.stat()
    options = [env, profile, request.get("billing"), request.get("account_id"), request.get("permissions"),
               request.get("settings"), (request.get("attachment_dirs") or request.get("attachment_dir"))
               if any(a["kind"] in ("file", "image") for a in request.get("attachments", [])) else None]
    digest = hashlib.sha256(json.dumps(options, sort_keys=True).encode()).digest()
    return (Path(request["project_root"]).resolve(), request["room_id"], request["agent_id"], engine,
            model, effort, cwd, path, stat.st_size, stat.st_mtime_ns, digest)


def transport_alive(transport):
    return transport.alive() and not cli_process.process_ended(transport.process.pid)


class Connection:
    def __init__(self, key, sid, request_id):
        self.key = key
        self.sid = sid
        self.request_id = request_id
        self.holds = set()
        self.idle = None
        self.reset = False
        self.invalid = False
        self.transport = None
        self.sent = False

    @property
    def busy(self):
        return self.request_id is not None


class ConnectionPool:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.entries = []
        self.blocked = {}
        self.stopped = False
        self.timer = None
        self.closing = set()
        self.loop = None
        self.guard = None

    async def _guard_loop(self):
        try:
            await asyncio.Future()
        except asyncio.CancelledError:
            if self.guard is asyncio.current_task():
                self.guard = None
                await self.close()

    def _discard(self, entry):
        entry.invalid = True
        if entry.busy or entry not in self.entries:
            return
        self.entries.remove(entry)
        if not self.entries and self.guard:
            self.guard.cancel()
            self.guard = None
        if entry.transport:
            task = asyncio.create_task(entry.transport.close())
            self.closing.add(task)
            task.add_done_callback(self._closed)

    def _closed(self, task):
        self.closing.discard(task)
        if not task.cancelled() and task.exception():
            logging.getLogger(__name__).error("%s", task.exception())

    def expire(self):
        if self.timer:
            self.timer.cancel()
            self.timer = None
        now = self.clock()
        idle = sorted((e for e in self.entries if e.idle is not None), key=lambda e: e.idle)
        while idle and (len(idle) > 3 or now - idle[0].idle >= 300):
            self._discard(idle.pop(0))
        if idle:
            self.timer = asyncio.get_running_loop().call_later(300 - (now - idle[0].idle), self.expire)

    def reserve(self, root, room, token, *, request_id=None, session_id=None):
        for entry in self.entries:
            if entry.key[:2] != (Path(root).resolve(), room) or entry.invalid or entry.reset:
                continue
            if (request_id and entry.request_id == request_id) or (session_id and entry.sid == session_id):
                entry.holds.add(token)
                entry.idle = None
        self.expire()

    def release(self, token):
        for entry in self.entries:
            if token in entry.holds:
                entry.holds.remove(token)
                if not entry.busy and not entry.holds:
                    entry.idle = self.clock()
        self.expire()

    def discard_session(self, engine, sid, *, reset=False):
        for entry in list(self.entries):
            if entry.key[3] == engine and entry.sid == sid:
                if reset and entry.idle is not None:
                    entry.reset = True
                elif not (reset and entry.holds):
                    self._discard(entry)
        self.expire()

    async def close(self, *, root=None, room=None, engine=None, shutdown=False):
        if shutdown:
            self.stopped = True
            for ready in self.blocked.values():
                ready.set()
        for entry in list(self.entries):
            if ((root is None or entry.key[0] == Path(root).resolve())
                    and (room is None or entry.key[1] == room)
                    and (engine is None or entry.key[3] == engine)):
                self._discard(entry)
        self.expire()
        if self.closing:
            await asyncio.gather(*self.closing)

    def resume_after_shutdown(self):
        self.stopped = False
        for ready in self.blocked.values():
            ready.clear()

    async def block(self, engine):
        self.blocked[engine] = asyncio.Event()
        await self.close(engine=engine)

    def unblock(self, engine):
        ready = self.blocked.pop(engine, None)
        if ready:
            ready.set()

    async def ready(self, engine):
        while engine in self.blocked and not self.stopped:
            await self.blocked[engine].wait()
        self.check(engine)

    def check(self, engine):
        if self.stopped or engine in self.blocked:
            raise RuntimeError(server_text(None, "cli_project_reclaim_pending"))

    def _take(self, key, sid, reset, request_id):
        self.expire()
        for entry in list(self.entries):
            if entry.key[:4] != key[:4] or entry.invalid:
                continue
            if not (reset and entry.reset or sid and entry.sid == sid and not entry.reset):
                continue
            if entry.busy:
                raise RuntimeError(server_text(None, "cli_request_registered", request_id=request_id))
            if entry.key != key or not transport_alive(entry.transport):
                self._discard(entry)
                continue
            entry.request_id = request_id
            entry.idle = None
            entry.sent = False
            return entry
        entry = Connection(key, sid, request_id)
        self.entries.append(entry)
        if not self.guard:
            self.guard = self.loop.create_task(self._guard_loop())
        return entry

    @asynccontextmanager
    async def borrow(self, request, prepared, env, profile):
        self.check(prepared[1])
        loop = asyncio.get_running_loop()
        if not eligible(request) or self.loop and self.loop is not loop:
            yield None
            return
        try:
            key = connection_key(request, prepared, env, profile)
        except (OSError, TypeError, ValueError):
            yield None
            return
        self.loop = loop
        sid = prepared[5] if prepared[4] == "resume" else None
        reset = not sid and request["chat_session"].get("reset")
        entry = self._take(key, sid, reset, prepared[0])
        ok = False
        try:
            if entry.transport and entry.reset:
                try:
                    async with asyncio.timeout(5):
                        new_id = await entry.transport.reset_session(entry.sid)
                        if not session_valid(new_id) or new_id == entry.sid:
                            raise ValueError()
                        entry.sid = new_id
                except Exception:
                    await entry.transport.close()
                    entry.transport = entry.sid = None
                entry.reset = False
            self.check(prepared[1])
            yield entry
            ok = (not entry.invalid and session_valid(entry.sid) and entry.transport
                  and transport_alive(entry.transport) and not request.get("stopped_by_user"))
        except Exception as err:
            if entry.sent:
                err.session_id = entry.sid or prepared[5]
            raise
        finally:
            entry.request_id = None
            if not ok:
                self._discard(entry)
            elif not entry.holds:
                entry.idle = self.clock()
            self.expire()
            if not ok and self.closing:
                await asyncio.gather(*self.closing, return_exceptions=True)
