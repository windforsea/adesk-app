from __future__ import annotations

from collections import deque
import socket
import threading

from ..shell.app_events import PART_VERSIONS, coalesce_events, part_event

QUEUE_LIMIT = 256
FORWARDED_EVENTS = frozenset((
    "STATE_CHANGED", "PROGRESS_TEXT", "CLI_RUNS", "MANAGED_PROGRAMS", "TOOL_ACTIVITY",
    "PROJECT_CHATS_CHANGED", "AI_USAGE_UPDATED", "ERROR", "GIT_STATUS_CHANGED",
))
PC_EVENTS = FORWARDED_EVENTS | {"TASK_SOUND", "UPDATE_STATE", "OLDER_STATE"}
KIND_EVENTS = {"phone": FORWARDED_EVENTS, "pc": PC_EVENTS}
RESYNC = {"type": "REMOTE_RESYNC"}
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
    def __init__(self, device_id, connection=None, limit=QUEUE_LIMIT, kind="phone"):
        self.device_id = device_id
        self.kind = kind
        self.connection = connection
        self.limit = limit
        self.delivered = None
        self.closed = False
        self._holds = 0
        self._held = None
        self._batches = deque()
        self._ready = threading.Condition()

    def push(self, events):
        with self._ready:
            if self.closed:
                return
            if len(self._batches) >= self.limit:
                self._batches.clear()
                self._batches.append([RESYNC])
                self.delivered = None
            self._append(events)

    def _append(self, events):
        sent = []
        for event in events:
            if event.get("type") == "STATE_CHANGED" and "state" in event:
                versions = _versions(event["state"])
                if self._holds:
                    self._held = event
                    continue
                if versions and self.delivered and _older(versions, self.delivered[PART_VERSIONS]):
                    continue
                event, self.delivered = part_event(event, self.delivered)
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
            if self._holds or self._held is None:
                return
            held, self._held = self._held, None
            newest = _versions(held["state"])
            covered = versions and newest and all(
                key in versions and value <= versions[key] for key, value in newest.items())
            if not covered and not self.closed:
                self._append([held])

    def take(self, timeout):
        with self._ready:
            self._ready.wait_for(lambda: self._batches or self.closed, timeout)
            if self.closed:
                return None
            batches = list(self._batches)
            self._batches.clear()
            return batches

    def close(self):
        with self._ready:
            self.closed = True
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

    def connect(self, device_id, connection=None, kind="phone"):
        subscriber = Subscriber(device_id, connection, kind=kind)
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
        events = [event for event in events if isinstance(event, dict)]
        forwarded = {kind: coalesce_events(event for event in events if event.get("type") in KIND_EVENTS[kind])
                     for kind in {subscriber.kind for subscriber in subscribers}}
        for subscriber in subscribers:
            if forwarded[subscriber.kind]:
                subscriber.push(forwarded[subscriber.kind])
