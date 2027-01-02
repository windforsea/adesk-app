from __future__ import annotations

from copy import deepcopy
from datetime import datetime
import os

from ..conversation.basics import now_iso
from ..identity import CLI_NAMES, canonical_ai
from ..storage.store import normalize_project_root
from ..storage.store_settings import get_settings
from ..texts import server_text
from . import lifecycle as plan_lifecycle
from .proposals_state import all_proposals, find_proposal

QUEUE_STATUSES = ("waiting", "checking", "held", "reapproval")
QUIET_QUEUE_STATUSES = ("waiting", "checking")
EXECUTOR_CHOICES = ("first", "second", "direct")
QUEUE_FIELDS = frozenset(("order_at", "after_proposal_id", "status", "hold_reason", "approval_input", "exhausted"))
EXHAUSTED_FIELDS = frozenset(("cli", "model", "resets_at", "kind", "target_step"))
APPROVAL_INPUT_FIELDS = frozenset((
    "executor",
    "plan_selections",
    "approval_note",
    "wave_enabled",
    "wave_executors",
    "wave_step_keys",
))


def is_queued(proposal):
    return (isinstance(proposal, dict)
            and proposal.get("status") == "pending"
            and isinstance(proposal.get("queue"), dict))


def needs_plan_decision(proposal):
    if not isinstance(proposal, dict) or proposal.get("status") != "pending":
        return False
    queue = proposal.get("queue")
    if not isinstance(queue, dict):
        return True
    return queue.get("status") not in QUIET_QUEUE_STATUSES


def is_open_plan(proposal):
    if not isinstance(proposal, dict):
        return False
    lifecycle = (proposal.get("plan_lifecycle") or {}).get("state")
    return bool(
        proposal.get("plan_path")
        and proposal.get("approval_id")
        and not proposal.get("deleted_at")
        and proposal.get("status") not in ("pending", "rejected", "superseded")
        and lifecycle not in plan_lifecycle.CLOSED
        and (proposal.get("status") != "cancelled" or lifecycle == "question")
    )


def open_plans(state):
    return [proposal for proposal in all_proposals(state) if is_open_plan(proposal)]


def _approved_sort_key(proposal):
    return (
        proposal.get("approved_at") or proposal.get("updated_at") or proposal.get("created_at") or "",
        proposal.get("created_at") or "",
        proposal.get("id") or "",
    )


def active_plan(state):
    return _preferred_plan(open_plans(state))


def _preferred_plan(opened):
    if not opened:
        return None
    running = [proposal for proposal in opened if proposal.get("status") == "running"]
    candidates = running or opened
    return max(candidates, key=_approved_sort_key)


def queued_proposals(state):
    items = [
        (index, proposal) for index, proposal in enumerate(all_proposals(state))
        if is_queued(proposal)
    ]
    items.sort(key=lambda pair: (pair[1]["queue"].get("order_at") or "", pair[0]))
    return [proposal for _, proposal in items]


def head_proposal(state):
    items = queued_proposals(state)
    return items[0] if items else None


def has_wait_target(state, *, exclude_id=None):
    return _default_after_id(state, exclude_id) is not None


def queue_position(state, proposal_id):
    for index, proposal in enumerate(queued_proposals(state), start=1):
        if proposal.get("id") == proposal_id:
            return index
    return None


def resolve_after_proposal(state, proposal_id):
    target = find_proposal(state, proposal_id)
    if target is None or target.get("status") != "superseded":
        return target
    plan_path = target.get("plan_path")
    if not plan_path:
        return target
    norm_path = os.path.normcase(plan_path)
    root = normalize_project_root(target.get("project_root", ""))
    matches = [
        (index, proposal) for index, proposal in enumerate(all_proposals(state))
        if isinstance(proposal, dict)
        and proposal.get("plan_path")
        and os.path.normcase(proposal["plan_path"]) == norm_path
        and normalize_project_root(proposal.get("project_root", "")) == root
        and proposal.get("status") != "superseded"
    ]
    if not matches:
        return target
    return max(matches, key=lambda pair: (pair[1].get("created_at") or "", pair[0]))[1]


def _default_after_id(state, exclude_id=None):
    current = find_proposal(state, exclude_id)
    path = os.path.normcase(current["plan_path"]) if current and current.get("plan_path") else None

    def same_plan(item):
        return bool(item and item.get("plan_path") and os.path.normcase(item["plan_path"]) == path
                    and normalize_project_root(item["project_root"]) == normalize_project_root(current["project_root"]))

    excluded = {exclude_id}
    if path:
        excluded.update(p["id"] for p in all_proposals(state) if same_plan(p))
    others = [p for p in queued_proposals(state) if p.get("id") not in excluded]
    if others:
        if any(p["queue"]["after_proposal_id"] in excluded for p in others):
            return None
        return others[0]["queue"]["after_proposal_id"]
    active = _preferred_plan([p for p in open_plans(state) if p.get("id") not in excluded])
    return active["id"] if active else None


def enqueue(state, proposal_id, approval_input=None, *, now=None):
    target = find_proposal(state, proposal_id)
    settings = get_settings(state)
    if target is None or target.get("status") != "pending":
        raise ValueError(server_text(settings, "plan_review_pending_latest"))
    existing = target.get("queue")
    if isinstance(existing, dict):
        order_at = existing["order_at"]
        after_id = existing["after_proposal_id"]
    else:
        after_id = _default_after_id(state, exclude_id=proposal_id)
        if not after_id:
            raise ValueError(server_text(settings, "plan_queue_no_active_plan"))
        order_at = now or now_iso()
    stamp = now or now_iso()
    entry = {
        "order_at": order_at,
        "after_proposal_id": after_id,
        "status": "waiting",
        "hold_reason": None,
        "approval_input": deepcopy(approval_input) if isinstance(approval_input, dict) else None,
    }
    validate_queue(entry)
    target["queue"] = entry
    target["updated_at"] = stamp
    return target, queue_position(state, proposal_id)


def cancel(state, proposal_id, *, now=None):
    target = find_proposal(state, proposal_id)
    settings = get_settings(state)
    if target is None or target.get("status") != "pending":
        raise ValueError(server_text(settings, "plan_review_pending_latest"))
    if not isinstance(target.get("queue"), dict):
        return target, False
    saved = target["queue"].get("approval_input") or {}
    if "approval_note" in saved:
        target["approval_note"] = saved["approval_note"]
    target.pop("queue", None)
    target["updated_at"] = now or now_iso()
    return target, True


def hold(state, proposal_id, reason, *, now=None):
    target = find_proposal(state, proposal_id)
    if target is None or not is_queued(target):
        return None
    target["queue"]["status"] = "held"
    target["queue"]["hold_reason"] = str(reason) if reason else None
    target["updated_at"] = now or now_iso()
    return target


def begin_check(state, proposal_id, *, now=None):
    return _set_check_status(state, proposal_id, "checking", now)


def return_to_waiting(state, proposal_id, *, now=None):
    return _set_check_status(state, proposal_id, "waiting", now)


def _set_check_status(state, proposal_id, status, now):
    target = find_proposal(state, proposal_id)
    if target is None or not is_queued(target):
        return None
    target["queue"]["status"] = status
    target["queue"]["hold_reason"] = None
    target["updated_at"] = now or now_iso()
    return target


def exhausted_entries(proposal):
    queue = (proposal or {}).get("queue") or {}
    entries = queue.get("exhausted")
    return [deepcopy(item) for item in entries if isinstance(item, dict) and item.get("cli")] if isinstance(entries, list) else []


def merge_exhausted(existing, added):
    merged = []
    seen = set()
    for source in (existing or (), added or ()):
        for item in source:
            if not isinstance(item, dict) or not item.get("cli"):
                continue
            entry = plan_lifecycle.exhaustion_entry(item["cli"], item.get("model"), item, item.get("target_step"))
            key = (entry["cli"], entry["model"], entry["resets_at"], entry["kind"])
            if key not in seen:
                seen.add(key)
                merged.append(entry)
    return merged


def record_exhausted(proposal, agent_id, model, exhaustion):
    if not is_queued(proposal) or not isinstance(exhaustion, dict) or not exhaustion or not agent_id:
        return False
    try:
        cli = CLI_NAMES.get(canonical_ai(agent_id))
    except ValueError:
        return False
    if not cli:
        return False
    item = plan_lifecycle.exhaustion_entry(cli, model, exhaustion)
    existing = proposal["queue"].get("exhausted") or []
    merged = merge_exhausted(existing, (item,))
    if merged == existing:
        return False
    proposal["queue"]["exhausted"] = merged
    return True


def retarget_after(state, proposal_id):
    if not isinstance(proposal_id, str) or not proposal_id:
        return 0
    updated = 0
    for proposal in queued_proposals(state):
        if proposal.get("id") == proposal_id:
            continue
        if proposal["queue"].get("after_proposal_id") != proposal_id:
            proposal["queue"]["after_proposal_id"] = proposal_id
            updated += 1
    return updated


def clear_queue(proposal):
    return isinstance(proposal, dict) and proposal.pop("queue", None) is not None


def after_terminal_reason(state, proposal):
    queue = (proposal or {}).get("queue") or {}
    after = resolve_after_proposal(state, queue.get("after_proposal_id"))
    if after is None or after.get("deleted_at") or after.get("status") == "superseded":
        return None, "plan_queue_hold_after_missing"
    lifecycle = (after.get("plan_lifecycle") or {}).get("state")
    if lifecycle == "discarded":
        return after, "plan_queue_hold_after_discarded"
    if after.get("status") == "rejected":
        return after, "plan_queue_hold_after_cancelled"
    if after.get("status") == "cancelled" and lifecycle != "question":
        return after, "plan_queue_hold_after_cancelled"
    return after, None


def recover_after_restart(state, *, now=None):
    settings = get_settings(state)
    changed = False
    stamp = now or now_iso()
    for proposal in queued_proposals(state):
        queue = proposal["queue"]
        status = queue.get("status")
        if status == "checking":
            hold(state, proposal["id"], server_text(settings, "plan_queue_hold_restart_checking"), now=stamp)
            changed = True
        elif status == "waiting":
            after = resolve_after_proposal(state, queue.get("after_proposal_id"))
            if after is None or not is_open_plan(after):
                hold(state, proposal["id"], server_text(settings, "plan_queue_hold_restart_finished"), now=stamp)
                changed = True
    return changed


def transfer_reapproval(old, new):
    queue = old.pop("queue", None)
    if not isinstance(queue, dict):
        return None
    moved = {
        "order_at": queue["order_at"],
        "after_proposal_id": queue["after_proposal_id"],
        "status": "reapproval",
        "hold_reason": None,
        "approval_input": None,
    }
    new["queue"] = moved
    return moved


def _valid_custom_executor(value):
    return (isinstance(value, dict)
            and set(value) == {"cli", "model", "effort"}
            and all(isinstance(value.get(key), str) and value[key].strip() for key in ("cli", "model", "effort")))


def _valid_executor(value):
    return value is None or value in EXECUTOR_CHOICES or _valid_custom_executor(value)


def _valid_wave_executor(value):
    return value in ("first", "second") or _valid_custom_executor(value)


def _valid_approval_input(value):
    if value is None:
        return True
    if not isinstance(value, dict) or set(value) - APPROVAL_INPUT_FIELDS:
        return False
    if "executor" in value and not _valid_executor(value["executor"]):
        return False
    if "plan_selections" in value:
        selections = value["plan_selections"]
        if not isinstance(selections, dict) or any(not isinstance(k, str) or not k for k in selections):
            return False
    if "approval_note" in value and not isinstance(value["approval_note"], str):
        return False
    if "wave_enabled" in value and value["wave_enabled"] is not None and type(value["wave_enabled"]) is not bool:
        return False
    if "wave_executors" in value and value["wave_executors"] is not None:
        executors = value["wave_executors"]
        if not isinstance(executors, dict) or any(
            not isinstance(k, str) or not k or not _valid_wave_executor(v) for k, v in executors.items()
        ):
            return False
    if "wave_step_keys" in value and value["wave_step_keys"] is not None:
        keys = value["wave_step_keys"]
        if (not isinstance(keys, list) or not keys
                or any(not isinstance(k, str) or not k for k in keys)
                or len(set(keys)) != len(keys)):
            return False
    return True


def _valid_exhausted_list(value):
    if value is None:
        return True
    if not isinstance(value, list):
        return False
    for item in value:
        if not isinstance(item, dict) or set(item) - EXHAUSTED_FIELDS:
            return False
        if not isinstance(item.get("cli"), str) or not item["cli"].strip():
            return False
        for key in ("model", "resets_at", "kind", "target_step"):
            if key in item and item[key] is not None and not isinstance(item[key], str):
                return False
    return True


def validate_queue(queue):
    if not isinstance(queue, dict) or set(queue) - QUEUE_FIELDS:
        raise ValueError(server_text(None, "storage_proposal_queue"))
    order_at = queue.get("order_at")
    if not isinstance(order_at, str) or not order_at:
        raise ValueError(server_text(None, "storage_proposal_queue"))
    try:
        datetime.fromisoformat(order_at)
    except ValueError as exc:
        raise ValueError(server_text(None, "storage_proposal_queue")) from exc
    after_id = queue.get("after_proposal_id")
    if not isinstance(after_id, str) or not after_id:
        raise ValueError(server_text(None, "storage_proposal_queue"))
    if queue.get("status") not in QUEUE_STATUSES:
        raise ValueError(server_text(None, "storage_proposal_queue"))
    if "hold_reason" in queue and queue["hold_reason"] is not None and not isinstance(queue["hold_reason"], str):
        raise ValueError(server_text(None, "storage_proposal_queue"))
    if "approval_input" in queue and not _valid_approval_input(queue["approval_input"]):
        raise ValueError(server_text(None, "storage_proposal_queue"))
    if "exhausted" in queue and not _valid_exhausted_list(queue["exhausted"]):
        raise ValueError(server_text(None, "storage_proposal_queue"))
