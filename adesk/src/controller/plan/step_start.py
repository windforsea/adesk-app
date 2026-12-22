from ...texts import server_text
import asyncio

from ...storage.store import StoreError, store_records
from ..task.delegation_progress import DelegationProgressWatcher
from .retry import PlanRetryMixin


class PlanStepsPart(PlanRetryMixin):
    PART_DEPENDENCIES = ("cli_runs", "rooms", "task_execution", "usage")

    def __init__(self, core, parts):
        self.core = core
        self.parts = parts

    async def ensure_plan_file(self, state, proposal):
        from . import sync as plan_sync
        synced = plan_sync.apply(state, proposal)
        if synced["reason"]:
            raise ValueError(await plan_sync.fail(self, proposal["id"], synced))

    def make_delegation_watcher(self, request, runtime_dir, on_event):
        return DelegationProgressWatcher(runtime_dir, request, on_event,
                                         on_batch_change=self.parts.cli_runs.emit_cli_runs)

    async def run_task_progress(self, request, prompt, profile, runtime_dir, on_event, root,
                                delegation_watcher=None):
        if delegation_watcher is None:
            delegation_watcher = self.make_delegation_watcher(request, runtime_dir, on_event)
        stop = asyncio.Event()
        watcher = asyncio.create_task(delegation_watcher.run(stop)) if delegation_watcher else None
        try:
            return await self.core.runner.run_task(request, prompt, profile, runtime_dir, on_event, root)
        finally:
            stop.set()
            if watcher:
                try:
                    await watcher
                except (OSError, ValueError, StoreError) as exc:
                    store_records(self.core.store).error("plan_delegate_progress_failed",
                        server_text(None, "plan_delegate_progress_failed", detail=exc), project_root=root)
