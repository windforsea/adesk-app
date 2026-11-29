from __future__ import annotations

import asyncio



class ControllerBackgroundMixin:

    def run_loop(self):
        try:
            self.loop.run_forever()
        finally:
            self.loop_watch.stop()
            jobs = self.parts.plan_review.cancel_review_jobs()
            if jobs:
                self.loop.run_until_complete(asyncio.gather(*jobs, return_exceptions=True))

    def record_loop_stall(self, summary):
        self.store.records.error("loop_stall", summary, project_root=self.root)
