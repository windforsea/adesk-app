from contextlib import ExitStack, contextmanager
import hashlib
import os
from pathlib import Path
import sys
import time

import psutil

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


SCOPE_ENV = "ADESK_TEST_SCOPE"
WORKERS_ENV = "PYTEST_XDIST_AUTO_NUM_WORKERS"
PROGRESS_SECONDS = 30
_RECORDS = Path(__file__).resolve().parents[1] / "records"


def gate_text(key, **values):
    if __package__:
        from ..src.storage.ui_locale import read_ui_language
        from ..src.texts import server_text
    else:
        from src.storage.ui_locale import read_ui_language
        from src.texts import server_text
    return server_text({"ui_language": read_ui_language(_RECORDS)}, key, **values)


def set_app_scope(env, enabled):
    if enabled:
        process = psutil.Process()
        env[SCOPE_ENV] = f"{process.pid}-{process.create_time()}"
    else:
        env.pop(SCOPE_ENV, None)


def auto_test_workers(share=1):
    logical, physical = psutil.cpu_count(), psutil.cpu_count(logical=False)
    base = max(physical or 1, round(logical * .75)) if logical else 1
    return max(1, base // max(1, share))


if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    _kernel.CreateMutexW.restype = wintypes.HANDLE
    _kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    _kernel.WaitForSingleObject.restype = wintypes.DWORD
    _kernel.ReleaseMutex.argtypes = _kernel.CloseHandle.argtypes = (wintypes.HANDLE,)

    @contextmanager
    def _lock(name):
        handle = _kernel.CreateMutexW(None, False, "Local\\ADeskTest-" + name)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        owned = False

        def attempt():
            nonlocal owned
            result = _kernel.WaitForSingleObject(handle, 0)
            if result == 258:
                return False
            if result not in (0, 128):
                raise ctypes.WinError(ctypes.get_last_error())
            owned = True
            return True

        try:
            yield attempt
        finally:
            try:
                if owned and not _kernel.ReleaseMutex(handle):
                    raise ctypes.WinError(ctypes.get_last_error())
            finally:
                _kernel.CloseHandle(handle)
else:
    import fcntl

    @contextmanager
    def _lock(name):
        directory = _RECORDS / "test-gate"
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (directory / name).open("ab") as stream:
            def attempt():
                try:
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    return False
                return True

            yield attempt


@contextmanager
def acquire(scope, *, exclusive=False, cancelled=None):
    if not scope or not scope.strip():
        raise ValueError(gate_text("test_gate_usage"))
    budget = auto_test_workers()
    count = min(2, budget)
    prefix = hashlib.sha256(scope.encode("utf-8")).hexdigest()
    next_report = time.monotonic() + PROGRESS_SECONDS

    def check_stop():
        if cancelled and cancelled():
            raise InterruptedError(gate_text("test_gate_cancelled"))

    def wait(attempts):
        nonlocal next_report
        while True:
            check_stop()
            if any(attempt() for attempt in attempts):
                return
            if time.monotonic() >= next_report:
                print(gate_text("test_gate_wait"), file=sys.stderr, flush=True)
                next_report = time.monotonic() + PROGRESS_SECONDS
            time.sleep(.1)

    with ExitStack() as entry, ExitStack() as slots:
        wait([entry.enter_context(_lock(prefix + "-entry"))])
        attempts = [slots.enter_context(_lock(f"{prefix}-{i}")) for i in range(count)]
        if exclusive:
            for attempt in attempts:
                wait([attempt])
        else:
            wait(attempts)
            entry.close()
        check_stop()
        yield budget if exclusive else budget // count
