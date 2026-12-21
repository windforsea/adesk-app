import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, contextmanager
import contextvars
import logging
import threading

from ...conversation import session_resume
from ...conversation.basics import all_messages, all_requests
from ...identity import CLI_PROVIDERS, canonical_ai
from ...plan.lifecycle import CLOSED
from ...plan.proposals_state import all_proposals
from ...project.rooms_state import all_rooms
from ...storage.store_settings import setting_value
from ...conversation import request_states
from ...cli_runner import session_cleanup
from ..task.wave_run import delegated_sessions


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


def discarded_sessions(previous, current, retained=None):
    if retained is None:
        retained = {sid for _, sid in _session_records(current)}
    return {(canonical_ai(agent), sid) for agent, sid in _session_records(previous)
            if sid not in retained}


def relay_targets(state):
    relays = [task for task in all_requests(state) if task.get("task_relay")]
    if not relays:
        return {}
    proposals = {p["id"]: p for p in all_proposals(state) if p.get("plan_lifecycle", {}).get("state") not in CLOSED}
    rooms = {r["id"]: r for r in all_rooms(state)}
    pending = {m.get("request_id") for m in all_messages(state) if m.get("relay_pending")}
    targets = {}
    for task in relays:
        if task.get("status") not in request_states.ACTIVE and task["id"] not in pending:
            continue
        proposal = proposals.get(task.get("proposal_id"))
        room = rooms.get(task.get("room_id"))
        if not proposal or not room or not proposal.get("agent_id") or not proposal.get("model"):
            continue
        slot = session_resume.session_slot(proposal["agent_id"], proposal["model"])
        record = session_resume.get_record(room, slot, proposal["model"])
        if record:
            targets[("relay", task["id"])] = (room["id"], record["session_id"])
    return targets


def closed_plan_sessions(previous, current, retained=None):
    before = {p["id"]: p for p in all_proposals(previous)}
    pc_id = setting_value(current, "pc_id")
    if retained is None:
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


def _accepted_steps(state, proposal_ids=None):
    accepted = {}
    for message in all_messages(state):
        result = message.get("plan_result")
        if (isinstance(result, dict) and result.get("review") == "accepted"
                and (proposal_ids is None or result.get("proposal_id") in proposal_ids)):
            accepted[message.get("id")] = (result.get("proposal_id"), frozenset(result.get("steps") or ()))
    return accepted


def wave_session_requests(previous, current):
    waves = [r for r in all_requests(current) if r.get("kind") == "task" and r.get("wave_delegated")]
    if not waves:
        return set(), set()
    before = {p["id"]: p for p in all_proposals(previous)}
    earlier = {r["id"]: r for r in all_requests(previous)}
    closed = {p["id"] for p in all_proposals(current) if p["id"] in before
              and (before[p["id"]].get("plan_lifecycle") or {}).get("state") not in CLOSED
              and (p.get("plan_lifecycle") or {}).get("state") in CLOSED}
    old_accepted = _accepted_steps(previous)
    wave_proposals = {r.get("proposal_id") for r in waves}
    accepted = [value for key, value in _accepted_steps(current, wave_proposals).items() if key not in old_accepted]
    ended = {(r["agent_id"], r["id"]) for r in waves if r.get("proposal_id") in closed or any(
        proposal_id == r.get("proposal_id") and steps & set(r.get("wave_steps") or ())
        for proposal_id, steps in accepted)}
    for request in waves:
        old = earlier.get(request["id"])
        if (request.get("status") == request_states.CANCELLED and old is not None
                and old.get("status") != request_states.CANCELLED):
            ended.add((request["agent_id"], request["id"]))
    active = {(r["agent_id"], r["id"]) for r in waves if r.get("status") in request_states.ACTIVE}
    return ended - active, active


class SessionDiscardMixin:
    def init_session_usage(self):
        self.session_usage_lock = threading.Lock()
        self.active_session_ids = set()
        self.session_users = {}
        self.session_waiters = {}
        self.delegated_sessions_cleaned = set()
        self.session_cleanup_executor = None

    def initialize_session_cleanup(self):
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

    def _sync_connections(self, previous, current, discarded):
        pool = getattr(self.core.runner, "connections", None)
        if not pool:
            return
        rooms = {r["id"]: r for r in all_rooms(current)}
        cleared = {record["session_id"] for room in all_rooms(previous)
                   for slot in rooms.get(room["id"], {}).get("chat_session_cleared", [])
                   for record in session_resume.slot_records(room, slot)}
        for engine, sid in discarded:
            pool.discard_session(engine, sid, reset=sid in cleared)
        before = relay_targets(previous)
        after = relay_targets(current)
        for token, target in before.items():
            if after.get(token) != target:
                pool.release(token)
        for token, (room, sid) in after.items():
            if before.get(token) != (room, sid):
                pool.reserve(self.core.root, room, token, session_id=sid)

    def queue_session_cleanup(self, previous, current):
        with self.session_usage_lock:
            retained = {sid for _, sid in _session_records(current)}
            discarded = [(engine, sid) for engine, sid in sorted(
                         discarded_sessions(previous, current, retained)
                         | closed_plan_sessions(previous, current, retained))
                         if sid not in self.active_session_ids]
        self._sync_connections(previous, current, discarded)
        for engine, session_id in discarded:
            self.session_cleanup_executor.submit(self._cleanup_discarded_session, engine, session_id)
        try:
            ended, active = wave_session_requests(previous, current)
        except (KeyError, TypeError, AttributeError):
            logger.exception("위임 세션 정리 대상 수집 실패")
            return
        if ended:
            self.session_cleanup_executor.submit(
                self._cleanup_delegated_sessions, self.core.store, self.core.root, ended, active, retained)

    def _cleanup_delegated_sessions(self, store, root, ended, active, retained):
        def sessions(requests):
            found = set()
            for agent_id, request_id in sorted(requests):
                try:
                    found |= delegated_sessions(store.runtime_dir(root, agent_id, request_id))
                except (OSError, ValueError):
                    logger.warning("위임 세션 목록을 읽지 못했습니다: %s", request_id)
            return found

        try:
            kept = {sid for _, sid in sessions(active)} | retained
            for cli, session_id in sorted(sessions(ended)):
                engine = CLI_PROVIDERS.get(cli)
                if engine is None or session_id in kept or session_id in self.delegated_sessions_cleaned:
                    continue
                self.delegated_sessions_cleaned.add(session_id)
                self._cleanup_discarded_session(engine, session_id)
        except Exception:
            logger.exception("위임 세션 정리 실패")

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
