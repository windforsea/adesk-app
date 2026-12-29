from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import threading

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


def kernel32():
    library = ctypes.windll.kernel32
    library.SetThreadExecutionState.argtypes = [ctypes.c_uint]
    library.SetThreadExecutionState.restype = ctypes.c_uint
    return library


def awake_command(platform):
    if platform == "darwin":
        return ["caffeinate", "-i", "-w", str(os.getpid())]
    return ["systemd-inhibit", "--what=idle:sleep", "--who=ADesk", "--why=ADesk", "--mode=block", "cat"]


class SleepGuard:
    def __init__(self, *, platform: str | None = None) -> None:
        self._platform = platform if platform is not None else sys.platform
        self._active = False
        self._process = None
        self._lock = threading.Lock()

    @property
    def active(self) -> bool:
        return self._active

    def _apply(self, flags: int) -> bool:
        if self._platform != "win32":
            return self._hold(flags != ES_CONTINUOUS)
        try:
            return bool(kernel32().SetThreadExecutionState(flags))
        except Exception:
            return False

    def _hold(self, awake: bool) -> bool:
        if awake:
            try:
                self._process = subprocess.Popen(awake_command(self._platform), stdin=subprocess.PIPE,
                                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                return False
            return True
        process, self._process = self._process, None
        process.stdin.close()
        process.terminate()
        process.wait()
        return True

    def acquire(self) -> bool:
        with self._lock:
            if self._active:
                return False
            if self._apply(ES_CONTINUOUS | ES_SYSTEM_REQUIRED):
                self._active = True
                return True
            return False

    def release(self) -> bool:
        with self._lock:
            if not self._active:
                return False
            ok = self._apply(ES_CONTINUOUS)
            self._active = False
            return ok

    def sync(self, keep_awake: bool) -> bool:
        if keep_awake:
            return self.acquire()
        return self.release()
