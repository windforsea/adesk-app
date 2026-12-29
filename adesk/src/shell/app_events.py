from __future__ import annotations

import json
import logging
import threading
import time

from ..conversation.basics import all_messages
from ..project.rooms_state import active_room_id
from ..storage.store_settings import setting_value
from .app_resources import MAIN_VIEW_URL, is_allowed_local_navigation
from .app_window import make_error_reporter

logger = logging.getLogger(__name__)

PART_VERSIONS = "part_versions"
DELIVERED_ATTR = "screen_delivered_parts"
SCREEN_NAVIGATION_PREFIX = MAIN_VIEW_URL


def coalesce_events(events):
    items = list(events)
    last_state_idx = max(
        (i for i, e in enumerate(items) if isinstance(e, dict) and e.get("type") == "STATE_CHANGED"),
        default=-1,
    )
    result, sounds = [], []
    close_pending = False
    for i, event in enumerate(items):
        kind = event.get("type") if isinstance(event, dict) else None
        if kind == "CLOSE_CONFIRM":
            if not close_pending:
                result.append(event)
                close_pending = True
        elif kind == "TASK_SOUND":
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


def _message_delta(previous, latest):
    room = latest["room_id"]
    root = latest["project_root"]
    old = previous["rows"]
    new = latest["rows"]
    revision = previous.get("message_room_revision")
    delivered = previous[PART_VERSIONS]
    versions = latest[PART_VERSIONS]
    if (not room or not root or previous["room_id"] != room
            or previous.get("project_root") != root or not old or not new
            or revision is None or latest["message_room_revision"] is None or latest["message_room_revision"] < revision
            or "feed_window" not in delivered or "feed_window" not in versions
            or versions["messages"] <= delivered["messages"]):
        return None
    if any(not isinstance(m, dict) or not isinstance(m.get("id"), str) or not m["id"]
           for group in (old, new) for m in group):
        return None
    by_id = {m["id"]: m for m in old}
    order = [m["id"] for m in new]
    if len(by_id) != len(old) or len(set(order)) != len(new):
        return None
    changed = [m for m in new if by_id.get(m["id"]) != m]
    if len(changed) == len(new):
        return None
    return dict(project_root=root, room_id=room, revision=revision, messages=delivered["messages"],
                window=delivered["feed_window"], order=order, changed=changed)


def part_event(event, previous):
    state = event.get("state")
    versions = state.get(PART_VERSIONS) if isinstance(state, dict) else None
    if not isinstance(versions, dict):
        return event, None
    latest = dict(part_versions=versions, rows=all_messages(state),
                  project_root=setting_value(state, "project_root"), room_id=active_room_id(state),
                  message_room_revision=state.get("message_room_revision"))
    delivered = previous and previous.get(PART_VERSIONS)
    if not delivered:
        return event, latest
    parts = {key: value for key, value in state.items()
             if key != PART_VERSIONS and delivered.get(key) != versions.get(key)}
    removed = [key for key in delivered if key not in versions]
    result = {"type": "STATE_CHANGED", "parts": parts, "removed": removed, PART_VERSIONS: versions}
    if "messages" in parts:
        delta = _message_delta(previous, latest)
        if delta is not None:
            result["message_delta"] = delta
            del parts["messages"]
    return result, latest


def pump_events(window, controller, offer=None):
    pending = getattr(controller.core, "screen_pending_events", [])
    drained = controller.core.drain_events()
    if offer is not None and drained:
        try:
            offer(drained)
        except Exception:
            logger.warning("Failed to offer events to remote screens", exc_info=True)
    events = coalesce_events([*pending, *drained])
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
    try:
        window.evaluate_js(events_script(sent))
    except Exception:
        controller.core.screen_pending_events = [
            event for event in events if not isinstance(event, dict) or event.get("type") != "STATE_CHANGED"
        ]
        raise
    controller.core.screen_pending_events = []
    setattr(controller.core, DELIVERED_ATTR, latest)


class ScreenReload:
    def __init__(self, language, render, delay=0.3, open_screen=None):
        self.language = language
        self.render = render
        self.delay = delay
        self.open_screen = open_screen
        self._html = None
        self.pending = None
        self.in_flight = None
        self.due = 0.0
        self.navigating = False
        self.lock = threading.Lock()

    def current_html(self):
        with self.lock:
            html, language = self._html, self.language
        if html is not None:
            return html
        rendered = self.render(language)
        with self.lock:
            if self._html is None:
                self._html = rendered
            return self._html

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
                prev_html = self._html
                self._html = html
                was_navigating = self.navigating
                self.navigating = True
            try:
                if self.open_screen is not None:
                    self.open_screen(window, html)
                else:
                    window.load_url(SCREEN_NAVIGATION_PREFIX)
            except Exception:
                with self.lock:
                    self._html = prev_html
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
            allowed = self.navigating and is_allowed_local_navigation(str(uri or ""))
            if allowed:
                self.navigating = False
            return allowed


def pump_loop(window, controller, ready, stopped, deliver, reload=None, sleep_guard=None, keep_awake=None):
    report = make_error_reporter(controller, "event_delivery")
    next_check = -float("inf")
    try:
        while not stopped.wait(0.1):
            now = time.monotonic()
            if sleep_guard is not None and keep_awake is not None and now >= next_check:
                next_check = now + 0.5
                try:
                    sleep_guard.sync(bool(keep_awake()))
                except Exception as exc:
                    report(f"절전 방지를 갱신하지 못했습니다: {type(exc).__name__}: {exc}")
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
    finally:
        if sleep_guard is not None:
            sleep_guard.release()
