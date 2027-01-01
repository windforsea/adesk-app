from __future__ import annotations

import math
import re
import threading
import time

import psutil

EVENT_TYPES = ("keydown", "input", "compositionupdate", "pointerdown", "click", "timer", "frame")
KEY_GROUPS = ("composing", "modifier", "text", "control")
ACTIVITY_KINDS = ("event", "call")
TIMINGS = ("duration_ms", "input_delay_ms", "processing_ms", "presentation_ms")
EXTRA_TIMINGS = ("idle_before_ms", "frame_start_ms", "frame_end_ms", "timer_gap_ms")
NAME = re.compile(r"[A-Za-z][A-Za-z_]{0,63}")
LINE_LIMIT = 500
BATCH_LIMIT = 20
RECENT_LIMIT = 10
PART_LIMIT = 30
CPU_SAMPLE_SECONDS = 0.2
MS_LIMIT = 3_600_000


def _ms(value):
    if type(value) not in (int, float) or (type(value) is float and not math.isfinite(value)):
        return None
    return round(min(max(value, -MS_LIMIT), MS_LIMIT), 1)


def _name(value):
    return value if isinstance(value, str) and NAME.fullmatch(value) else None


def _list(value, limit):
    return value[:limit] if isinstance(value, list) else []


def _activity(item):
    if not isinstance(item, dict) or item.get("kind") not in ACTIVITY_KINDS or not _name(item.get("name")):
        return None
    row = dict(kind=item["kind"], name=item["name"], ms=_ms(item.get("ms")),
               end_before_input_ms=_ms(item.get("end_before_input_ms")))
    parts = [part for part in _list(item.get("parts"), PART_LIMIT) if _name(part)]
    if parts:
        row["parts"] = parts
    if type(item.get("unchanged")) is bool:
        row["unchanged"] = item["unchanged"]
    return row


def _long_frame(value):
    if not isinstance(value, dict):
        return None
    ms = _ms(value.get("ms"))
    if ms is None:
        return None
    return dict(
        ms=ms,
        render_ms=_ms(value.get("render_ms")),
        blocking_ms=_ms(value.get("blocking_ms")),
    )


def _row(item):
    if not isinstance(item, dict) or item.get("event") not in EVENT_TYPES:
        return None
    row = dict(event=item["event"], **{key: _ms(item.get(key)) for key in TIMINGS})
    if row["duration_ms"] is None or row["duration_ms"] < 0:
        return None
    for key in ("start_ms", "end_ms"):
        value = item.get(key)
        if type(value) not in (int, float) or not 0 < value < 10**14:
            return None
        row[key] = value
    if row["end_ms"] < row["start_ms"]:
        return None
    for key in ("has_input", "reduced_motion"):
        row[key] = item.get(key) if type(item.get(key)) is bool else None
    changes = item.get("state_changes")
    row["state_changes"] = changes if type(changes) is int and changes >= 0 else None
    choice = item.get("pet_choice")
    row["pet_choice"] = choice if choice in ("cream", "white", "ai", "none") else None
    row["since_focus_ms"] = _ms(item.get("since_focus_ms"))
    long_task = _ms(item.get("long_task_ms"))
    if long_task is not None:
        row["long_task_ms"] = long_task
    key_group = item.get("key_group")
    if row["event"] not in ("keydown", "timer", "frame"):
        key_group = None
    row["key_group"] = key_group if key_group in KEY_GROUPS else None
    for key in EXTRA_TIMINGS:
        row[key] = _ms(item.get(key))
    row["long_frame"] = _long_frame(item.get("long_frame"))
    row["recent"] = [entry for entry in map(_activity, _list(item.get("recent"), RECENT_LIMIT)) if entry]
    return row


class InputDelayLog:
    def __init__(self):
        self._written = 0
        self._lock = threading.Lock()

    def _reserve(self, count):
        with self._lock:
            allowed = min(count, LINE_LIMIT - self._written)
            self._written += allowed
            return allowed

    def failure(self, records, data):
        if records.collecting() and self._reserve(1):
            try:
                records.append("input_delay", dict(event="process_failed", at_ms=data["at_ms"],
                                                   kind=_name(data["kind"]), reason=_name(data["reason"]),
                                                   exit_code=data["exit_code"]))
            except OSError:
                return

    def record(self, records, items, *, received=None, window_pulse=None, watch=None):
        received = time.monotonic() if received is None else received
        if not records.collecting():
            return {"ok": True, "enabled": False}
        pairs = []
        for item in _list(items, BATCH_LIMIT):
            row = _row(item)
            if row is not None:
                pairs.append((row, _ms(item.get("age_ms"))))
        pairs = pairs[:self._reserve(len(pairs))]
        if pairs:
            waits = []
            for row, age_ms in pairs:
                if watch is not None:
                    row["webview"] = watch.interval(row["start_ms"], row["end_ms"])
                if window_pulse is None or age_ms is None or age_ms < 0:
                    waits.append(None)
                else:
                    start = received - age_ms / 1000.0
                    end = start + row["duration_ms"] / 1000.0
                    waits.append(_ms(window_pulse.max_wait(start, end)))
            cpu = psutil.cpu_percent(interval=CPU_SAMPLE_SECONDS)
            for (row, _), wait_ms in zip(pairs, waits):
                records.append("input_delay", dict(row, window_wait_ms=wait_ms, cpu_percent_after=cpu))
        return {"ok": True, "enabled": True}
