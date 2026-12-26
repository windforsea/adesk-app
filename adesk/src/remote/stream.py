from __future__ import annotations

from collections import deque
import socket
import threading

from ..shell.app_events import coalesce_events, part_event

QUEUE_LIMIT = 256
FORWARDED_EVENTS = frozenset((
    "STATE_CHANGED", "PROGRESS_TEXT", "CLI_RUNS", "MANAGED_PROGRAMS", "TOOL_ACTIVITY",
    "PROJECT_CHATS_CHANGED", "AI_USAGE_UPDATED", "ERROR", "GIT_STATUS_CHANGED",
))
RESYNC = {"type": "REMOTE_RESYNC"}


class Subscriber:
    def __init__(self, device_id, connection=None, limit=QUEUE_LIMIT):
        self.device_id = device_id
        self.connection = connection
        self.limit = limit
        self.delivered = None
        self.closed = False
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
            sent = []
            for event in events:
                if event.get("type") == "STATE_CHANGED" and "state" in event:
                    event, self.delivered = part_event(event, self.delivered)
                sent.append(event)
            self._batches.append(sent)
            self._ready.notify_all()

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
        forwarded = coalesce_events(
            event for event in events if isinstance(event, dict) and event.get("type") in FORWARDED_EVENTS
        )
        if forwarded:
            for subscriber in subscribers:
                subscriber.push(forwarded)
