import os
import sys


ENTRY_QUEUED = "queued"
ENTRY_STARTING = "starting"
ENTRY_RUNNING = "running"
ENTRY_CANCELLED = "cancelled"

ENTRY_STATUSES = frozenset({ENTRY_QUEUED, ENTRY_STARTING, ENTRY_RUNNING, ENTRY_CANCELLED})
ENTRY_PENDING = frozenset({ENTRY_QUEUED, ENTRY_STARTING})

ENTRY_TRANSITIONS = {
    None: {ENTRY_QUEUED},
    ENTRY_QUEUED: {ENTRY_STARTING, ENTRY_CANCELLED},
    ENTRY_STARTING: {ENTRY_RUNNING, ENTRY_CANCELLED},
    ENTRY_RUNNING: {ENTRY_CANCELLED},
    ENTRY_CANCELLED: {ENTRY_CANCELLED},
}

STOP_REQUESTS_FILENAME = "stop_requests.json"

BATCH_RUNNING = "running"
BATCH_FINISHED = "finished"
BATCH_STOPPED = "stopped"
BATCH_CANCELLED = "cancelled"

BATCH_STATUSES = frozenset({BATCH_RUNNING, BATCH_FINISHED, BATCH_STOPPED, BATCH_CANCELLED})
BATCH_TERMINAL = frozenset({BATCH_FINISHED, BATCH_STOPPED, BATCH_CANCELLED})

BATCH_TRANSITIONS = {
    None: {BATCH_RUNNING},
    BATCH_RUNNING: {BATCH_FINISHED, BATCH_STOPPED, BATCH_CANCELLED},
    BATCH_FINISHED: {BATCH_RUNNING},
    BATCH_STOPPED: {BATCH_RUNNING},
    BATCH_CANCELLED: {BATCH_RUNNING},
}

ITEM_PENDING = "pending"
ITEM_RUNNING = "running"
ITEM_DONE = "done"
ITEM_RUN_ERROR = "run_error"
ITEM_BOUNDARY_VIOLATION = "boundary_violation"
ITEM_SKIPPED = "skipped"
ITEM_CANCELLED = "cancelled"

ITEM_CLASSES = frozenset({
    ITEM_PENDING, ITEM_RUNNING, ITEM_DONE, ITEM_RUN_ERROR,
    ITEM_BOUNDARY_VIOLATION, ITEM_SKIPPED, ITEM_CANCELLED,
})
ITEM_ACTIVE = frozenset({ITEM_PENDING, ITEM_RUNNING})
ITEM_STOP_TRIGGERS = frozenset({ITEM_BOUNDARY_VIOLATION})
ITEM_BATCH_STOPPED = ITEM_STOP_TRIGGERS | {ITEM_SKIPPED}

ITEM_TRANSITIONS = {
    None: {ITEM_PENDING},
    ITEM_PENDING: {ITEM_RUNNING, ITEM_SKIPPED, ITEM_CANCELLED},
    ITEM_RUNNING: {ITEM_RUNNING, ITEM_DONE, ITEM_RUN_ERROR, ITEM_BOUNDARY_VIOLATION, ITEM_CANCELLED},
    ITEM_DONE: {ITEM_RUNNING},
    ITEM_RUN_ERROR: {ITEM_RUNNING},
    ITEM_BOUNDARY_VIOLATION: {ITEM_RUNNING},
    ITEM_SKIPPED: {ITEM_RUNNING},
    ITEM_CANCELLED: {ITEM_RUNNING},
}

DISPLAY_QUEUED = "queued"
DISPLAY_RUNNING = "running"
DISPLAY_ENDED = "ended"
DISPLAY_RELAYING = "relaying"
RESULT_NOT_RUN = "not_run"

CHILD_DISPLAY_STATUSES = frozenset({DISPLAY_QUEUED, DISPLAY_RUNNING, DISPLAY_ENDED})
RUN_DISPLAY_STATUSES = frozenset({DISPLAY_QUEUED, DISPLAY_RUNNING, DISPLAY_RELAYING})
CLI_DISPLAY_STATUSES = CHILD_DISPLAY_STATUSES | RUN_DISPLAY_STATUSES
CLI_TREE_STATUSES = CLI_DISPLAY_STATUSES | frozenset({"command_wait", "cleanup"})


def is_entry_pending(entry):
    return isinstance(entry, dict) and entry.get("status") in ENTRY_PENDING


def is_entry_running(entry):
    return isinstance(entry, dict) and entry.get("status") == ENTRY_RUNNING


def is_batch_running(batch):
    return isinstance(batch, dict) and batch.get("status") == BATCH_RUNNING


def is_batch_terminal(batch):
    return isinstance(batch, dict) and batch.get("status") in BATCH_TERMINAL


def is_item_active(item):
    return isinstance(item, dict) and item.get("class") in ITEM_ACTIVE


def is_item_running(item):
    return is_item_active(item) and not item.get("ended_at")


def transition_entry(entry, target, *, records=None, **fields):
    return _transition(entry, "status", target, ENTRY_TRANSITIONS, "대화 위임", records, fields)


def transition_batch(batch, target, *, records=None, **fields):
    return _transition(batch, "status", target, BATCH_TRANSITIONS, "위임 묶음", records, fields)


def transition_item(item, target, *, records=None, **fields):
    return _transition(item, "class", target, ITEM_TRANSITIONS, "위임 항목", records, fields)


def _transition(item, key, target, transitions, kind, records, fields):
    previous = item.get(key)
    if (previous is not None and not isinstance(previous, str)
            or target not in transitions.get(previous, ())):
        if records is None:
            from ..storage.records import RecordLog
            from ..storage.store import user_data_dir

            records = RecordLog(os.environ.get("ADESK_DATA_DIR") or user_data_dir())
        caller = sys._getframe(2)
        location = f"{caller.f_globals['__name__']}.{caller.f_code.co_name}:{caller.f_lineno}"
        records.error("state_transition", f"{location} {kind} 상태 {previous!r} → {target!r}")
    item.update(fields)
    item[key] = target
    return item
