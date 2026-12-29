import asyncio
from contextlib import closing
import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import os
import signal
import subprocess
import tempfile
import sys
import threading
import time
import uuid
import weakref

import psutil

ESCAPE_SCAN_SECONDS = 1.0
SHELL_CHILD_GRACE_SECONDS = 0.5
_ORDER_SLACK = .05
_MSG_NEW_PROCESS = 6
_MSG_EXIT_PROCESSES = (7, 8)


def _same_start(actual, expected):
    return actual is not None and expected is not None and abs(actual - expected) <= .2


def _created_at(pid):
    try:
        return psutil.Process(pid).create_time()
    except (psutil.Error, OSError, ValueError):
        return None


def _process_name(pid):
    try:
        return psutil.Process(pid).name() or str(pid)
    except (psutil.Error, OSError, ValueError):
        return str(pid)


def split_denied(processes, refused):
    counted, denied = [], []
    for pid, (_, created) in processes.items():
        (denied if _same_start(refused.get(pid), created) else counted).append(pid)
    return counted, denied


def _number_reused(record, owner, child_created):
    if owner is None:
        return False
    if record[0] is None:
        return record[1] is not None
    return not _same_start(owner, record[0]) and owner <= child_created + _ORDER_SLACK


class _ProcessEntry(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", wintypes.LONG), ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260)]


def _snapshot_entries(kernel, flags, entry_type, first, next_entry):
    snapshot = kernel.CreateToolhelp32Snapshot(flags, 0)
    if snapshot == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        entry = entry_type()
        entry.dwSize = ctypes.sizeof(entry)
        available = first(snapshot, ctypes.byref(entry))
        while available:
            yield entry
            available = next_entry(snapshot, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(snapshot)


def parent_pids():
    if os.name != "nt":
        return {proc.pid: proc.info["ppid"] for proc in psutil.process_iter(["ppid"])}
    k = _job_kernel32()
    with closing(_snapshot_entries(k, 2, _ProcessEntry, k.Process32FirstW, k.Process32NextW)) as entries:
        return {entry.th32ProcessID: entry.th32ParentProcessID for entry in entries}


_process_table_lock = threading.Lock()


def _process_table(jobs):
    with _process_table_lock:
        parents = parent_pids()
        snapshot_at = time.time()
        children = {}
        for pid, ppid in parents.items():
            children.setdefault(ppid, []).append(pid)
        tracked = set()
        for job in jobs:
            tracked.update(job._member_ids())
            with job._track_lock:
                tracked.update(job._members)
                tracked.update(job._escaped)
        pending = list(tracked)
        while pending:
            for pid in children.get(pending.pop(), ()):
                if pid not in tracked:
                    tracked.add(pid)
                    pending.append(pid)
        rows = []
        for pid in sorted(tracked.intersection(parents)):
            created = _created_at(pid)
            if created is not None and created <= snapshot_at:
                rows.append((pid, parents[pid], created))
    rows.sort(key=lambda row: row[2])
    return rows


class _EscapeTracker:
    def __init__(self):
        self.lock = threading.Lock()
        self.jobs = weakref.WeakValueDictionary()
        self.next_key = 0
        k = _job_kernel32()
        self.kernel = k
        self.port = k.CreateIoCompletionPort(ctypes.c_void_p(-1).value, None, 0, 1) or None
        if self.port:
            threading.Thread(target=self._read_port, name="job-port", daemon=True).start()
        threading.Thread(target=self._scan_loop, name="job-escape-scan", daemon=True).start()

    def register(self, job):
        with self.lock:
            self.next_key += 1
            self.jobs[self.next_key] = job
            return self.next_key

    def unregister(self, key):
        with self.lock:
            self.jobs.pop(key, None)

    def _job(self, key):
        with self.lock:
            return self.jobs.get(key)

    def _read_port(self):
        message, key, value = wintypes.DWORD(), ctypes.c_size_t(), ctypes.c_void_p()
        while self.kernel.GetQueuedCompletionStatus(self.port, ctypes.byref(message), ctypes.byref(key),
                                                    ctypes.byref(value), 0xFFFFFFFF):
            job = self._job(key.value)
            if job is not None:
                job._note_member(message.value, value.value or 0)

    def _scan_loop(self):
        while True:
            time.sleep(ESCAPE_SCAN_SECONDS)
            with self.lock:
                jobs = list(self.jobs.values())
            if not jobs:
                continue
            now = time.time()
            try:
                table = _process_table(jobs)
            except Exception:
                continue
            for job in jobs:
                job._absorb(table, now)


_tracker = None
_tracker_lock = threading.Lock()


def _escape_tracker():
    global _tracker
    with _tracker_lock:
        if _tracker is None:
            _tracker = _EscapeTracker()
        return _tracker


class _BasicLimitInformation(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]


class _IoCounters(ctypes.Structure):
    _fields_ = [(name, ctypes.c_ulonglong) for name in (
        "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
        "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]


class _ExtendedLimitInformation(ctypes.Structure):
    _fields_ = [("BasicLimitInformation", _BasicLimitInformation), ("IoInfo", _IoCounters),
                ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]


class _AssociateCompletionPort(ctypes.Structure):
    _fields_ = [("CompletionKey", ctypes.c_void_p), ("CompletionPort", wintypes.HANDLE)]


class _JobAccountingInformation(ctypes.Structure):
    _fields_ = [("TotalUserTime", ctypes.c_longlong), ("TotalKernelTime", ctypes.c_longlong),
                ("ThisPeriodTotalUserTime", ctypes.c_longlong), ("ThisPeriodTotalKernelTime", ctypes.c_longlong),
                ("TotalPageFaultCount", wintypes.DWORD), ("TotalProcesses", wintypes.DWORD),
                ("ActiveProcesses", wintypes.DWORD), ("TotalTerminatedProcesses", wintypes.DWORD)]


_process_list_types = {}
_process_list_lock = threading.Lock()


def _process_list_type(room):
    with _process_list_lock:
        cls = _process_list_types.get(room)
        if cls is None:
            class ProcessList(ctypes.Structure):
                _fields_ = [("Assigned", wintypes.DWORD), ("Listed", wintypes.DWORD), ("Ids", ctypes.c_size_t * room)]
            cls = _process_list_types[room] = ProcessList
        return cls


_job_kernel = None
_job_kernel_lock = threading.Lock()


def _job_kernel32():
    global _job_kernel
    with _job_kernel_lock:
        if _job_kernel is None:
            k = ctypes.WinDLL("kernel32", use_last_error=True)
            k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
            k.CreateJobObjectW.restype = wintypes.HANDLE
            k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
            k.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p]
            k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
            k.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
            k.CloseHandle.argtypes = [wintypes.HANDLE]
            k.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
            k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
            k.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry)]
            k.Process32FirstW.restype = wintypes.BOOL
            k.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry)]
            k.Process32NextW.restype = wintypes.BOOL
            k.CreateIoCompletionPort.argtypes = [wintypes.HANDLE, wintypes.HANDLE, ctypes.c_size_t, wintypes.DWORD]
            k.CreateIoCompletionPort.restype = wintypes.HANDLE
            k.GetQueuedCompletionStatus.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD),
                                                    ctypes.POINTER(ctypes.c_size_t), ctypes.POINTER(ctypes.c_void_p),
                                                    wintypes.DWORD]
            k.GetQueuedCompletionStatus.restype = wintypes.BOOL
            k.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
            k.GetExitCodeProcess.restype = wintypes.BOOL
            _job_kernel = k
        return _job_kernel


class WindowsJob:
    def __init__(self, *, kill_on_close=True, track_escapes=True):
        if os.name != "nt":
            raise RuntimeError("Verified process scope is supported only on Windows")
        self.kernel = _job_kernel32()
        self.scope_id = uuid.uuid4().hex
        self.process = None
        self.identity = None
        self.assigned = False
        self.closed = False
        self.final_evidence = None
        self._kill_on_close = kill_on_close
        self._lock = threading.Lock()
        self._started = time.time()
        self._members = {}
        self._escaped = {}
        self._denied = {}
        self._track_lock = threading.Lock()
        self._track_key = None
        self._exit_listener = None
        k = self.kernel
        self.handle = k.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        if kill_on_close:
            info = _ExtendedLimitInformation()
            info.BasicLimitInformation.LimitFlags = 0x2000
            if not k.SetInformationJobObject(self.handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
                error = ctypes.WinError(ctypes.get_last_error())
                self.close()
                raise error
        if track_escapes:
            self._track_escapes()

    def _track_escapes(self):
        try:
            tracker = _escape_tracker()
        except Exception:
            return
        self._track_key = tracker.register(self)
        if tracker.port:
            port = _AssociateCompletionPort(self._track_key, tracker.port)
            self.kernel.SetInformationJobObject(self.handle, 7, ctypes.byref(port), ctypes.sizeof(port))

    def listen_for_exit(self, callback):
        listener = (asyncio.get_running_loop(), callback) if callback else None
        with self._track_lock:
            self._exit_listener = listener

    def _note_member(self, message, pid):
        if message == _MSG_NEW_PROCESS:
            created = _created_at(pid)
            with self._track_lock:
                self._members[pid] = [created, None if created is not None else time.time()]
        elif message in _MSG_EXIT_PROCESSES:
            with self._track_lock:
                record = self._members.get(pid)
                if record is not None and record[1] is None:
                    record[1] = time.time()
                listener = self._exit_listener
            if listener:
                loop, callback = listener
                try:
                    loop.call_soon_threadsafe(callback)
                except RuntimeError:
                    pass

    def _absorb(self, table, now):
        if self.closed:
            return
        inside = set(self._member_ids())
        found = {pid: created for pid, _, created in table}
        with self._track_lock:
            for pid in inside:
                record = self._members.get(pid)
                if pid in found and (record is None or record[0] is None or not _same_start(record[0], found[pid])):
                    self._members[pid] = [found[pid], None]
            for pid, record in self._members.items():
                if record[1] is None and record[0] is not None and record[0] < now and pid not in inside:
                    record[1] = now
            for pid, record in self._escaped.items():
                if record[1] is None and record[0] < now and not _same_start(_created_at(pid), record[0]):
                    record[1] = now
            for pid, ppid, created in table:
                if pid in inside or created < self._started - 1:
                    continue
                current = self._escaped.get(pid)
                if current is not None and _same_start(current[0], created):
                    continue
                member = self._members.get(pid)
                if member is not None and _same_start(member[0], created):
                    continue
                candidates = [
                    record for record in (self._members.get(ppid), self._escaped.get(ppid))
                    if record is not None
                    and (record[0] is None or created + _ORDER_SLACK >= record[0])
                    and (record[1] is None or created <= record[1] + _ORDER_SLACK)
                ]
                if not candidates:
                    continue
                owner = _created_at(ppid)
                if all(_number_reused(record, owner, created) for record in candidates):
                    continue
                if _same_start(_created_at(pid), created):
                    self._escaped[pid] = [created, None]

    def _scan_escapes(self):
        if self.closed or self._track_key is None:
            return
        now = time.time()
        try:
            table = _process_table([self])
        except Exception:
            return
        self._absorb(table, now)

    def _alive_escape_entries(self):
        with self._track_lock:
            records = [(pid, record[0]) for pid, record in self._escaped.items() if record[1] is None]
        alive = {}
        for pid, created in records:
            try:
                proc = psutil.Process(pid)
                actual = proc.create_time()
            except (psutil.Error, OSError, ValueError):
                proc, actual = None, None
            if _same_start(actual, created):
                alive[pid] = (proc, actual)
                continue
            with self._track_lock:
                record = self._escaped.get(pid)
                if record is not None and record[0] == created and record[1] is None:
                    record[1] = time.time()
        return alive

    def _kill_escapes(self):
        with self._track_lock:
            records = [(pid, record[0]) for pid, record in self._escaped.items() if record[1] is None]
        for pid, created in records:
            try:
                process = psutil.Process(pid)
                if _same_start(process.create_time(), created):
                    process.kill()
            except psutil.AccessDenied:
                with self._track_lock:
                    self._denied[pid] = created
            except (psutil.Error, OSError):
                pass

    def _escape_split(self):
        return split_denied(self._alive_escape_entries(), self._denied)

    def counted_processes(self):
        ids = self._member_ids()
        counted, _ = self._escape_split()
        return [dict(name=_process_name(pid), pid=pid) for pid in dict.fromkeys(ids + counted)]

    def launch(self, command, *, cwd, env, stdin, stdout, stderr, on_assigned=None):
        if self.process is not None:
            raise RuntimeError("A Job scope can launch only once")
        proc = subprocess.Popen(command, cwd=cwd, env=env, stdin=stdin, stdout=stdout, stderr=stderr,
                                shell=False, creationflags=subprocess.CREATE_NO_WINDOW | 0x4)
        self.process = proc
        try:
            if not self.kernel.AssignProcessToJobObject(self.handle, int(proc._handle)):
                raise ctypes.WinError(ctypes.get_last_error())
            child = psutil.Process(proc.pid)
            self.identity = dict(root_pid=proc.pid, root_created_at=child.create_time(), executable=child.exe(), cwd=str(cwd))
            with self._track_lock:
                self._members[proc.pid] = [self.identity["root_created_at"], None]
            self.assigned = True
            if on_assigned:
                on_assigned(self.evidence())
            self._resume(proc.pid)
            return proc
        except BaseException:
            try:
                if self.assigned:
                    self.terminate()
                else:
                    proc.kill()
                proc.wait(timeout=5)
                if self.assigned:
                    deadline = time.monotonic() + 5
                    while time.monotonic() < deadline:
                        evidence = self.evidence()
                        if evidence["active_processes"] == 0:
                            self.final_evidence = evidence
                            break
                        time.sleep(.02)
            finally:
                self.close()
            raise

    def _resume(self, pid):
        try:
            psutil.Process(pid).resume()
        except psutil.Error as error:
            raise OSError(str(error)) from error

    def evidence(self):
        info = _JobAccountingInformation()
        with self._lock:
            if self.closed or not self.assigned:
                raise RuntimeError("Job lifetime evidence unavailable")
            if not self.kernel.QueryInformationJobObject(self.handle, 1, ctypes.byref(info), ctypes.sizeof(info), None):
                raise ctypes.WinError(ctypes.get_last_error())
        exit_code = wintypes.DWORD()
        exit_requested = bool(self.kernel.GetExitCodeProcess(int(self.process._handle), ctypes.byref(exit_code)) and exit_code.value != 259)
        counted, denied = self._escape_split()
        evidence = dict(kind="windows_job_v1", scope_id=self.scope_id, assigned_before_resume=True,
                        active_processes=info.ActiveProcesses + len(counted),
                        root_ended=self.process.poll() is not None,
                        exit_requested=exit_requested, **self.identity)
        if denied:
            evidence["denied_processes"] = [dict(name=_process_name(pid), pid=pid) for pid in denied]
        return evidence

    def process_snapshot(self):
        ids = self._member_ids()
        if self.closed:
            return ids, {}
        escapes = self._alive_escape_entries()
        return ids + [pid for pid in escapes if pid not in ids], escapes

    def process_ids(self):
        return self.process_snapshot()[0]

    def _member_ids(self):
        room = 256
        while True:
            info = _process_list_type(room)()
            with self._lock:
                if self.closed:
                    return []
                ok = self.kernel.QueryInformationJobObject(self.handle, 3, ctypes.byref(info), ctypes.sizeof(info), None)
            if info.Assigned <= room:
                return list(info.Ids[:info.Listed]) if ok else []
            room = info.Assigned

    def terminate(self):
        self._scan_escapes()
        with self._lock:
            if self.closed:
                closed = True
            elif not self.kernel.TerminateJobObject(self.handle, 1):
                raise ctypes.WinError(ctypes.get_last_error())
            else:
                closed = False
        self._kill_escapes()
        if closed:
            raise RuntimeError("Job is closed")

    def close(self):
        self.listen_for_exit(None)
        if not self.closed and self.assigned and self._kill_on_close:
            self._scan_escapes()
            self._kill_escapes()
        with self._lock:
            if not self.closed:
                self.kernel.CloseHandle(self.handle)
                self.closed = True
        if self._track_key is not None and _tracker is not None:
            _tracker.unregister(self._track_key)


def _decode_output(data, binary):
    if binary:
        return data
    text = data if isinstance(data, str) else data.decode("utf-8", errors="replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def run_command(command, *, cwd=None, env=None, input=None, timeout=None,
                binary=False, kill_on_close=True, detached_output=False):
    work_dir = str(cwd) if cwd is not None else None
    stdin = subprocess.PIPE if input is not None else subprocess.DEVNULL
    payload = input.encode("utf-8") if isinstance(input, str) else input
    job = (WindowsJob() if kill_on_close else WindowsJob(kill_on_close=False)) if sys.platform == "win32" else None
    files = []
    try:
        if detached_output:
            files.extend(tempfile.TemporaryFile() for _ in range(2))
        output, errors = files or (subprocess.PIPE, subprocess.PIPE)
        if job:
            process = job.launch(command, cwd=work_dir, env=env, stdin=stdin,
                                 stdout=output, stderr=errors)
        else:
            process = subprocess.Popen(
                command, cwd=work_dir, env=env, stdin=stdin,
                stdout=output, stderr=errors, start_new_session=True,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            )
        try:
            if payload is None:
                stdout, stderr = process.communicate(timeout=timeout)
            else:
                stdout, stderr = process.communicate(input=payload, timeout=timeout)
        except subprocess.TimeoutExpired:
            if job:
                job.terminate()
            elif hasattr(os, "killpg"):
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            else:
                process.kill()
            try:
                process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                for stream in (process.stdin, process.stdout, process.stderr):
                    if stream is not None:
                        try:
                            stream.close()
                        except OSError:
                            pass
                try:
                    process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    pass
            raise
        if files:
            for stream in files:
                stream.seek(0)
            stdout, stderr = (stream.read() for stream in files)
        return subprocess.CompletedProcess(
            command, process.returncode, _decode_output(stdout, binary), _decode_output(stderr, binary))
    finally:
        if job:
            job.close()
        for stream in files:
            stream.close()


def _is_batch_wrapper(info):
    if info["name"].lower() != "cmd.exe":
        return False
    return any(part.lower().endswith((".bat", ".cmd")) for part in info["cmdline"])


def _expand_root_pids(root_pid, info_by_pid):
    roots = {root_pid}
    root_info = info_by_pid.get(root_pid)
    if root_info is not None and _is_batch_wrapper(root_info):
        for pid, info in info_by_pid.items():
            if info["ppid"] == root_pid and info["name"].lower() != "conhost.exe":
                roots.add(pid)
    changed = True
    while changed:
        changed = False
        for pid, info in info_by_pid.items():
            if pid in roots:
                continue
            parent = info_by_pid.get(info["ppid"])
            if (info["ppid"] in roots and parent is not None
                    and info["cmdline"] and info["cmdline"] == parent["cmdline"]):
                roots.add(pid)
                changed = True
    return roots


SHELL_NAMES = frozenset(("cmd", "powershell", "pwsh", "bash", "sh", "zsh", "dash", "fish", "nu"))


def _is_shell(info):
    name = info["name"].lower()
    return (name[:-4] if name.endswith(".exe") else name) in SHELL_NAMES


def _shell_launchers(roots, info_by_pid):
    launchers = set()
    for info in info_by_pid.values():
        parent = info_by_pid.get(info["ppid"])
        if (parent is not None and parent["pid"] not in roots and parent["ppid"] in roots
                and _is_shell(info) and info["name"].lower() == parent["name"].lower()
                and info["cmdline"] != parent["cmdline"]
                and info["cmdline"][1:] and info["cmdline"][1:] == parent["cmdline"][1:]):
            launchers.add(parent["pid"])
    return launchers


def _job_processes(job, root_pid):
    if job is None or getattr(job, "closed", False) or not hasattr(job, "process_ids"):
        return {}, []
    if root_pid is None and getattr(job, "process", None) is not None:
        root_pid = getattr(job.process, "pid", None)
    escape_hints = {}
    try:
        if hasattr(job, "process_snapshot"):
            pids, escape_hints = job.process_snapshot()
        else:
            pids = list(job.process_ids())
    except Exception:
        return {}, []
    try:
        parents = parent_pids()
    except Exception:
        parents = {}
    info_by_pid = {}
    for pid in pids:
        try:
            hint = escape_hints.get(pid)
            if hint is not None:
                proc, created = hint
            else:
                proc = psutil.Process(pid)
                created = None
            name = proc.name() or str(pid)
            ppid = parents.get(pid)
            try:
                cmdline = [str(part) for part in proc.cmdline() if part]
            except Exception:
                cmdline = []
            if hint is None:
                try:
                    created = proc.create_time()
                except Exception:
                    created = None
            info_by_pid[pid] = dict(pid=pid, ppid=ppid, name=name, cmdline=cmdline, created=created,
                                    outside_job=hint is not None)
        except psutil.NoSuchProcess:
            continue
        except Exception:
            info_by_pid[pid] = dict(pid=pid, ppid=None, name=str(pid), cmdline=[], created=None, outside_job=False)
    roots = _expand_root_pids(root_pid, info_by_pid) if root_pid is not None else set()
    launchers = _shell_launchers(roots, info_by_pid)
    roots |= launchers
    items = []
    for pid in pids:
        info = info_by_pid.get(pid)
        if info is None or pid in roots or info["name"].lower() == "conhost.exe":
            continue
        parent = info_by_pid.get(info["ppid"])
        if parent is not None and parent["pid"] not in roots and info["cmdline"] and info["cmdline"] == parent["cmdline"]:
            continue
        items.append(info)
    return dict(info_by_pid=info_by_pid, roots=roots, launchers=launchers), items


def _item(info, *, pending_shell=False):
    item = {"name": info["name"], "command": " ".join(info["cmdline"]) if info["cmdline"] else info["name"]}
    if pending_shell:
        item["pending_shell"] = True
    return item


def _wait_detail(info, chain, roots, pending_shell):
    created = info["created"]
    return dict(pid=info["pid"], ppid=info["ppid"], name=info["name"],
                created_at=None if created is None else datetime.fromtimestamp(created, timezone.utc).isoformat(
                    timespec="milliseconds"),
                outside_job=info["outside_job"], pending_shell=pending_shell, from_cli=chain[-1]["ppid"] in roots,
                ancestors=[f"{entry['name']}:{entry['pid']}" for entry in chain[1:]])


def scope_processes(job):
    if not hasattr(job, "counted_processes") or job.closed:
        return []
    try:
        return job.counted_processes()
    except Exception:
        return []


def remaining_processes(job, root_pid=None):
    return [_item(info) for info in _job_processes(job, root_pid)[1]]


def _started_at(info, scope):
    return (scope["info_by_pid"][info["ppid"]] if info["ppid"] in scope["launchers"] else info)["created"]


def _within(created, since, until):
    return created is not None and created >= since and (until is None or created <= until)


def background_snapshot(job, root_pid=None, since=None, until=None):
    if since is None:
        return [], False
    scope, items = _job_processes(job, root_pid)
    if not items:
        return [], False
    info_by_pid, roots = scope["info_by_pid"], scope["roots"]
    child_parents = {entry["ppid"] for entry in items}
    now = time.time()
    shell_starts = [created for info in items if info["ppid"] in roots and _is_shell(info)
                    and _within(created := _started_at(info, scope), since, until)]
    found = []
    for info in items:
        pending_shell = False
        if info["ppid"] in roots and _is_shell(info) and info["pid"] not in child_parents:
            if info["created"] is None or now - info["created"] >= SHELL_CHILD_GRACE_SECONDS:
                continue
            pending_shell = True
        chain, current = [info], info
        while current["ppid"] not in roots:
            parent = info_by_pid.get(current["ppid"])
            if parent is None or parent in chain:
                break
            chain.append(parent)
            current = parent
        head = chain[-1]
        created = _started_at(head, scope)
        parent_gone = head["ppid"] not in roots and head["ppid"] not in info_by_pid
        if not (_within(created, since, until)
                or parent_gone and shell_starts and _within(created, min(shell_starts), None)):
            continue
        if head["ppid"] in roots and not any(_is_shell(entry) for entry in chain):
            continue
        found.append(dict(_item(info, pending_shell=pending_shell),
                          detail=_wait_detail(info, chain, roots, pending_shell)))
    return found, any(_is_shell(info) for info in items)


def background_processes(job, root_pid=None, since=None, until=None):
    return background_snapshot(job, root_pid, since, until)[0]

