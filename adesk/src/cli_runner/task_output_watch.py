from __future__ import annotations

from ..texts import server_text
import asyncio
import time
import uuid


class TaskOutputWatch:
    def __init__(self, runner, request, on_event):
        self.runner, self.request, self.on_event = runner, request, on_event
        self.seconds = runner.task_no_output_alert_seconds
        self.last_output_at = None
        self.alerted = False

    def touch(self):
        self.last_output_at = time.monotonic()
        self.alerted = False
        record = self.runner._active_processes.get(self.request["id"])
        if record is not None:
            record["last_output_at"] = self.last_output_at

    def emit(self, event):
        if event["type"] == "PROCESS_STARTED":
            self.touch()
        if self.on_event:
            self.on_event(event)

    async def run(self):
        while True:
            await asyncio.sleep(min(1, self.seconds / 4))
            record = self.runner._active_processes.get(self.request["id"])
            if not record or self.last_output_at is None or self.alerted:
                continue
            process, live = record.get("process"), record.get("live_input")
            if (process is None or process.poll() is not None or record.get("cleanup_pending")
                    or live is not None and live.closing):
                continue
            silent_seconds = time.monotonic() - self.last_output_at
            if silent_seconds >= self.seconds:
                self.alerted = True
                self.emit(dict(type="TASK_NO_OUTPUT", event_id=uuid.uuid4().hex,
                               request_id=self.request["id"], run_id=self.request["run_id"],
                               silent_seconds=silent_seconds,
                               text=server_text(None, "cli_task_no_output", seconds=self.seconds)))
