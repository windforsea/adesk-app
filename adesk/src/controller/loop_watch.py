from __future__ import annotations

import os
import sys
import threading
import time
import traceback
from collections import Counter

THRESHOLD_SECONDS = 2.0
INTERVAL_SECONDS = 0.5
SUMMARY_LIMIT = 2000
_SOURCE_ROOT = os.path.normcase(os.path.dirname(os.path.dirname(__file__))) + os.sep


def stall_summary(elapsed, frames):
    head = f"이벤트 루프가 {elapsed:.1f}초 동안 응답하지 않았습니다. 루프 스레드 스택:\n"
    for start in range(len(frames)):
        marker = f"(바깥 프레임 {start}개 생략)\n" if start else ""
        text = head + marker + "".join(frames[start:])
        if len(text) <= SUMMARY_LIMIT:
            return text
    if not frames:
        return head
    return head + frames[-1][-(SUMMARY_LIMIT - len(head)):]


def _sample_location(frame):
    while frame is not None:
        code = frame.f_code
        path = os.path.normcase(code.co_filename)
        if path.startswith(_SOURCE_ROOT):
            source = code.co_filename[len(_SOURCE_ROOT):].replace(os.sep, "/")
            return f"adesk/src/{source}:{code.co_name}"
        frame = frame.f_back
    return None


def _recovery_summary(elapsed, samples):
    head = f"이벤트 루프가 {elapsed:.3f}초 만에 응답했습니다. 루프 스레드 표본:\n"
    rows = "\n".join(f"{count}회 {location}" for location, count in samples.most_common(5))
    return (head + (rows or "앱 내부 프레임 없음"))[:SUMMARY_LIMIT]


class LoopWatch:
    def __init__(self, loop, loop_thread, record):
        self._loop = loop
        self._loop_thread = loop_thread
        self._record = record
        self._stop = threading.Event()
        self._answered = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True, name="loop-watch")

    def start(self):
        self._thread.start()

    def stop(self, timeout=2):
        self._stop.set()
        self._answered.set()
        if self._thread.is_alive() and self._thread is not threading.current_thread():
            self._thread.join(timeout)

    def is_alive(self):
        return self._thread.is_alive()

    def _run(self):
        while not self._stop.is_set():
            answered = self._answered = threading.Event()
            if self._stop.is_set():
                return
            sent = time.monotonic()
            response_time = None

            def answer():
                nonlocal response_time
                response_time = time.monotonic()
                answered.set()

            try:
                self._loop.call_soon_threadsafe(answer)
            except RuntimeError:
                return
            samples = None
            while not answered.wait(INTERVAL_SECONDS):
                elapsed = time.monotonic() - sent
                if samples is None and elapsed < THRESHOLD_SECONDS:
                    continue
                frame = sys._current_frames().get(self._loop_thread.ident)
                location = _sample_location(frame)
                if samples is None:
                    samples = Counter()
                    self._report(elapsed, frame=frame)
                if location is not None:
                    samples[location] += 1
                del frame
            if samples is not None and response_time is not None:
                self._report(response_time - sent, samples=samples)
            self._stop.wait(INTERVAL_SECONDS)

    def _report(self, elapsed, *, frame=None, samples=None):
        try:
            if samples is None:
                frames = traceback.format_stack(frame) if frame is not None else []
                summary = stall_summary(elapsed, frames)
            else:
                summary = _recovery_summary(elapsed, samples)
            self._record(summary)
        except Exception as exc:
            if sys.stderr is not None:
                print(f"루프 멈춤 기록 실패: {exc}", file=sys.stderr)
