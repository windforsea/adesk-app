# -*- coding: utf-8 -*-
from __future__ import annotations

import threading


class DaemonCall:
    def __init__(self, target, thread_name: str):
        self.done = threading.Event()
        self._value = None
        self._error = None
        threading.Thread(target=self._run, args=(target,), name=thread_name, daemon=True).start()

    def _run(self, target):
        try:
            self._value = target()
        except BaseException as err:
            self._error = err
        finally:
            self.done.set()

    def result(self):
        self.done.wait()
        if self._error is not None:
            raise self._error
        return self._value


class CheckRegistry:
    def __init__(self):
        self._calls = {}
        self._lock = threading.Lock()

    def join(self, name: str, target) -> DaemonCall:
        with self._lock:
            call = self._calls.get(name)
            if call is None:
                call = self._calls[name] = DaemonCall(target, "cli-capability")
            return call

    def release(self, name: str, call: DaemonCall) -> None:
        with self._lock:
            if self._calls.get(name) is call:
                del self._calls[name]

    def running(self) -> bool:
        with self._lock:
            return any(not call.done.is_set() for call in self._calls.values())

    def discard(self) -> None:
        with self._lock:
            self._calls.clear()
