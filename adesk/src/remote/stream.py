from __future__ import annotations

from collections import deque
import socket
import threading

from ..shell.app_events import PART_VERSIONS, coalesce_events, part_event

QUEUE_LIMIT = 256
FORWARDED_EVENTS = frozenset((
    "STATE_CHANGED", "PROGRESS_TEXT", "CLI_RUNS", "MANAGED_PROGRAMS", "TOOL_ACTIVITY",
    "PROJECT_CHATS_CHANGED", "AI_USAGE_UPDATED", "ERROR", "GIT_STATUS_CHANGED",
    "TASK_SOUND", "UPDATE_STATE", "OLDER_STATE",
))
ALWAYS_SENT = frozenset(("live_progress", "cli_runs", "managed_programs", "managed_program_requests"))


def _versions(state):
    versions = state.get(PART_VERSIONS) if isinstance(state, dict) else None
    return versions if isinstance(versions, dict) else None


def _older(versions, than):
    shared = [(value, than[key]) for key, value in versions.items() if key in than]
    return all(new <= old for new, old in shared) and any(new < old for new, old in shared)


def partial_state(state, have):
    versions = _versions(state)
    held = have.get("versions") if isinstance(have, dict) else None
    if versions is None or not isinstance(held, dict) or not state.get("app_run") or have.get("run") != state["app_run"]:
        return None
    parts = {key: value for key, value in state.items()
             if key != PART_VERSIONS and (key in ALWAYS_SENT or held.get(key) != versions.get(key))}
    return dict(parts=parts, removed=[key for key in held if key not in versions], part_versions=versions)


class Subscriber:
    def __init__(self, device_id, connection=None, limit=QUEUE_LIMIT):
        self.device_id = device_id
        self.connection = connection
        self.limit = limit
        self.delivered = None
        self.closed = False
        self._holds = 0
        self._held = []
        self._overflow = False
        self._needs_state = False
        self._batches = deque()
        self._ready = threading.Condition()

    def needs_state(self):
        with self._ready:
            return self._needs_state

    def take_needs_state(self):
        with self._ready:
            needed, self._needs_state = self._needs_state, False
            return needed

    def push(self, events):
        with self._ready:
            if self.closed:
                return
            if len(self._batches) >= self.limit:
                self._batches.clear()
                self.delivered = None
                self._needs_state = True
                self._ready.notify_all()
                return
            if self._needs_state:
                return
            self._append(events)

    def _hold_event(self, event):
        if self._overflow:
            return
        self._held.append(event)
        if len(self._held) > self.limit:
            self._held.clear()
            self._overflow = True

    def _append(self, events):
        sent = []
        for event in events:
            if event.get("type") == "ERROR":
                sent.append(event)
                continue
            if event.get("type") == "STATE_CHANGED" and "state" in event:
                versions = _versions(event["state"])
                if self._holds:
                    if not self._overflow:
                        self._held = [item for item in self._held
                                      if not (item.get("type") == "STATE_CHANGED" and "state" in item)]
                        self._hold_event(event)
                    continue
                if versions and self.delivered and _older(versions, self.delivered[PART_VERSIONS]):
                    continue
                event, self.delivered = part_event(event, self.delivered)
            elif self._holds and (self._held or self._overflow):
                self._hold_event(event)
                continue
            sent.append(event)
        if sent:
            self._batches.append(sent)
            self._ready.notify_all()

    def hold(self, always):
        with self._ready:
            if not always and self.delivered is not None:
                return False
            self._holds += 1
            return True

    def release(self, state=None, *, replace=False):
        with self._ready:
            self._holds -= 1
            versions = _versions(state)
            if versions:
                current = self.delivered and self.delivered[PART_VERSIONS]
                if not current or (replace and not _older(versions, current)):
                    self.delivered = part_event({"type": "STATE_CHANGED", "state": state}, None)[1]
            if self._holds:
                return
            if self._overflow:
                self._overflow = False
                self._held.clear()
                if not self.closed:
                    self._batches.clear()
                    self.delivered = None
                    self._needs_state = True
                    self._ready.notify_all()
                return
            if not self._held:
                return
            held, self._held = self._held, []
            if self.closed:
                return
            if versions:
                held = [event for event in held if not (
                    event.get("type") == "STATE_CHANGED" and "state" in event
                    and (newest := _versions(event["state"]))
                    and all(key in versions and value <= versions[key] for key, value in newest.items())
                )]
            if held:
                self._append(held)

    def take(self, timeout):
        with self._ready:
            self._ready.wait_for(lambda: self._batches or self._needs_state or self.closed, timeout)
            if self.closed:
                return None
            batches = list(self._batches)
            self._batches.clear()
            return batches

    def close(self):
        with self._ready:
            self.closed = True
            self._held.clear()
            self._overflow = False
            self._needs_state = False
            self._batches.clear()
            self._ready.notify_all()
        if self.connection is not None:
            try:
                self.connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


class EventStreams:
    def __init__(self):
        self._lock = threading.Lock()
        self._subscribers = {}

    def connect(self, device_id, connection=None):
        subscriber = Subscriber(device_id, connection)
        with self._lock:
            previous = self._subscribers.get(device_id)
            self._subscribers[device_id] = subscriber
        if previous is not None:
            previous.close()
        return subscriber

    def disconnect(self, subscriber):
        with self._lock:
            if self._subscribers.get(subscriber.device_id) is subscriber:
                del self._subscribers[subscriber.device_id]
        subscriber.close()

    def find(self, device_id):
        with self._lock:
            return self._subscribers.get(device_id)

    def connected_ids(self):
        with self._lock:
            return set(self._subscribers)

    def close_device(self, device_id):
        with self._lock:
            subscriber = self._subscribers.pop(device_id, None)
        if subscriber is not None:
            subscriber.close()

    def close_all(self):
        with self._lock:
            subscribers, self._subscribers = list(self._subscribers.values()), {}
        for subscriber in subscribers:
            subscriber.close()

    def push_all(self, items):
        with self._lock:
            subscribers = list(self._subscribers.values())
        for subscriber in subscribers:
            subscriber.push(items)

    def offer(self, events):
        with self._lock:
            subscribers = list(self._subscribers.values())
        if not subscribers:
            return
        forwarded = coalesce_events(event for event in events
                                    if isinstance(event, dict) and event.get("type") in FORWARDED_EVENTS)
        if forwarded:
            for subscriber in subscribers:
                subscriber.push(forwarded)
