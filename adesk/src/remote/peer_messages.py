from __future__ import annotations

import json
import threading
import time
import uuid

LIMIT = 64 * 1024
POLL_SECONDS = 5
CLOSED = {"error": "remote_messages_closed"}
UNKNOWN = {"error": "remote_message_unknown"}
INVALID = {"error": "ai_message_invalid"}
LARGE = {"error": "remote_too_large"}


def size(value):
    return len(json.dumps(value, ensure_ascii=False).encode("utf-8"))


def page(rows, offset):
    if type(offset) is not int or not 0 <= offset <= len(rows):
        return INVALID
    batch = []
    remaining = LIMIT - 512
    for index in range(offset, len(rows)):
        row = rows[index]
        remaining -= size(row) + 2
        if remaining < 0:
            if not batch:
                return LARGE
            break
        batch.append(row)
    end = offset + len(batch)
    return dict(rooms=batch, more=end < len(rows))


class Inbox:
    def __init__(self):
        self.changed = threading.Condition()
        self.sessions = {}
        self.pending = {}

    def close(self, device=None, session=None):
        with self.changed:
            for key, (current, _) in list(self.sessions.items()):
                if device is not None and key != device or session and current != session:
                    continue
                del self.sessions[key]
                for job in self.pending.values():
                    if job["device"] == key and job["result"] is None:
                        job["result"] = UNKNOWN if job["taken"] else CLOSED
            self.changed.notify_all()

    def active(self):
        with self.changed:
            for device, (_, expiry) in list(self.sessions.items()):
                if expiry < time.monotonic():
                    self.close(device)
            return {key: value[0] for key, value in self.sessions.items()}

    def request(self, device, session, data):
        key = uuid.uuid4().hex
        payload = dict(key=key, data=data)
        if size(payload) > LIMIT:
            return LARGE
        with self.changed:
            if self.active().get(device) != session:
                return CLOSED
            job = dict(device=device, payload=payload, result=None, taken=False)
            self.pending[key] = job
            self.changed.notify_all()
            try:
                self.changed.wait_for(lambda: job["result"] is not None, timeout=11)
                if job["result"] is None:
                    self.close(device, session)
                return job["result"] or CLOSED
            finally:
                del self.pending[key]

    def poll(self, device, session, valid):
        with self.changed:
            if not valid():
                return CLOSED
            if self.active().get(device) != session:
                self.close(device)
            end = time.monotonic() + POLL_SECONDS
            self.sessions[device] = session, end + 4
            while self.active().get(device) == session:
                if not valid():
                    self.close(device, session)
                    return CLOSED
                for job in self.pending.values():
                    if job["device"] == device and not job["taken"] and job["result"] is None:
                        job["taken"] = True
                        return job["payload"]
                left = end - time.monotonic()
                if left <= 0:
                    return {}
                self.changed.wait(min(left, 0.5))
            return CLOSED

    def finish(self, device, session, key, result):
        with self.changed:
            job = self.pending.get(key) if isinstance(key, str) else None
            if (self.active().get(device) != session or not job or job["device"] != device
                    or not job["taken"] or job["result"] is not None or not isinstance(result, dict)):
                return CLOSED
            job["result"] = result
            self.changed.notify_all()
            return {"ok": True}
