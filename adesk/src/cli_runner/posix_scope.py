from __future__ import annotations

import asyncio
import os
import subprocess
import threading
import time
import uuid
import weakref

import psutil

from . import winjob
from .process import ENDED_STATUSES, process_start_id, same_process_identity
from .winjob import ESCAPE_SCAN_SECONDS, _created_at, _process_name

KIND = "posix_session_v1"
SCOPE_ENV = "ADESK_SCOPE"
KILL_ROUNDS = 5
KILL_ROUND_SECONDS = 0.01
RECLAIM_SECONDS = 2.0


def host_identity():
    pid = os.getpid()
    identity = dict(host_pid=pid, host_created_at=_created_at(pid))
    start_id = process_start_id(pid)
    if start_id:
        identity["host_start_id"] = start_id
    return identity


def _process_stamp(pid):
    created_at = _created_at(pid)
    if created_at is None:
        return None
    return created_at, process_start_id(pid)


def _same_entry(entry, expected):
    if entry is None or expected is None:
        return False
    actual_created, actual_start_id = entry[-2], entry[-1]
    return same_process_identity(actual_created, expected[0],
                                 actual_start_id=actual_start_id, expected_start_id=expected[1])


def _split_denied(processes, refused):
    counted, denied = [], []
    for pid, found in processes.items():
        (denied if _same_entry(found, refused.get(pid)) else counted).append(pid)
    return counted, denied


def _marker_key(pid, found):
    return (pid, found[2] or found[1])


def _alive(pid):
    try:
        process = psutil.Process(pid)
        if process.status() in ENDED_STATUSES:
            return None
        return process, process.create_time(), process_start_id(pid)
    except (psutil.Error, OSError, ValueError):
        return None


def _session_of(pid):
    try:
        return os.getsid(pid)
    except OSError:
        return None


def _current_uid():
    geteuid = getattr(os, "geteuid", None)
    return geteuid() if callable(geteuid) else None


def _same_user(process, uid):
    if uid is None:
        return False
    try:
        return process.uids().effective == uid
    except (psutil.Error, OSError, AttributeError):
        return False


def _protected_pids(table=None):
    self_pid = os.getpid()
    if table is None:
        parents = winjob.parent_pids()
    elif callable(table):
        parents, _ = table()
    else:
        parents, _ = table
    children = {}
    for pid, parent in parents.items():
        children.setdefault(parent, []).append(pid)
    protected = {self_pid}
    pending = [self_pid]
    while pending:
        for pid in children.get(pending.pop(), ()):
            if pid not in protected:
                protected.add(pid)
                pending.append(pid)
    return protected


def scoped_members(scope_id, *, exclude=None):
    if not isinstance(scope_id, str) or not scope_id:
        return {}
    uid = _current_uid()
    if uid is None:
        return {}
    self_pid = os.getpid()
    protected = _protected_pids() if exclude is None else exclude
    found = {}
    for pid in psutil.pids():
        if pid == self_pid or pid in protected:
            continue
        alive = _alive(pid)
        if alive is None:
            continue
        process = alive[0]
        if not _same_user(process, uid):
            continue
        try:
            value = process.environ().get(SCOPE_ENV)
        except (psutil.Error, OSError):
            continue
        if value == scope_id:
            found[pid] = alive
    return found


def session_members(root_pid, root_created_at, root_start_id=None, *, check_leader=True):
    if check_leader:
        leader = _process_stamp(root_pid)
        if leader is not None and not _same_entry(leader, (root_created_at, root_start_id)):
            return {}
    found = {}
    for pid in psutil.pids():
        if _session_of(pid) == root_pid:
            alive = _alive(pid)
            if alive is not None:
                found[pid] = alive
    return found


def _lazy_table():
    cached = []

    def read():
        if not cached:
            cached.append((winjob.parent_pids(), time.time()))
        return cached[0]

    return read


def _descendants(known, table=None):
    if table is None:
        parents, snapshot_at = winjob.parent_pids(), time.time()
    elif callable(table):
        parents, snapshot_at = table()
    else:
        parents, snapshot_at = table
    children = {}
    for pid, parent in parents.items():
        children.setdefault(parent, []).append(pid)
    found, pending = {}, list(known.items())
    while pending:
        parent, info = pending.pop()
        started = info[1]
        for pid in children.get(parent, ()):
            if pid in known or pid in found:
                continue
            alive = _alive(pid)
            if alive is None or alive[1] < started - .2 or alive[1] > snapshot_at:
                continue
            found[pid] = alive
            pending.append((pid, alive))
    return found


def _kill(process, created_at, start_id=None):
    try:
        actual_start_id = process_start_id(process.pid) if start_id else None
        actual_created_at = None if start_id else process.create_time()
        if same_process_identity(actual_created_at, created_at,
                                 actual_start_id=actual_start_id, expected_start_id=start_id):
            process.kill()
    except psutil.AccessDenied:
        return False
    except (psutil.Error, OSError):
        pass
    return True


def reclaim_abandoned(owner):
    evidence = owner.get("scope_evidence") or {}
    if evidence.get("kind") and evidence.get("kind") != KIND:
        return None
    record = evidence if evidence.get("host_pid") else owner
    host, host_started = record.get("host_pid"), record.get("host_created_at")
    host_start_id = record.get("host_start_id")
    root, root_started = owner.get("pid"), owner.get("created_at")
    root_start_id = owner.get("start_id") or evidence.get("root_start_id")
    scope_id = owner.get("scope_id") or evidence.get("scope_id")
    if not host or not root or not host_started or not root_started:
        return None
    host_stamp = _process_stamp(host)
    if host_stamp is not None and (
        _same_entry(host_stamp, (host_started, host_start_id))
        or (not host_start_id and bool(host_stamp[1]))
    ):
        return False
    root_stamp = _process_stamp(root)
    root_mismatch_legacy = (
        not root_start_id
        and root_stamp is not None
        and bool(root_stamp[1])
        and not _same_entry(root_stamp, (root_started, root_start_id))
    )
    deadline = time.monotonic() + RECLAIM_SECONDS
    refused = set()
    while time.monotonic() < deadline:
        table = (winjob.parent_pids(), time.time())
        protected = _protected_pids(table)
        members = session_members(root, root_started, root_start_id)
        scoped = scoped_members(scope_id, exclude=protected)
        known = {pid: found for pid, found in {**members, **scoped}.items() if pid not in protected}
        descendants = _descendants(known, table) if known else {}
        targets = {
            pid: found for pid, found in {**known, **descendants}.items()
            if pid not in refused and pid not in protected
        }
        if not targets:
            if root_mismatch_legacy:
                return False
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

    def _scan_step(self, scopes):
        table = _lazy_table()
        for scope in scopes:
            try:
                scope.scan(table)
            except Exception:
                continue

    def _scan_loop(self):
        while True:
            time.sleep(ESCAPE_SCAN_SECONDS)
            with self.lock:
                scopes = list(self.scopes)
            self._scan_step(scopes)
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
        root = self.identity["root_pid"]
        started = self.identity["root_created_at"]
        start_id = self.identity.get("root_start_id")
        check_leader = self.process.poll() is not None
        found = session_members(root, started, start_id, check_leader=check_leader)
        if not found and check_leader:
            found = session_members(root, started, start_id, check_leader=True)
            self._session_over = not found
        return found

    def _escapes(self):
        with self._lock:
            records = list(self._escaped.items())
        found = {}
        for pid, expected in records:
            alive = _alive(pid)
            if alive is not None and _same_entry(alive, expected):
                found[pid] = alive
                continue
            with self._lock:
                if self._escaped.get(pid) == expected:
                    del self._escaped[pid]
        return found

    def _track(self, table=None):
        session = self._session()
        escapes = {pid: found for pid, found in self._escapes().items() if pid not in session}
        if self._track_escapes and (session or escapes):
            known = {**session, **escapes}
            for pid, found in _descendants(known, table).items():
                if _session_of(pid) != self.identity["root_pid"]:
                    escapes[pid] = found
                    with self._lock:
                        self._escaped[pid] = (found[1], found[2])
                else:
                    session[pid] = found
        return session, escapes

    def scan(self, table=None):
        if self.closed or not self.assigned:
            return
        session, escapes = self._track(table)
        alive = {_marker_key(pid, found) for pid, found in {**session, **escapes}.items()}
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
        session, escapes = self._track()
        return {**session, **escapes}

    def launch(self, command, *, cwd, env, stdin, stdout, stderr, on_assigned=None):
        if self.process is not None:
            raise RuntimeError("A process scope can launch only once")
        launch_env = dict(os.environ if env is None else env)
        launch_env[SCOPE_ENV] = self.scope_id
        process = subprocess.Popen(command, cwd=cwd, env=launch_env, stdin=stdin, stdout=stdout, stderr=stderr,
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
            root_start_id = process_start_id(process.pid)
            if root_start_id:
                self.identity["root_start_id"] = root_start_id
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
        counted, denied = _split_denied(self._live(), self._denied)
        found = dict(kind=KIND, scope_id=self.scope_id, assigned_before_resume=True, active_processes=len(counted),
                     root_ended=root_ended, exit_requested=root_ended, **self.identity, **host_identity())
        if denied:
            found["denied_processes"] = [dict(name=_process_name(pid), pid=pid) for pid in denied]
        return found

    def process_snapshot(self):
        if self.closed:
            return [], {}
        session, escapes = self._track()
        return [*session, *escapes], {pid: (found[0], found[1]) for pid, found in escapes.items()}

    def process_ids(self):
        return self.process_snapshot()[0]

    def counted_processes(self):
        counted, _ = _split_denied(self._live(), self._denied)
        return [dict(name=_process_name(pid), pid=pid) for pid in counted]

    def _kill_all(self):
        for _ in range(KILL_ROUNDS):
            session, escapes = self._track()
            found = {**session, **escapes}
            counted, _ = _split_denied(found, self._denied)
            if not counted:
                return
            for pid in counted:
                process, created_at, start_id = found[pid]
                if not _kill(process, created_at, start_id):
                    self._denied[pid] = (created_at, start_id)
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
