from __future__ import annotations

import json
import threading
import time

from .app_window import make_error_reporter

PART_VERSIONS = "part_versions"
DELIVERED_ATTR = "screen_delivered_parts"
SCREEN_NAVIGATION_PREFIX = "data:text/html"


def coalesce_events(events):
    items = list(events)
    last_state_idx = max(
        (i for i, e in enumerate(items) if isinstance(e, dict) and e.get("type") == "STATE_CHANGED"),
        default=-1,
    )
    result, sounds = [], []
    for i, event in enumerate(items):
        kind = event.get("type") if isinstance(event, dict) else None
        if kind == "TASK_SOUND":
            sounds.append(dict(name=event["name"], id=event["id"]))
        elif kind != "STATE_CHANGED" or i == last_state_idx:
            result.append(event)
    if sounds:
        result.append(dict(type="TASK_SOUNDS", items=sounds))
    return result


def events_script(events):
    payload = json.dumps(events, ensure_ascii=False)
    try:
        payload.encode("utf-8")
    except UnicodeEncodeError:
        payload = json.dumps(events, ensure_ascii=True)
    return "window.localApp.onEvents(" + payload + ")"


def part_event(event, delivered):
    state = event.get("state")
    versions = state.get(PART_VERSIONS) if isinstance(state, dict) else None
    if delivered is None or not isinstance(versions, dict):
        return event, versions if isinstance(versions, dict) else None
    parts = {key: value for key, value in state.items()
             if key != PART_VERSIONS and delivered.get(key) != versions.get(key)}
    removed = [key for key in delivered if key not in versions]
    return {"type": "STATE_CHANGED", "parts": parts, "removed": removed, PART_VERSIONS: versions}, versions


def pump_events(window, controller):
    events = coalesce_events(controller.core.drain_events())
    if not events:
        return
    delivered = getattr(controller.core, DELIVERED_ATTR, None)
    latest = delivered
    sent = []
    for event in events:
        if isinstance(event, dict) and event.get("type") == "STATE_CHANGED" and "state" in event:
            event, latest = part_event(event, delivered)
        sent.append(event)
    setattr(controller.core, DELIVERED_ATTR, None)
    window.evaluate_js(events_script(sent))
    setattr(controller.core, DELIVERED_ATTR, latest)


class ScreenReload:
    def __init__(self, language, render, delay=0.3):
        self.language = language
        self.render = render
        self.delay = delay
        self.pending = None
        self.in_flight = None
        self.due = 0.0
        self.navigating = False
        self.lock = threading.Lock()

    def request(self, language):
        with self.lock:
            target = self.in_flight if self.in_flight is not None else self.language
            self.pending = None if language == target else language
            self.due = time.monotonic() + self.delay
            return self.pending is not None

    def run_due(self, window, controller, ready):
        with self.lock:
            if self.pending is None or time.monotonic() < self.due:
                return False
            language, self.pending = self.pending, None
            self.in_flight = language
        try:
            html = self.render(language)
            was_ready = ready.is_set()
            ready.clear()
            setattr(controller.core, DELIVERED_ATTR, None)
            with self.lock:
                was_navigating = self.navigating
                self.navigating = True
            try:
                window.load_html(html)
            except Exception:
                with self.lock:
                    self.navigating = was_navigating
                if was_ready:
                    ready.set()
                raise
            with self.lock:
                self.language = language
        finally:
            with self.lock:
                self.in_flight = None
                if self.pending == self.language:
                    self.pending = None
        return True

    def allow_navigation(self, uri):
        with self.lock:
            allowed = self.navigating and str(uri or "").lower().startswith(SCREEN_NAVIGATION_PREFIX)
            if allowed:
                self.navigating = False
            return allowed


def pump_loop(window, controller, ready, stopped, deliver, reload=None):
    report = make_error_reporter(controller, "event_delivery")

    while not stopped.wait(0.1):
        if reload is not None:
            try:
                if reload.run_due(window, controller, ready):
                    continue
            except Exception as exc:
                report(f"화면 다시 열기에 실패했습니다: {type(exc).__name__}: {exc}")
        if not ready.is_set():
            continue
        try:
            deliver(window, controller)
        except Exception as exc:
            report(f"화면 이벤트 전달에 실패했습니다: {type(exc).__name__}: {exc}")
