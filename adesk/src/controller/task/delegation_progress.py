from __future__ import annotations

import asyncio
from collections import deque
import json
from pathlib import Path
import time

from ...cli_runner.engine_io import cli_event
from ...cli_runner.progress import AcpProgressTracker, ClaudeProgressTracker, CodexProgressTracker
from ...task import delegation_states
from ... import fileio

POLL_SECONDS = 1.0
EVENTS_SUFFIX = ".events.jsonl"
TRACKERS = dict(codex=CodexProgressTracker, agy=AcpProgressTracker, claude=ClaudeProgressTracker,
                 grok=AcpProgressTracker)
TOOL_TEXT_MAX_CHARS = 80
BODY_TEXT_MAX_CHARS = 2000


class DelegationProgressWatcher:

    def __init__(self, runtime_dir, request, emit, *, poll_seconds=POLL_SECONDS, on_batch_change=None,
                 review_batch=None):
        self.folder = Path(runtime_dir) / "delegation_batches"
        self.request = {key: request.get(key) for key in ("id", "run_id", "model", "effort", "project_root")}
        self.emit = emit
        self.poll_seconds = poll_seconds
        self.on_batch_change = on_batch_change
        self.offsets = {}
        self.done = set()
        self.trackers = {}
        self.batch_snapshots = {}
        self.batch_stamps = {}
        self.review_batch = review_batch
        self.review_events = {}

    def review_activity(self, item_id, attempt):
        last_event, lines = self.review_events.get((item_id, attempt), (None, ()))
        return last_event, tuple(lines)

    @property
    def active(self):
        return [path for path in self._paths() if str(path) not in self.done]

    def _paths(self, pattern="*/*" + EVENTS_SUFFIX):
        try:
            root = self.folder.resolve()
            candidates = list(self.folder.glob(pattern))
        except OSError:
            return []
        paths = []
        for path in candidates:
            try:
                if path.is_file() and path.resolve().is_relative_to(root):
                    paths.append(path)
            except OSError:
                continue
        return sorted(paths)

    def _check_batches(self):
        current, stamps = {}, {}
        for path in self._paths("*.json"):
            key = str(path)
            try:
                info = path.stat()
            except OSError:
                continue
            stamp = (info.st_mtime_ns, info.st_size)
            if self.batch_stamps.get(key) == stamp and key in self.batch_snapshots:
                data = self.batch_snapshots[key]
            else:
                data = fileio.read_json(path)
                if data is None:
                    continue
            current[key] = data
            stamps[key] = stamp
        self.batch_stamps = stamps
        if current == self.batch_snapshots:
            return False
        self.batch_snapshots = current
        return True

    def _item(self, path, item_id):
        batch = self.batch_snapshots.get(str(path.parent.with_name(path.parent.name + ".json")))
        items = batch.get("items") if isinstance(batch, dict) else None
        if not isinstance(items, list):
            return None
        return next((entry for entry in items if isinstance(entry, dict) and entry.get("id") == item_id), None)

    def poll(self):
        return self._publish_poll(*self._read_poll())

    async def poll_off_loop(self):
        return self._publish_poll(*await asyncio.to_thread(self._read_poll))

    def _read_poll(self):
        batch_changed = self._check_batches()
        emitted = []
        for path in self._paths():
            emitted.extend(self._read(path))
        return batch_changed, emitted

    def _publish_poll(self, batch_changed, emitted):
        for event in emitted:
            self.emit(event)
        if batch_changed and self.on_batch_change is not None:
            self.on_batch_change()
        return emitted

    def _read(self, path):
        key = str(path)
        if key in self.done:
            return []
        item_id, _, attempt_text = path.name[:-len(EVENTS_SUFFIX)].rpartition("-")
        if not item_id or not attempt_text.isdigit():
            return []
        attempt = int(attempt_text)
        item = self._item(path, item_id)
        executor = item.get("executor") if isinstance(item, dict) else None
        cli = executor.get("cli") if isinstance(executor, dict) else None
        tracker_type = TRACKERS.get(cli) if isinstance(cli, str) else None
        if tracker_type is None:
            return []
        emitted = []
        offset = self.offsets.get(key, 0)
        try:
            info = path.stat()
            size = info.st_size
            if size < offset:
                offset = 0
                self.trackers.pop(key, None)
            if size > offset:
                with path.open("rb") as stream:
                    stream.seek(offset)
                    data = stream.read()
                end = data.rfind(b"\n")
                if end >= 0:
                    chunk = data[:end + 1]
                    self.offsets[key] = offset + len(chunk)
                    tracker = self.trackers.setdefault(key, tracker_type())
                    model, effort = self._model(executor)
                    review = self.review_batch is not None and path.parent == self.review_batch
                    first = len(emitted)
                    has_event = False
                    for line in chunk.decode("utf-8", errors="replace").splitlines():
                        valid = self._consume(line, tracker, item_id, attempt, model, effort, cli, emitted)
                        has_event = has_event or valid
                    if review and has_event:
                        event_at = time.monotonic() - max(0, time.time() - info.st_mtime)
                        last_event, lines = self.review_events.get((item_id, attempt), (event_at, deque(maxlen=10)))
                        lines.extend((event_at, line) for event in emitted[first:] for line in event["text"].splitlines())
                        self.review_events[item_id, attempt] = max(last_event, event_at), lines
        except OSError:
            return emitted
        current = item.get("attempt")
        if (type(current) is int and attempt < current) or not delegation_states.is_item_running(item):
            self.done.add(key)
            self.trackers.pop(key, None)
        return emitted

    def _model(self, executor):
        model, effort = executor.get("model"), executor.get("effort")
        if isinstance(model, str) and model:
            return model, effort if isinstance(effort, str) and effort else None
        model, effort = self.request.get("model"), self.request.get("effort")
        return (model if isinstance(model, str) and model else None,
                effort if isinstance(effort, str) and effort else None)

    def _consume(self, line, tracker, item_id, attempt, model, effort, cli, emitted):
        try:
            value = json.loads(line)
        except ValueError:
            return False
        if not isinstance(value, dict):
            return False
        for operation, kind, limit in (
                (lambda: tracker.feed(value), "PROGRESS_TEXT", BODY_TEXT_MAX_CHARS),
                (lambda: tracker.activities(value, self.request.get("project_root")),
                 "TOOL_ACTIVITY", TOOL_TEXT_MAX_CHARS)):
            try:
                texts = operation()
            except Exception:
                continue
            for text in texts:
                if not isinstance(text, str) or not text:
                    continue
                if len(text) > limit:
                    text = text[:limit - 1] + "…"
                event = cli_event(kind, run_id=self.request.get("run_id"), request_id=self.request.get("id"),
                                  text=text, item=item_id, attempt=attempt, model=model, effort=effort, cli=cli)
                emitted.append(event)
        return True

    async def run(self, stop):
        while True:
            final_poll = stop.is_set()
            await self.poll_off_loop()
            if final_poll:
                return
            try:
                await asyncio.wait_for(stop.wait(), timeout=self.poll_seconds)
            except asyncio.TimeoutError:
                pass
