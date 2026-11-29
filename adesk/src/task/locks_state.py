from __future__ import annotations


def all_locks(state):
    return state.get("locks") or []


def has_locks(state):
    return bool(state.get("locks"))


def set_locks(state, locks):
    state["locks"] = locks
