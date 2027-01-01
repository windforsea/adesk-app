from __future__ import annotations

from collections import deque
import secrets
import threading
import time

from .stream import EventStreams

NOTICE_LIMIT = 50
NOTICE_SECONDS = 30 * 60


class NoticeBoard:
    def __init__(self, clock=time.monotonic):
        self.streams = EventStreams()
        self._clock = clock
        self._lock = threading.Lock()
        self._epoch = secrets.token_hex(8)
        self._last = 0
        self._recent = deque(maxlen=NOTICE_LIMIT)
        self._seen = set()

    def _id(self, number):
        return f"{self._epoch}-{number}"

    def _number(self, given):
        epoch, _, number = str(given or "").partition("-")
        if epoch != self._epoch or not (number.isascii() and number.isdigit()):
            return None
        return int(number) if int(number) <= self._last else None

    def publish(self, fields):
        with self._lock:
            self._seen.discard(fields.get("room_id"))
            return self._append(fields)

    def mark_seen(self, room_id):
        with self._lock:
            if room_id in self._seen:
                return None
            self._seen.add(room_id)
            self._recent = deque((item for item in self._recent if item[2].get("room_id") != room_id),
                                 maxlen=NOTICE_LIMIT)
            return self._append(dict(kind="seen", room_id=room_id))

    def _append(self, fields):
        self._last += 1
        notice = dict(id=self._id(self._last), **fields)
        expires = None if fields.get("kind") == "seen" else self._clock() + NOTICE_SECONDS
        self._recent.append((self._last, expires, notice))
        self.streams.push_all([notice])
        return notice

    def connect(self, device_id, connection, after):
        with self._lock:
            subscriber = self.streams.connect(device_id, connection)
            number = self._number(after)
            if number is None:
                return subscriber, self._id(self._last)
            now = self._clock()
            missed = [notice for seq, expires, notice in self._recent
                      if seq > number and (expires is None or expires > now)]
            if missed:
                subscriber.push(missed)
            return subscriber, self._id(number)
