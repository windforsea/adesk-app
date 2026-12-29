from __future__ import annotations

import asyncio
import os
import subprocess
import threading
import time
import uuid
import weakref

import psutil

from .winjob import ESCAPE_SCAN_SECONDS, _created_at, _process_name, _same_start, parent_pids, split_denied

KIND = "posix_session_v1"
KILL_ROUNDS = 5
KILL_ROUND_SECONDS = 0.01
RECLAIM_SECONDS = 2.0


def host_identity():
    pid = os.getpid()
    return dict(host_pid=pid, host_created_at=_created_at(pid))


def _alive(pid):
    try:
        process = psutil.Process(pid)
        if process.status() == psutil.STATUS_ZOMBIE:
            return None
        return process, process.create_time()
    except (psutil.Error, OSError, ValueError):
        return None


def _session_of(pid):
    try:
        return os.getsid(pid)
    except OSError:
        return None


def session_members(root_pid, root_created_at):
    leader = _created_at(root_pid)
    if leader is not None and not _same_start(leader, root_created_at):
        return {}
    found = {}
    for pid in psutil.pids():
        if _session_of(pid) == root_pid:
            alive = _alive(pid)
            if alive is not None:
                found[pid] = alive
    return found


def _descendants(known):
    children = {}
    for pid, parent in parent_pids().items():
        children.setdefault(parent, []).append(pid)
    found, pending = {}, list(known.items())
    while pending:
        parent, (_, started) = pending.pop()
        for pid in children.get(parent, ()):
            if pid in known or pid in found:
                continue
            alive = _alive(pid)
            if alive is None or alive[1] < started - .2:
                continue
            found[pid] = alive
            pending.append((pid, alive))
    return found


def _kill(process, created_at):
    try:
        if _same_start(process.create_time(), created_at):
            process.kill()
    except psutil.AccessDenied:
        return False
    except (psutil.Error, OSError):
        pass
    return True


def reclaim_abandoned(owner):
    evidence = owner.get("scope_evidence") or {}
    record = evidence if evidence.get("host_pid") else owner
    host, host_started = record.get("host_pid"), record.get("host_created_at")
    root, root_started = owner.get("pid"), owner.get("created_at")
    if not host or not root or not host_started or not root_started or _same_start(_created_at(host), host_started):
        return False
    deadline = time.monotonic() + RECLAIM_SECONDS
    refused = set()
    while time.monotonic() < deadline:
        members = session_members(root, root_started)
        targets = {pid: found for pid, found in {**members, **_descendants(members)}.items() if pid not in refused}
        if not targets:
            return not refused
        refused.update(pid for pid, found in targets.items() if not _kill(*found))
        time.sleep(KILL_ROUND_SECONDS)
    return False


class _Tracker:
    def __init__(self):
        self.scopes = weakref.WeakSet()
        self.lock = threading.Lock()
        threading.Thread(target=self._scan_loop, name="posix-scope-scan", daemon=True).start()

    def register(self, scope):
        with self.lock:
            self.scopes.add(scope)

    def unregister(self, scope):
        with self.lock:
            self.scopes.discard(scope)

    def _scan_loop(self):
        while True:
            time.sleep(ESCAPE_SCAN_SECONDS)
            with self.lock:
                scopes = list(self.scopes)
            for scope in scopes:
                try:
                    scope.scan()
                except Exception:
                    continue
            del scopes


_tracker = None
_tracker_lock = threading.Lock()


def _scope_tracker():
    global _tracker
    with _tracker_lock:
        if _tracker is None:
            _tracker = _Tracker()
        return _tracker


class PosixScope:
    def __init__(self, *, kill_on_close=True, track_escapes=True):
        self.scope_id = uuid.uuid4().hex
        self.process = None
        self.identity = None
        self.assigned = False
        self.closed = False
        self.final_evidence = None
        self._kill_on_close = kill_on_close
        self._track_escapes = track_escapes
        self._session_over = False
        self._escaped = {}
        self._denied = {}
        self._seen = set()
        self._exit_listener = None
        self._lock = threading.RLock()
        if track_escapes:
            _scope_tracker().register(self)

    def listen_for_exit(self, callback):
        listener = (asyncio.get_running_loop(), callback) if callback else None
        with self._lock:
            self._exit_listener = listener

    def _session(self):
        if not self.assigned or self._session_over:
            return {}
        root, started = self.identity["root_pid"], self.identity["root_created_at"]
        found = session_members(root, started)
        if not found and self.process.poll() is not None:
            found = session_members(root, started)
            self._session_over = not found
        return found

    def _escapes(self):
        with self._lock:
            records = list(self._escaped.items())
        found = {}
        for pid, created_at in records:
            alive = _alive(pid)
            if alive is not None and _same_start(alive[1], created_at):
                found[pid] = alive
                continue
            with self._lock:
                if self._escaped.get(pid) == created_at:
                    del self._escaped[pid]
        return found

    def _track(self):
        session = self._session()
        escapes = {pid: found for pid, found in self._escapes().items() if pid not in session}
        if self._track_escapes and (session or escapes):
            known = {**session, **escapes}
            for pid, found in _descendants(known).items():
                if _session_of(pid) != self.identity["root_pid"]:
                    escapes[pid] = found
                    with self._lock:
                        self._escaped[pid] = found[1]
                else:
                    session[pid] = found
        return session, escapes

    def scan(self):
        if self.closed or not self.assigned:
            return
        session, escapes = self._track()
        alive = {(pid, found[1]) for pid, found in {**session, **escapes}.items()}
        with self._lock:
            ended, self._seen = self._seen - alive, alive
            listener = self._exit_listener
        if ended and listener:
            loop, callback = listener
            try:
                loop.call_soon_threadsafe(callback)
            except RuntimeError:
                pass

    def _live(self):
        session = self._session()
        return {**session, **self._escapes()}

    def launch(self, command, *, cwd, env, stdin, stdout, stderr, on_assigned=None):
        if self.process is not None:
            raise RuntimeError("A process scope can launch only once")
        process = subprocess.Popen(command, cwd=cwd, env=env, stdin=stdin, stdout=stdout, stderr=stderr,
                                   shell=False, start_new_session=True)
        self.process = process
        try:
            root = psutil.Process(process.pid)
            try:
                executable = root.exe()
            except (psutil.Error, OSError):
                executable = ""
            self.identity = dict(root_pid=process.pid, root_created_at=root.create_time(),
                                 executable=executable or str(command[0]), cwd=str(cwd))
            self.assigned = True
            if on_assigned:
                on_assigned(self.evidence())
            return process
        except BaseException:
            try:
                if self.assigned:
                    self.terminate()
                else:
                    process.kill()
                process.wait(timeout=5)
                if self.assigned:
                    self.final_evidence = self.evidence()
            finally:
                self.close()
            raise

    def evidence(self):
        if self.closed or not self.assigned:
            raise RuntimeError("Process scope evidence unavailable")
        root_ended = self.process.poll() is not None
        counted, denied = split_denied(self._live(), self._denied)
        found = dict(kind=KIND, scope_id=self.scope_id, assigned_before_resume=True, active_processes=len(counted),
                     root_ended=root_ended, exit_requested=root_ended, **self.identity, **host_identity())
        if denied:
            found["denied_processes"] = [dict(name=_process_name(pid), pid=pid) for pid in denied]
        return found

    def process_snapshot(self):
        if self.closed:
            return [], {}
        session, escapes = self._session(), self._escapes()
        escapes = {pid: found for pid, found in escapes.items() if pid not in session}
        return [*session, *escapes], escapes

    def process_ids(self):
        return self.process_snapshot()[0]

    def counted_processes(self):
        counted, _ = split_denied(self._live(), self._denied)
        return [dict(name=_process_name(pid), pid=pid) for pid in counted]

    def _kill_all(self):
        for _ in range(KILL_ROUNDS):
            session, escapes = self._track()
            found = {**session, **escapes}
            counted, _ = split_denied(found, self._denied)
            if not counted:
                return
            for pid in counted:
                process, created_at = found[pid]
                if not _kill(process, created_at):
                    self._denied[pid] = created_at
            time.sleep(KILL_ROUND_SECONDS)

    def terminate(self):
        if self.closed:
            raise RuntimeError("Process scope is closed")
        if self.assigned:
            self._kill_all()

    def close(self):
        self.listen_for_exit(None)
        if not self.closed and self.assigned and self._kill_on_close:
            self._kill_all()
        self.closed = True
        if self._track_escapes:
            _scope_tracker().unregister(self)
