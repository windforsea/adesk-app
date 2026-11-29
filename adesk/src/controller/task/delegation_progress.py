from __future__ import annotations

import asyncio
import json
from pathlib import Path
import uuid

from ...cli_runner.progress import AcpProgressTracker, ClaudeProgressTracker, CodexProgressTracker
from ..cli_runs.listing import delegation_item_running
from ... import fileio

POLL_SECONDS = 1.0
EVENTS_SUFFIX = ".events.jsonl"
TRACKERS = dict(codex=CodexProgressTracker, agy=AcpProgressTracker, claude=ClaudeProgressTracker)
TOOL_TEXT_MAX_CHARS = 80
BODY_TEXT_MAX_CHARS = 2000


class DelegationProgressWatcher:

    def __init__(self, runtime_dir, request, emit, *, poll_seconds=POLL_SECONDS, on_batch_change=None):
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

    @property
    def active(self):
        return [path for path in self._paths() if str(path) not in self.done]

    def _paths(self):
        try:
            root = self.folder.resolve()
            candidates = list(self.folder.glob("*/*" + EVENTS_SUFFIX))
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

    def _batch_paths(self):
        try:
            root = self.folder.resolve()
            candidates = list(self.folder.glob("*.json"))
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
        for path in self._batch_paths():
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
            size = path.stat().st_size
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
                    for line in chunk.decode("utf-8", errors="replace").splitlines():
                        self._consume(line, tracker, item_id, attempt, model, effort, emitted)
        except OSError:
            return emitted
        current = item.get("attempt")
        if (type(current) is int and attempt < current) or not delegation_item_running(item):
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

    def _consume(self, line, tracker, item_id, attempt, model, effort, emitted):
        try:
            value = json.loads(line)
        except ValueError:
            return
        if not isinstance(value, dict):
            return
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
                event = dict(type=kind, event_id=uuid.uuid4().hex, run_id=self.request.get("run_id"),
                             request_id=self.request.get("id"), text=text, item=item_id, attempt=attempt,
                             model=model, effort=effort)
                emitted.append(event)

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
