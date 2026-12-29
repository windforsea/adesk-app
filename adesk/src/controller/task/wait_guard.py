# -*- coding: utf-8 -*-
from __future__ import annotations

from copy import deepcopy

from ...conversation.basics import all_requests
from ...plan.proposals_state import all_proposals, find_proposal
from ...storage.state_copy import copy_state
from ...storage.store_validation import COLLECTIONS
from ...storage.store_settings import get_settings
from ...texts import server_text

ROOT_CHANGED = "task_wait_root_changed"
REMOVED = "task_wait_removed"
RAN = "task_wait_ran"
STATUS = "task_wait_status"
APPROVAL = "task_wait_approval"
QUESTION = "task_wait_question"
PROGRESS = "task_wait_progress"
LOCKED = "task_wait_locked"

_FIELDS = (
    (("status", "plan_lifecycle"), STATUS),
    (("approval_id",), APPROVAL),
    (("task_question",), QUESTION),
    (("plan_progress",), PROGRESS),
)
_KEYED = tuple(name for name in COLLECTIONS if name != "locks")
_MISSING = object()


def _watch(state, proposal_id):
    proposal = find_proposal(state, proposal_id)
    return dict(
        proposal=None if proposal is None else {k: proposal.get(k) for keys, _ in _FIELDS for k in keys}
        | {"run_id": proposal.get("run_id")},
        requests={r["id"]: r.get("status") for r in all_requests(state) if r.get("proposal_id") == proposal_id})


def _reason(before, after):
    if before == after:
        return None
    if after["proposal"] is None:
        return REMOVED
    if before["proposal"] is None or before["requests"] != after["requests"] \
            or before["proposal"]["run_id"] != after["proposal"]["run_id"]:
        return RAN
    return next((text for keys, text in _FIELDS
                 if any(before["proposal"][k] != after["proposal"][k] for k in keys)), None)


def _merge_fields(target, base, latest, skip=(), nested=False):
    conflicts = []
    for key in (set(base) | set(latest)) - set(skip):
        old, new, mine = base.get(key, _MISSING), latest.get(key, _MISSING), target.get(key, _MISSING)
        if new == old:
            continue
        if nested and all(isinstance(v, dict) for v in (old, new, mine)):
            conflicts += [f"{key}.{name}" for name in _merge_fields(mine, old, new)]
        elif mine != old:
            if mine != new:
                conflicts.append(key)
        elif new is _MISSING:
            del target[key]
        else:
            target[key] = deepcopy(new)
    return conflicts


def merge(target, base, latest):
    for name in _KEYED:
        old = {item["id"]: item for item in base[name]}
        mine = {item["id"]: item for item in target[name]}
        for item in latest[name]:
            if item["id"] not in old:
                if item["id"] not in mine:
                    target[name].append(deepcopy(item))
            elif item["id"] in mine:
                _merge_fields(mine[item["id"]], old[item["id"]], item)
        kept = {item["id"] for item in latest[name]}
        target[name][:] = [item for item in target[name]
                           if item["id"] in kept or item["id"] not in old or item != old[item["id"]]]
    return _merge_fields(target, base, latest, skip=(*_KEYED, "revision"), nested=True)


_SUPPLIED = ("path_check", "plan_step_reviews", "wave_candidates")


def _plan_view(state, match):
    proposals = [{k: v for k, v in p.items() if k not in _SUPPLIED} for p in all_proposals(state) if match(p)]
    ids = {p["id"] for p in proposals}
    return proposals, [r for r in all_requests(state) if r.get("proposal_id") in ids]


def catch_up(candidate, base, latest, match, message):
    if _plan_view(base, match) != _plan_view(latest, match) or "locks" in merge(candidate, base, latest):
        raise ValueError(message)


def check_plan(base, latest, proposal_id):
    reason = _reason(_watch(base, proposal_id), _watch(latest, proposal_id))
    if reason:
        raise ValueError(server_text(get_settings(latest), reason))


def settle(candidate, base, latest, proposal_id):
    check_plan(base, latest, proposal_id)
    if "locks" in merge(candidate, base, latest):
        raise ValueError(server_text(get_settings(latest), LOCKED))


async def wait(controller, candidate, proposal_id, awaitable):
    root, base = controller.root, copy_state(controller.state)
    result = await awaitable
    if controller.root != root:
        raise ValueError(server_text(get_settings(controller.state), ROOT_CHANGED))
    settle(candidate, base, controller.state, proposal_id)
    return result
