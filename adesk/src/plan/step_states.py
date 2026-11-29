import sys


PENDING = "pending"
RUNNING = "running"
QUESTION = "question"
VERIFICATION_PENDING = "verification_pending"
VERIFIED = "verified"
VERIFICATION_FAILED = "verification_failed"
INTERRUPTED = "interrupted"
USER_ACCEPTED = "user_accepted"
SKIPPED = "skipped"

DONE = frozenset({VERIFIED, USER_ACCEPTED})
PASSED = DONE | {SKIPPED}
IN_FLIGHT = frozenset({RUNNING, VERIFICATION_PENDING})

TRANSITIONS = {
    None: {PENDING},
    PENDING: {PENDING, RUNNING, SKIPPED},
    RUNNING: {PENDING, RUNNING, QUESTION, VERIFICATION_PENDING, VERIFIED, INTERRUPTED},
    QUESTION: {PENDING, RUNNING},
    VERIFICATION_PENDING: {PENDING, RUNNING, VERIFICATION_FAILED, VERIFIED, INTERRUPTED, USER_ACCEPTED},
    VERIFIED: {RUNNING, VERIFIED, VERIFICATION_FAILED, USER_ACCEPTED},
    VERIFICATION_FAILED: {PENDING, RUNNING, VERIFIED, USER_ACCEPTED},
    INTERRUPTED: {PENDING, RUNNING, VERIFICATION_FAILED, VERIFIED, USER_ACCEPTED},
    USER_ACCEPTED: {RUNNING, VERIFIED, VERIFICATION_FAILED, USER_ACCEPTED},
    SKIPPED: {PENDING, RUNNING},
}
STATES = frozenset(TRANSITIONS) - {None}


def is_saved_state(value):
    return isinstance(value, str) and (value in STATES or value == "blocked")


def transition(step, target, *, records=None, **fields):
    previous = step.get("state")
    if (previous is not None and not isinstance(previous, str)
            or target not in TRANSITIONS.get(previous, ())):
        if records is None:
            from ..storage.records import RecordLog
            from ..storage.store import user_data_dir

            records = RecordLog(user_data_dir())
        caller = sys._getframe(1)
        location = f"{caller.f_globals['__name__']}.{caller.f_code.co_name}:{caller.f_lineno}"
        records.error("state_transition", f"{location} 단계 상태 {previous!r} → {target!r}")
    step.update(fields)
    step["state"] = target
    return step
