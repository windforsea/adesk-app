import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, contextmanager
import contextvars
import logging
import threading

from ...conversation import session_resume
from ...identity import canonical_ai
from ...plan.lifecycle import CLOSED
from ...plan.proposals_state import all_proposals
from ...project.rooms_state import all_rooms
from ...storage.store_settings import setting_value
from ...cli_runner import session_cleanup


logger = logging.getLogger(__name__)
SESSION_WAIT_SECONDS = 120.0
OWN_HOLDS = contextvars.ContextVar("adesk_own_session_holds", default=())


class SessionWaitTimeout(RuntimeError):
    pass


def _wake(waiters):
    for loop, future in waiters:
        try:
            loop.call_soon_threadsafe(lambda f=future: f.done() or f.set_result(None))
        except RuntimeError:
            pass


@asynccontextmanager
async def relay_session(controller, task, proposal, *, own=True):
    probe = dict(kind="task_relay", room_id=task["room_id"],
                 agent_id=proposal["agent_id"], model=proposal["model"], effort=proposal["effort"],
                 project_root=controller.core.root)
    plan = session_resume.plan_call(controller.core.snapshot(), probe, probe["model"], probe["effort"], {},
                                    slot=controller.session_slot(probe))
    session_id = plan.get("session_id") if plan["mode"] == "resume" else None
    claimed = await controller.claim_session(session_id, own=own)
    try:
        yield claimed or not session_id
    finally:
        if claimed:
            controller.release_session(session_id)


def _session_records(state):
    pc_id = setting_value(state, "pc_id")
    for room in all_rooms(state):
        if room.get("deleted_at") is not None:
            continue
        for agent_id, record in session_resume.all_records(room):
            if pc_id and record.get("pc_id") != pc_id:
                continue
            session_id = record.get("session_id")
            if session_id:
                yield agent_id.split("#", 1)[0], session_id


def discarded_sessions(previous, current):
    retained = {sid for _, sid in _session_records(current)}
    return {(canonical_ai(agent), sid) for agent, sid in _session_records(previous)
            if sid not in retained}


def closed_plan_sessions(previous, current):
    before = {p["id"]: p for p in all_proposals(previous)}
    pc_id = setting_value(current, "pc_id")
    retained = {sid for _, sid in _session_records(current)}
    sessions = set()
    for proposal in all_proposals(current):
        old = before.get(proposal["id"])
        if (old is None or old.get("plan_lifecycle", {}).get("state") in CLOSED
                or proposal.get("plan_lifecycle", {}).get("state") not in CLOSED):
            continue
        for record in proposal.get("plan_sessions", []):
            if (not record["shared"] and (not pc_id or record["pc_id"] == pc_id)
                    and record["session_id"] not in retained):
                sessions.add((record["engine"], record["session_id"]))
    return sessions


class SessionDiscardMixin:
    def initialize_session_cleanup(self):
        self.session_usage_lock = threading.Lock()
        self.active_session_ids = set()
        self.session_users = {}
        self.session_waiters = {}
        self.session_cleanup_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="session-cleanup")
        return self.session_cleanup_executor

    def acquire_session(self, session_id):
        if session_id:
            with self.session_usage_lock:
                self.session_users[session_id] = self.session_users.get(session_id, 0) + 1
                self.active_session_ids.add(session_id)

    def release_session(self, session_id):
        if session_id:
            with self.session_usage_lock:
                remaining = self.session_users[session_id] - 1
                if remaining:
                    self.session_users[session_id] = remaining
                else:
                    self.session_users.pop(session_id)
                    self.active_session_ids.discard(session_id)
            self.wake_session_waiters(session_id)

    def wake_session_waiters(self, session_id):
        with self.session_usage_lock:
            waiters = list(self.session_waiters.get(session_id, ()))
        _wake(waiters)

    async def claim_session(self, session_id, *, own=True, timeout=None):
        if not session_id:
            return False
        loop = asyncio.get_running_loop()
        deadline = loop.time() + (SESSION_WAIT_SECONDS if timeout is None else timeout)
        holds = OWN_HOLDS.get() if own else ()
        while True:
            waiter = (loop, loop.create_future())
            with self.session_usage_lock:
                ignored = sum(hold.ended_uses(session_id) for hold in holds)
                if self.session_users.get(session_id, 0) <= ignored:
                    self.session_users[session_id] = self.session_users.get(session_id, 0) + 1
                    self.active_session_ids.add(session_id)
                    return True
                remaining = deadline - loop.time()
                if remaining <= 0:
                    return False
                self.session_waiters.setdefault(session_id, set()).add(waiter)
            try:
                await asyncio.wait({waiter[1]}, timeout=remaining)
            finally:
                with self.session_usage_lock:
                    waiters = self.session_waiters.get(session_id, set())
                    waiters.discard(waiter)
                    if not waiters:
                        self.session_waiters.pop(session_id, None)

    @contextmanager
    def using_session(self, session_id):
        self.acquire_session(session_id)
        try:
            yield
        finally:
            self.release_session(session_id)

    def queue_session_cleanup(self, previous, current):
        with self.session_usage_lock:
            discarded = [(engine, sid) for engine, sid in sorted(
                         discarded_sessions(previous, current) | closed_plan_sessions(previous, current))
                         if sid not in self.active_session_ids]
        for engine, session_id in discarded:
            self.session_cleanup_executor.submit(self._cleanup_discarded_session, engine, session_id)

    def _cleanup_discarded_session(self, engine, session_id):
        with self.session_usage_lock:
            if session_id in self.active_session_ids:
                return
        try:
            warning = session_cleanup.cleanup_task_session(engine, session_id)
            if warning:
                logger.warning("버려진 %s 세션 %s 정리 경고: %s", engine, session_id, warning)
        except Exception:
            logger.exception("버려진 %s 세션 %s 정리 실패", engine, session_id)

    def flush_session_cleanup(self, timeout=None):
        self.session_cleanup_executor.submit(lambda: None).result(timeout=timeout)
