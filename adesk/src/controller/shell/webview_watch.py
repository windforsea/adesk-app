from __future__ import annotations

from collections import deque
from queue import Empty, SimpleQueue
import threading
import time

import psutil

INTERVAL = 0.2
HISTORY_MS = 15_000
KINDS = ("browser", "gpu", "renderer")


def _children():
    result = {}
    try:
        children = psutil.Process().children(recursive=True)
    except psutil.Error:
        return result
    for process in children:
        try:
            if process.name().lower() != "msedgewebview2.exe":
                continue
            kind = next((arg[7:] for arg in process.cmdline() if arg.startswith("--type=")), "browser")
            if kind == "gpu-process":
                kind = "gpu"
            if kind in KINDS:
                result[process.pid] = kind
        except (psutil.Error, OSError):
            continue
    return result


def _sample(processes):
    values = {}
    for pid, kind in processes.items():
        try:
            process = psutil.Process(pid)
            with process.oneshot():
                cpu = process.cpu_times()
                memory = process.memory_info()
                values[kind, pid, process.create_time()] = (
                    cpu.user + cpu.system, memory.num_page_faults, memory.rss,
                )
        except (psutil.Error, OSError):
            continue
    return values


def _changes(before, after):
    rows = []
    for key in sorted(before.keys() | after.keys()):
        kind, pid, _ = key
        row = dict(kind=kind, pid=pid)
        if key not in before or key not in after:
            row["reason"] = "process_changed"
        else:
            cpu, faults, rss = before[key]
            new_cpu, new_faults, new_rss = after[key]
            row.update(cpu_ms=round((new_cpu - cpu) * 1000, 3),
                       page_faults=new_faults - faults, rss_bytes=new_rss - rss)
        rows.append(row)
    for kind in KINDS:
        if not any(row["kind"] == kind for row in rows):
            rows.append(dict(kind=kind, reason="missing_process"))
    return rows


class WebViewWatch:
    def __init__(self, write_failure):
        self._write_failure = write_failure
        self._events = SimpleQueue()
        self._samples = deque()
        self._condition = threading.Condition()
        self._stopped = False
        self._thread = threading.Thread(target=self._run, daemon=True, name="webview-watch")

    def start(self):
        self._thread.start()

    def stop(self):
        with self._condition:
            self._stopped = True
            self._condition.notify_all()
        self._events.put(None)
        self._thread.join(timeout=1)

    def update(self, processes):
        self._events.put(("processes", processes))

    def failed(self, failure):
        self._events.put(("failure", failure))

    def interval(self, start, end):
        with self._condition:
            before = next((s for s in reversed(self._samples) if s[1] <= start), None)
            if before is None:
                return dict(reason="missing_before")
            if end > time.time() * 1000 + INTERVAL * 1000:
                return dict(reason="missing_after")
            self._condition.wait_for(
                lambda: self._stopped or (self._samples and self._samples[-1][0] >= end),
                timeout=1,
            )
            after = next((s for s in self._samples if s[0] >= end), None)
        if after is None:
            return dict(reason="missing_after")
        return dict(start_ms=before[1], end_ms=after[1], interval_ms=round(after[1] - before[1], 2),
                    processes=_changes(before[2], after[2]))

    def _run(self):
        processes = None
        deadline = time.monotonic()
        while True:
            try:
                event = self._events.get(timeout=max(0, deadline - time.monotonic()))
            except Empty:
                deadline = time.monotonic() + INTERVAL
                targets = processes or _children()
                start = time.time() * 1000
                values = _sample(targets)
                end = time.time() * 1000
                with self._condition:
                    self._samples.append((start, end, values))
                    while self._samples[0][1] < end - HISTORY_MS:
                        self._samples.popleft()
                    self._condition.notify_all()
                continue
            if event is None:
                return
            kind, data = event
            if kind == "processes":
                processes = data
            else:
                self._write_failure(data)
