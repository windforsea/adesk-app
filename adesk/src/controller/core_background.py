from __future__ import annotations

import asyncio

from ..storage.store import store_records


class ControllerBackgroundMixin:

    def run_loop(self):
        try:
            self.loop.run_forever()
        finally:
            self.loop_watch.stop()
            self.parts.chat.cancel_schedule_timers()
            jobs = [*self.parts.plan_review.cancel_review_jobs(), *self.parts.usage.cancel_check_watch()]
            if jobs:
                self.loop.run_until_complete(asyncio.gather(*jobs, return_exceptions=True))

    def record_loop_stall(self, summary):
        store_records(self.store).error("loop_stall", summary, project_root=self.root)
