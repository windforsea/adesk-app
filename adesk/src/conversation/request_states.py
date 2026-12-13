QUEUED = "queued"
RUNNING = "running"
COMPLETED = "completed"
FAILED = "failed"
CANCELLED = "cancelled"
INTERRUPTED = "interrupted"
QUESTION = "question"

STATUSES = frozenset({QUEUED, RUNNING, COMPLETED, FAILED, CANCELLED, INTERRUPTED, QUESTION})
ACTIVE = frozenset({QUEUED, RUNNING})
CHAT_RESUMABLE = frozenset({FAILED, CANCELLED, INTERRUPTED})
CHAT_TERMINAL = CHAT_RESUMABLE | {COMPLETED}
COLLECTABLE = frozenset({COMPLETED, FAILED, CANCELLED, INTERRUPTED})
ROOM_PRUNABLE = frozenset({COMPLETED, FAILED, CANCELLED})
ROOM_RESUMABLE = frozenset({FAILED, CANCELLED})

REQUEST_TRANSITIONS = {
    None: ACTIVE,
    QUEUED: {RUNNING, COMPLETED, FAILED, CANCELLED, INTERRUPTED},
    RUNNING: {RUNNING, COMPLETED, FAILED, CANCELLED, INTERRUPTED, QUESTION},
    COMPLETED: {COMPLETED, FAILED, CANCELLED},
    FAILED: {COMPLETED, FAILED, CANCELLED},
    CANCELLED: {COMPLETED, FAILED, CANCELLED},
    INTERRUPTED: {COMPLETED, FAILED, CANCELLED},
    QUESTION: {FAILED},
}

RUN_TRANSITIONS = {
    None: ACTIVE,
    QUEUED: {RUNNING, COMPLETED, FAILED, CANCELLED, INTERRUPTED},
    RUNNING: {RUNNING, COMPLETED, FAILED, CANCELLED, INTERRUPTED, QUESTION},
    COMPLETED: {FAILED},
    FAILED: {FAILED, QUEUED},
    CANCELLED: {FAILED, QUEUED, CANCELLED},
    INTERRUPTED: {FAILED, QUEUED},
    QUESTION: {FAILED},
}


def transition_request(request, target, *, records=None, **fields):
    return _transition(request, target, REQUEST_TRANSITIONS, "요청", records, fields)


def transition_run(run, target, *, records=None, **fields):
    return _transition(run, target, RUN_TRANSITIONS, "실행", records, fields)


def _transition(item, target, transitions, kind, records, fields):
    from ..storage.records import record_unexpected_transition

    record_unexpected_transition(item.get("status"), target, transitions, kind, records, caller_depth=2)
    item.update(fields)
    item["status"] = target
    return item
