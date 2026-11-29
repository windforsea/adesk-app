import ctypes
from ctypes import wintypes
import os
import subprocess
import threading
import time
import uuid

import psutil


class WindowsJob:
    def __init__(self):
        if os.name != "nt":
            raise RuntimeError("Verified process scope is supported only on Windows")
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.scope_id = uuid.uuid4().hex
        self.process = None
        self.identity = None
        self.assigned = False
        self.closed = False
        self.final_evidence = None
        self._lock = threading.Lock()
        k = self.kernel
        k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p]
        k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        k.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        k.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k.OpenThread.restype = wintypes.HANDLE
        k.ResumeThread.argtypes = [wintypes.HANDLE]
        k.ResumeThread.restype = wintypes.DWORD
        k.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        k.GetExitCodeProcess.restype = wintypes.BOOL
        self.handle = k.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        class Basic(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]
        class IO(ctypes.Structure):
            _fields_ = [(name, ctypes.c_ulonglong) for name in ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount", "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]
        class Extended(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", Basic), ("IoInfo", IO), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]
        info = Extended()
        info.BasicLimitInformation.LimitFlags = 0x2000
        if not k.SetInformationJobObject(self.handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
            error = ctypes.WinError(ctypes.get_last_error())
            self.close()
            raise error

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
            self.assigned = True
            if on_assigned:
                on_assigned(self.evidence())
            self._resume(proc.pid)
            return proc
        except BaseException:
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
            self.close()
            raise

    def _resume(self, pid):
        class ThreadEntry(ctypes.Structure):
            _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ThreadID", wintypes.DWORD),
                        ("th32OwnerProcessID", wintypes.DWORD), ("tpBasePri", wintypes.LONG),
                        ("tpDeltaPri", wintypes.LONG), ("dwFlags", wintypes.DWORD)]
        k = self.kernel
        k.Thread32First.argtypes = [wintypes.HANDLE, ctypes.POINTER(ThreadEntry)]
        k.Thread32Next.argtypes = [wintypes.HANDLE, ctypes.POINTER(ThreadEntry)]
        snapshot = k.CreateToolhelp32Snapshot(4, 0)
        if snapshot == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            entry = ThreadEntry()
            entry.dwSize = ctypes.sizeof(entry)
            available = k.Thread32First(snapshot, ctypes.byref(entry))
            while available:
                if entry.th32OwnerProcessID == pid:
                    thread = k.OpenThread(2, False, entry.th32ThreadID)
                    if not thread:
                        raise ctypes.WinError(ctypes.get_last_error())
                    try:
                        if k.ResumeThread(thread) == 0xFFFFFFFF:
                            raise ctypes.WinError(ctypes.get_last_error())
                        return
                    finally:
                        k.CloseHandle(thread)
                available = k.Thread32Next(snapshot, ctypes.byref(entry))
            raise RuntimeError("Suspended primary thread not found")
        finally:
            k.CloseHandle(snapshot)

    def evidence(self):
        if self.closed or not self.assigned:
            raise RuntimeError("Job lifetime evidence unavailable")
        class Accounting(ctypes.Structure):
            _fields_ = [("TotalUserTime", ctypes.c_longlong), ("TotalKernelTime", ctypes.c_longlong),
                        ("ThisPeriodTotalUserTime", ctypes.c_longlong), ("ThisPeriodTotalKernelTime", ctypes.c_longlong),
                        ("TotalPageFaultCount", wintypes.DWORD), ("TotalProcesses", wintypes.DWORD),
                        ("ActiveProcesses", wintypes.DWORD), ("TotalTerminatedProcesses", wintypes.DWORD)]
        info = Accounting()
        if not self.kernel.QueryInformationJobObject(self.handle, 1, ctypes.byref(info), ctypes.sizeof(info), None):
            raise ctypes.WinError(ctypes.get_last_error())
        exit_code = wintypes.DWORD()
        exit_requested = bool(self.kernel.GetExitCodeProcess(int(self.process._handle), ctypes.byref(exit_code)) and exit_code.value != 259)
        return dict(kind="windows_job_v1", scope_id=self.scope_id, assigned_before_resume=True,
                    active_processes=info.ActiveProcesses, root_ended=self.process.poll() is not None,
                    exit_requested=exit_requested, **self.identity)

    def process_ids(self):
        class ProcessList(ctypes.Structure):
            _fields_ = [("Assigned", wintypes.DWORD), ("Listed", wintypes.DWORD), ("Ids", ctypes.c_size_t * 256)]
        info = ProcessList()
        with self._lock:
            if self.closed or not self.kernel.QueryInformationJobObject(
                    self.handle, 3, ctypes.byref(info), ctypes.sizeof(info), None):
                return []
        return list(info.Ids[:info.Listed])

    def kill_matching(self, argument, interval=.02):
        def watch():
            while not self.closed:
                for pid in self.process_ids():
                    try:
                        process = psutil.Process(pid)
                        if argument in process.cmdline():
                            process.kill()
                    except psutil.Error:
                        pass
                time.sleep(interval)
        thread = threading.Thread(target=watch, daemon=True, name="job-process-filter")
        thread.start()
        return thread

    def terminate(self):
        if self.closed or not self.kernel.TerminateJobObject(self.handle, 1):
            raise ctypes.WinError(ctypes.get_last_error())

    def close(self):
        with self._lock:
            if not self.closed:
                self.kernel.CloseHandle(self.handle)
                self.closed = True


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


def _job_processes(job, root_pid):
    if job is None or getattr(job, "closed", False) or not hasattr(job, "process_ids"):
        return {}, []
    if root_pid is None and getattr(job, "process", None) is not None:
        root_pid = getattr(job.process, "pid", None)
    try:
        pids = list(job.process_ids())
    except Exception:
        return {}, []
    info_by_pid = {}
    for pid in pids:
        try:
            proc = psutil.Process(pid)
            name = proc.name() or str(pid)
            try:
                ppid = proc.ppid()
            except Exception:
                ppid = None
            try:
                cmdline = [str(part) for part in proc.cmdline() if part]
            except Exception:
                cmdline = []
            try:
                created = proc.create_time()
            except Exception:
                created = None
            info_by_pid[pid] = dict(pid=pid, ppid=ppid, name=name, cmdline=cmdline, created=created)
        except psutil.NoSuchProcess:
            continue
        except Exception:
            info_by_pid[pid] = dict(pid=pid, ppid=None, name=str(pid), cmdline=[], created=None)
    roots = _expand_root_pids(root_pid, info_by_pid) if root_pid is not None else set()
    items = []
    for pid in pids:
        info = info_by_pid.get(pid)
        if info is None or pid in roots or info["name"].lower() == "conhost.exe":
            continue
        parent = info_by_pid.get(info["ppid"])
        if parent is not None and parent["pid"] not in roots and info["cmdline"] and info["cmdline"] == parent["cmdline"]:
            continue
        items.append(info)
    return dict(info_by_pid=info_by_pid, roots=roots), items


def _item(info):
    return {"name": info["name"], "command": " ".join(info["cmdline"]) if info["cmdline"] else info["name"]}


def remaining_processes(job, root_pid=None):
    return [_item(info) for info in _job_processes(job, root_pid)[1]]


def background_processes(job, root_pid=None, since=None, until=None):
    if since is None:
        return []
    scope, items = _job_processes(job, root_pid)
    if not items:
        return []
    info_by_pid, roots = scope["info_by_pid"], scope["roots"]
    found = []
    for info in items:
        chain, current = [info], info
        while current["ppid"] not in roots:
            parent = info_by_pid.get(current["ppid"])
            if parent is None or parent in chain:
                break
            chain.append(parent)
            current = parent
        head = chain[-1]
        if head["created"] is None or head["created"] < since or until is not None and head["created"] > until:
            continue
        if head["ppid"] in roots and not any(_is_shell(entry) for entry in chain):
            continue
        found.append(_item(info))
    return found

