from __future__ import annotations

from collections import deque
import threading
import time

INTERVAL_SECONDS = 0.1
MIN_WAIT_SECONDS = 0.05
HISTORY_LIMIT = 100


class WindowPulse:
    def __init__(self, post):
        self._post = post
        self._stop = threading.Event()
        self._answered = threading.Event()
        self._lock = threading.Lock()
        self._waits = deque(maxlen=HISTORY_LIMIT)
        self._pending = None
        self._failed = False
        self._thread = threading.Thread(target=self._run, daemon=True, name="window-pulse")

    def start(self):
        self._thread.start()

    def stop(self, timeout=1.0):
        self._stop.set()
        self._answered.set()
        if self._thread.is_alive() and self._thread is not threading.current_thread():
            self._thread.join(timeout)

    def max_wait(self, start, end):
        if start is None or end is None:
            return None
        now = time.monotonic()
        with self._lock:
            if self._failed:
                return None
            best = 0.0
            for wait_start, wait_end, wait_ms in self._waits:
                if wait_start < end and wait_end > start and wait_ms > best:
                    best = wait_ms
            pending = self._pending
            if pending is not None and pending < end and now > start:
                pending_ms = (now - pending) * 1000.0
                if pending_ms >= MIN_WAIT_SECONDS * 1000.0 and pending_ms > best:
                    best = pending_ms
            return best

    def _run(self):
        while not self._stop.is_set():
            answered = threading.Event()
            self._answered = answered
            if self._stop.is_set():
                return
            sent = time.monotonic()
            with self._lock:
                self._pending = sent

            def answer():
                done = time.monotonic()
                wait_s = done - sent
                with self._lock:
                    if self._pending == sent:
                        self._pending = None
                    if wait_s >= MIN_WAIT_SECONDS:
                        self._waits.append((sent, done, wait_s * 1000.0))
                answered.set()

            try:
                self._post(answer)
            except Exception:
                with self._lock:
                    self._failed = True
                    self._pending = None
                return
            while not answered.wait(INTERVAL_SECONDS):
                if self._stop.is_set():
                    return
            self._stop.wait(INTERVAL_SECONDS)
