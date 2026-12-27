from __future__ import annotations

import math
import re
import threading

import psutil

EVENT_TYPES = ("keydown", "input", "compositionupdate", "pointerdown", "click")
ACTIVITY_KINDS = ("event", "call")
TIMINGS = ("duration_ms", "input_delay_ms", "processing_ms", "presentation_ms")
NAME = re.compile(r"[A-Za-z][A-Za-z_]{0,63}")
LINE_LIMIT = 500
BATCH_LIMIT = 20
RECENT_LIMIT = 10
PART_LIMIT = 30
CPU_SAMPLE_SECONDS = 0.2
MS_LIMIT = 3_600_000


def _ms(value):
    if type(value) not in (int, float) or not math.isfinite(value):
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


def _row(item):
    if not isinstance(item, dict) or item.get("event") not in EVENT_TYPES:
        return None
    row = dict(event=item["event"], **{key: _ms(item.get(key)) for key in TIMINGS})
    if row["duration_ms"] is None:
        return None
    row["since_focus_ms"] = _ms(item.get("since_focus_ms"))
    long_task = _ms(item.get("long_task_ms"))
    if long_task is not None:
        row["long_task_ms"] = long_task
    row["recent"] = [entry for entry in map(_activity, _list(item.get("recent"), RECENT_LIMIT)) if entry]
    return row


class InputDelayLog:
    def __init__(self):
        self._written = 0
        self._lock = threading.Lock()

    def record(self, records, items):
        if not records.collecting():
            return {"ok": True, "enabled": False}
        rows = [row for row in map(_row, _list(items, BATCH_LIMIT)) if row]
        with self._lock:
            rows = rows[:LINE_LIMIT - self._written]
            self._written += len(rows)
        if rows:
            cpu = psutil.cpu_percent(interval=CPU_SAMPLE_SECONDS)
            for row in rows:
                records.append("input_delay", dict(row, cpu_percent_after=cpu))
        return {"ok": True, "enabled": True}
