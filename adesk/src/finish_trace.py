# -*- coding: utf-8 -*-
from __future__ import annotations

import asyncio
import contextlib
import faulthandler
import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from .texts import server_text

STAGES_NAME = "finish-stages.jsonl"
STALL_NAME = "finish-stall.txt"
STALL_SECONDS = 60.0
NOTICE_SECONDS = 60.0
CHAT_STALL_SECONDS = 60.0
CHAT_STALL_TASKS = 12
COMMAND_WAIT_START = "command_wait:start"
COMMAND_WAIT_END = "command_wait:end"
COMMAND_WAIT_PROCESSES = "command_wait:processes"
_REARM_STAGES = ("input_closed", "live_closed")
_PACKAGE_DIR = os.path.normcase(str(Path(__file__).resolve().parent))
_ASYNCIO_DIR = os.path.normcase(str(Path(asyncio.__file__).resolve().parent))

_traces: dict = {}
_lock = threading.Lock()


def _append_stage(directory: Path, line: dict) -> None:
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with open(directory / STAGES_NAME, "a", encoding="utf-8", errors="replace") as handle:
            handle.write(json.dumps(line, ensure_ascii=False) + "\n")
    except OSError:
        pass


class _Trace:
    def __init__(self, runtime_dir, notify):
        self.path = Path(runtime_dir)
        self.notify = notify
        self.started = time.monotonic()
        self.last_stage = "cli_exit"
        self.last_at = self.started
        self.warning = None
        self.loop = None
        try:
            self.loop = asyncio.get_running_loop()
        except RuntimeError:
            pass
        self.closed = threading.Event()
        self.thread = threading.Thread(target=self._watch, name="finish-trace", daemon=True)

    def write(self, stage, **fields):
        now = time.monotonic()
        line = dict(stage=stage, at=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                    ms=round((now - self.started) * 1000), **fields)
        with _lock:
            self.last_stage, self.last_at = stage, now
        _append_stage(self.path, line)

    def _notice(self):
        if not self.notify:
            return
        minutes = int((time.monotonic() - self.started) // 60)
        try:
            self.notify(server_text(None, "finish_trace_progress", last_stage=self.last_stage, minutes=minutes))
        except Exception:
            pass

    def _dump(self):
        try:
            self.path.mkdir(parents=True, exist_ok=True)
            with open(self.path / STALL_NAME, "w", encoding="utf-8", errors="replace") as handle:
                handle.write(f"마지막 단계: {self.last_stage} · {round(time.monotonic() - self.last_at)}초 동안 다음 단계 없음\n\n")
                handle.write("[모든 스레드]\n")
                handle.flush()
                faulthandler.dump_traceback(file=handle, all_threads=True)
                handle.write("\n[asyncio 태스크]\n")
                try:
                    tasks = list(asyncio.all_tasks(self.loop)) if self.loop is not None else []
                except RuntimeError:
                    tasks = []
                for task in tasks:
                    handle.write(f"\n{task!r}\n")
                    task.print_stack(file=handle)
        except OSError:
            pass

    def _watch(self):
        dumped = False
        next_notice = self.started + NOTICE_SECONDS
        while not self.closed.wait(min(1.0, STALL_SECONDS, NOTICE_SECONDS)):
            now = time.monotonic()
            with _lock:
                idle = now - self.last_at
            if not dumped and idle >= STALL_SECONDS:
                dumped = True
                self._dump()
            if now >= next_notice:
                next_notice = now + NOTICE_SECONDS
                self._notice()


def _task_chains(loop):
    try:
        tasks = list(asyncio.all_tasks(loop)) if loop is not None else []
    except RuntimeError:
        return []
    lines = []
    for task in tasks:
        chain, own, other = [], False, False
        coro = task.get_coro()
        while coro is not None and len(chain) < 16:
            frame = getattr(coro, "cr_frame", None) or getattr(coro, "ag_frame", None)
            if frame is not None:
                code = frame.f_code
                name = os.path.normcase(code.co_filename)
                own = own or name.startswith(_PACKAGE_DIR)
                other = other or not name.startswith(_ASYNCIO_DIR)
                chain.append(f"{Path(code.co_filename).name}:{frame.f_lineno} {code.co_name}")
            awaited = getattr(coro, "cr_await", None)
            if awaited is not None and not hasattr(awaited, "cr_frame"):
                chain.append("<" + type(awaited).__name__ + ">")
                break
            coro = awaited
        if other and chain:
            lines.append((not own, "- " + " > ".join(chain)))
    return [line for _, line in sorted(lines, key=lambda item: item[0])][:CHAT_STALL_TASKS]


class _ChatTrace(_Trace):
    def __init__(self, runtime_dir, on_stall, stall_seconds):
        super().__init__(runtime_dir, None)
        self.last_stage = "started"
        self.on_stall = on_stall
        self.stall_seconds = stall_seconds
        self.armed_at = None
        self.waiting = False
        self.rearm = False
        self.reported = False

    def write(self, stage, **fields):
        super().write(stage, **fields)
        with _lock:
            if stage == "run_closed":
                self.armed_at, self.rearm = None, False
            elif self.waiting:
                pass
            elif stage in ("saved", "lock_released") or self.rearm and stage in _REARM_STAGES:
                self.armed_at, self.rearm = time.monotonic(), False

    def command_wait(self, active, details=()):
        with _lock:
            self.waiting = active
            if active:
                self.armed_at = None
            self.rearm = not active
        fields = dict(processes=list(details)) if details else {}
        self.write(COMMAND_WAIT_START if active else COMMAND_WAIT_END, **fields)

    def _report(self, stage, idle):
        self._dump()
        if self.on_stall is None:
            return
        try:
            self.on_stall(stage, idle, "\n".join(_task_chains(self.loop)) or "(스택 없음)")
        except Exception:
            pass

    def _watch(self):
        while not self.closed.wait(min(1.0, self.stall_seconds / 4)):
            with _lock:
                armed, stage, last_at = self.armed_at, self.last_stage, self.last_at
                due = (armed is not None and not self.reported
                       and time.monotonic() - armed >= self.stall_seconds)
                if due:
                    self.reported = True
            if due:
                self._report(stage, time.monotonic() - last_at)
                return


def start_chat(request_id, runtime_dir, on_stall=None, stall_seconds=None):
    if runtime_dir is None:
        return
    close(request_id)
    try:
        trace = _ChatTrace(runtime_dir, on_stall, CHAT_STALL_SECONDS if stall_seconds is None else stall_seconds)
        with _lock:
            _traces[request_id] = trace
        trace.thread.start()
    except Exception:
        close(request_id)


def pause(request_id):
    with _lock:
        trace = _traces.get(request_id)
        if isinstance(trace, _ChatTrace):
            trace.armed_at, trace.rearm = None, False


def command_wait(request_id, active, details=()):
    with _lock:
        trace = _traces.get(request_id)
    if isinstance(trace, _ChatTrace):
        trace.command_wait(active, details)


def command_wait_processes(request_id, details):
    with _lock:
        trace = _traces.get(request_id)
    if details and isinstance(trace, _ChatTrace):
        trace.write(COMMAND_WAIT_PROCESSES, processes=list(details))


@contextlib.contextmanager
def span(request_id, stage):
    mark(request_id, stage + ":start")
    try:
        yield
    finally:
        mark(request_id, stage + ":end")


def start(request_id, runtime_dir, notify=None):
    if runtime_dir is None:
        return
    close(request_id)
    trace = _Trace(runtime_dir, notify)
    with _lock:
        _traces[request_id] = trace
    trace.write("cli_exit")
    trace.thread.start()


def mark(request_id, stage):
    with _lock:
        trace = _traces.get(request_id)
    if trace is not None:
        trace.write(stage)


def warn(request_id, text):
    with _lock:
        trace = _traces.get(request_id)
        if trace is not None:
            trace.warning = text


def warning(request_id):
    with _lock:
        trace = _traces.get(request_id)
        return trace.warning if trace is not None else None


def close(request_id):
    with _lock:
        trace = _traces.pop(request_id, None)
    if trace is not None:
        trace.closed.set()
