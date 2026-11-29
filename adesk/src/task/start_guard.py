# -*- coding: utf-8 -*-
from __future__ import annotations

from ..conversation import request_states
from ..plan import step_states
from ..texts import server_text
from ..storage.store_settings import get_settings
from .validation import _validate_agent_id, _validate_evidence, report_format_error


import re
from pathlib import Path
import uuid
from copy import deepcopy
from datetime import datetime, timezone

from ..conversation.basics import all_messages, all_requests, all_runs, find_run
from ..identity import find_agent
from ..project.rooms_state import find_room
from ..storage.store import normalize_project_root
from ..storage.store_settings import has_settings, state_settings
from ..plan import document as plan_document
from ..plan.proposals_state import all_proposals, append_proposal, find_proposal


TERMINAL_STATUSES = {"completed", "failed", "cancelled", "interrupted", "question"}


def _waiting(proposal):
    question = proposal.get("task_question")
    return isinstance(question, dict) and question.get("state") in ("waiting", "paused")


def _close_question(state, proposal):
    question = proposal["task_question"]
    question["state"] = "closed"
    for message in all_messages(state):
        if message.get("id") == question.get("message_id") and isinstance(message.get("task_question"), dict):
            message["task_question"]["state"] = "closed"


def _same_plan(root, proposal, path):
    return bool(proposal.get("plan_path") and normalize_project_root(proposal.get("project_root", "")) == root
                and Path(proposal["plan_path"]) == path.relative_to(root))



START_BLOCK_REASONS = ("task_running", "task_finishing", "process_unreclaimed", "lock_held")


class StartBlocked(ValueError):
    def __init__(self, reason, message):
        super().__init__(message)
        self.reason = reason


def _unreclaimed(request, active_run_ids):
    status = (request.get("process_owner") or {}).get("cleanup_status")
    return status in ("unverified", "unresolved") or status == "running" and request.get("run_id") not in active_run_ids


def start_blocker(state, active_run_ids=()):
    requests, runs = all_requests(state), all_runs(state)
    checks = (
        ("task_running", (r for r in requests if r.get("kind") in ("task", "task_board") and r.get("status") in request_states.ACTIVE)),
        ("task_finishing", (r for r in runs if r.get("kind") == "task" and r.get("status") in request_states.ACTIVE)),
        ("process_unreclaimed", (r for r in requests if _unreclaimed(r, active_run_ids))),
        ("lock_held", iter(state.get("locks", []))),
        ("task_finishing", (p for p in all_proposals(state) if p.get("status") == "running")),
    )
    for reason, items in checks:
        blocker = next(items, None)
        if blocker is not None:
            return reason, blocker
    return None


def plan_end_blocker(state, proposal):
    requests = [r for r in all_requests(state) if r.get("proposal_id") == proposal["id"]]
    active_runs = {r["id"] for r in all_runs(state) if r.get("status") in request_states.ACTIVE}
    if any(r.get("kind") in ("task", "task_board") and r.get("status") in request_states.ACTIVE for r in requests):
        return "task_running"
    if (any(r.get("status") in request_states.ACTIVE or r.get("run_id") in active_runs for r in requests)
            or proposal.get("status") == "running"):
        return "task_finishing"
    if any(lock.get("proposal_id") == proposal["id"] for lock in state.get("locks", [])):
        return "lock_held"
    if proposal.get("status") == "approved":
        return "task_running"
    return "process_unreclaimed"


def assert_plan_ended(state, proposal, action):
    from ..plan import lifecycle as plan_lifecycle
    if plan_lifecycle.ended(state, proposal):
        return
    reason = plan_end_blocker(state, proposal)
    raise StartBlocked(reason, _block_message(state, reason, proposal, action))


def _block_message(state, reason, blocker, action="start"):
    proposal = find_proposal(state, blocker.get("proposal_id")) or {}
    run = find_run(state, blocker.get("run_id")) or {}
    room_id = blocker.get("room_id") or proposal.get("room_id") or run.get("room_id")
    room = find_room(state, room_id) or {}
    settings = get_settings(state)
    room_title = room.get("title") or room_id or server_text(settings, "task_start_unknown_room")
    return server_text(settings, "task_start_block_" + reason, room=room_title,
                       action=server_text(settings, "task_start_action_" + action))


class TaskManager:

    def create(self, state: dict, payload: dict, *, error_settings=None) -> dict:
        error_settings = get_settings(state) if error_settings is None else error_settings
        if not isinstance(state, dict) or not isinstance(payload, dict):
            raise ValueError(server_text(error_settings, "task_state_payload_object"))
        if not has_settings(state):
            raise ValueError(server_text(error_settings, "task_state_settings_required"))
        settings = state_settings(state)
        current_root = normalize_project_root(settings.get("project_root", ""))
        for field in ("room_id", "agent_id", "project_root", "plan_path"):
            if field not in payload:
                raise ValueError(server_text(error_settings, "task_payload_field_required", field=field))
        if normalize_project_root(payload["project_root"]) != current_root:
            raise ValueError(server_text(error_settings, "task_project_path_mismatch"))
        room = find_room(state, payload["room_id"])
        if not room or room.get("deleted_at") or normalize_project_root(room.get("project_root", "")) != current_root:
            raise ValueError(server_text(error_settings, "task_valid_room_required"))
        _validate_agent_id(payload["agent_id"])
        agent = find_agent(settings.get("agents", []), payload["agent_id"])
        if not agent or not agent.get("installed") or not agent.get("task_enabled"):
            raise ValueError(server_text(get_settings(state), "task_project_executor_unavailable"))
        document = plan_document.read(current_root, payload["plan_path"])[0]
        from ..plan.sources import validate_plan_path
        path = validate_plan_path(current_root, payload["plan_path"], settings=error_settings)
        for old in all_proposals(state):
            if _same_plan(current_root, old, path):
                if old.get("status") in ("approved", "running"):
                    raise ValueError(server_text(error_settings, "task_running_resubmit"))
        now = datetime.now(timezone.utc).isoformat()
        proposal = dict(id=uuid.uuid4().hex, room_id=payload["room_id"], agent_id=payload["agent_id"],
                        project_root=current_root, plan_path=path.relative_to(path.parents[2]).as_posix(),
                        status="pending", plan_file=dict(status="saved"),
                        approval_id=None, run_id=None, executor=None, error=None, created_at=now, updated_at=now,
                        retain_plan_file=settings.get("retain_plan_files", False))
        from ..plan import progress as plan_progress
        if payload.get("resubmit_options") is not None:
            proposal["resubmit_options"] = plan_progress.check_resubmit(state, proposal, document,
                                                                        payload["resubmit_options"])
        for old in all_proposals(state):
            same = _same_plan(current_root, old, path)
            if (same and not _waiting(old) and old.get("status") in ("pending", "failed", "cancelled", "interrupted")
                    and (old.get("plan_lifecycle") or {}).get("state") not in ("completed", "discarded")):
                old.update(status="superseded", updated_at=now)
            elif (not same and old.get("status") == "pending" and not _waiting(old)
                  and normalize_project_root(old.get("project_root", "")) == current_root):
                self.reject(state, old["id"])
        append_proposal(state, proposal)
        return proposal

    def approve(self, state: dict, proposal_id: str, selections=None) -> dict:
        if not isinstance(state, dict):
            raise ValueError(server_text(get_settings(state), "task_state_object"))
        target = find_proposal(state, proposal_id)
        if not target:
            raise ValueError(server_text(get_settings(state), "task_proposal_not_found"))
        if target.get("status") == "approved":
            return target
        if target.get("status") != "pending":
            raise ValueError(server_text(get_settings(state), "task_approve_pending_only"))
        settings = state_settings(state)
        root = normalize_project_root(settings.get("project_root", ""))
        if normalize_project_root(target.get("project_root", "")) != root:
            raise ValueError(server_text(get_settings(state), "task_proposal_project_mismatch"))
        room = find_room(state, target["room_id"])
        if not room or room.get("deleted_at") or normalize_project_root(room.get("project_root", "")) != root:
            raise ValueError(server_text(get_settings(state), "task_room_project_mismatch"))
        agent = find_agent(settings.get("agents", []), target["agent_id"])
        if not agent or not agent.get("installed") or not agent.get("task_enabled"):
            raise ValueError(server_text(get_settings(state), "task_project_executor_unavailable"))
        plan_document.record_selections(target, {} if selections is None else selections)
        now = datetime.now(timezone.utc).isoformat()
        target.update(status="approved", approval_id=uuid.uuid4().hex, updated_at=now)
        from ..plan.sources import validate_plan_path
        path = validate_plan_path(root, target["plan_path"], settings=get_settings(state)) if target.get("plan_path") else None
        for old in all_proposals(state):
            if old is not target and path is not None and _waiting(old) and _same_plan(root, old, path):
                old.update(status="superseded", updated_at=now)
                _close_question(state, old)
        target.pop("task_question", None)
        if target.get("plan_lifecycle", {}).get("state") == "question":
            target.pop("plan_lifecycle")
        return target

    def reject(self, state: dict, proposal_id: str) -> dict:
        if not isinstance(state, dict):
            raise ValueError(server_text(get_settings(state), "task_state_object"))
        if not isinstance(proposal_id, str) or not proposal_id:
            raise ValueError(server_text(get_settings(state), "task_proposal_id_required"))

        target = find_proposal(state, proposal_id)
        if not target:
            raise ValueError(server_text(get_settings(state), "task_proposal_not_found"))

        if target.get("status") == "rejected":
            return target

        if target.get("status") != "pending":
            raise ValueError(server_text(get_settings(state), "task_reject_pending_only", status=target.get('status')))

        target["status"] = "rejected"
        target["updated_at"] = datetime.now(timezone.utc).isoformat()
        return target

    def cancel(self, state: dict, proposal_id: str) -> dict:
        if not isinstance(state, dict):
            raise ValueError(server_text(get_settings(state), "task_state_object"))
        if not isinstance(proposal_id, str) or not proposal_id:
            raise ValueError(server_text(get_settings(state), "task_proposal_id_required"))

        target = find_proposal(state, proposal_id)
        if not target:
            raise ValueError(server_text(get_settings(state), "task_proposal_not_found"))

        if target.get("status") == "cancelled":
            return target

        if target.get("status") != "approved":
            raise ValueError(server_text(get_settings(state), "task_cancel_approved_only", status=target.get('status')))

        if any(isinstance(lock, dict) and lock.get("proposal_id") == proposal_id for lock in state.get("locks", [])):
            raise ValueError(server_text(get_settings(state), "task_cancel_locked_unavailable"))
        if any(isinstance(run, dict) and run.get("proposal_id") == proposal_id
               and run.get("status") in request_states.ACTIVE for run in all_runs(state)):
            raise ValueError(server_text(get_settings(state), "task_cancel_running_unavailable"))

        target["status"] = "cancelled"
        target["approval_id"] = None
        target["updated_at"] = datetime.now(timezone.utc).isoformat()
        return target

    def begin(self, state: dict, proposal_id: str, approval_id: str, run_id: str, agent_id: str, *,
              retry=False, active_run_ids=()) -> dict:
        if not isinstance(state, dict):
            raise ValueError(server_text(get_settings(state), "task_state_object"))
        if not isinstance(proposal_id, str) or not proposal_id:
            raise ValueError(server_text(get_settings(state), "task_proposal_id_invalid"))
        if not isinstance(approval_id, str) or not re.fullmatch(r"[0-9a-f]{32}", approval_id):
            raise ValueError(server_text(get_settings(state), "task_approval_id_hex"))
        if not isinstance(run_id, str) or not re.fullmatch(r"[0-9a-f]{32}", run_id):
            raise ValueError(server_text(get_settings(state), "task_run_id_hex"))
        _validate_agent_id(agent_id)

        if not has_settings(state):
            raise ValueError(server_text(get_settings(state), "task_state_settings_required"))
        settings = state_settings(state)
        current_root = normalize_project_root(settings.get("project_root", ""))

        target = find_proposal(state, proposal_id)
        if not target:
            raise ValueError(server_text(get_settings(state), "task_proposal_not_found"))

        from ..plan import progress as plan_progress, lifecycle as plan_lifecycle
        if target.get("plan_lifecycle", {}).get("state") in plan_lifecycle.CLOSED:
            raise ValueError(server_text(get_settings(state), "task_plan_closed"))
        progress = target.get("plan_progress") or {}
        next_stage = (target.get("status") == "completed" and progress.get("execution") == "completed"
                      and progress.get("steps", {}).get(progress.get("target_step"), {}).get("state") in step_states.DONE
                      and target.get("plan_lifecycle", {}).get("state") not in plan_lifecycle.CLOSED
                      and plan_lifecycle.ended(state, target) and plan_progress.next_step(target) is not None)
        retry_stage = (retry is True and target.get("status") in ("failed", "completed", "interrupted", "cancelled", "question")
                       and not plan_lifecycle.continue_reason(state, target))
        if target.get("status") not in ("running", "approved") and not next_stage and not retry_stage:
            raise ValueError(server_text(get_settings(state), "task_execute_approved_only", status=target.get('status')))

        if target.get("approval_id") != approval_id:
            raise ValueError(server_text(get_settings(state), "task_approval_id_mismatch"))
        if target.get("agent_id") != agent_id:
            raise ValueError(server_text(get_settings(state), "task_agent_mismatch"))

        if normalize_project_root(target.get("project_root", "")) != current_root:
            raise ValueError(server_text(get_settings(state), "task_proposal_project_mismatch"))

        if "locks" not in state:
            raise ValueError(server_text(get_settings(state), "task_locks_required"))
        locks = state["locks"]
        if not isinstance(locks, list):
            raise ValueError(server_text(get_settings(state), "task_locks_list"))
        if any(not isinstance(l, dict) for l in locks):
            raise ValueError(server_text(get_settings(state), "task_lock_object"))

        matching_lock = next((l for l in locks if l.get("proposal_id") == proposal_id), None)

        if target.get("status") == "running":
            if target.get("run_id") != run_id:
                raise ValueError(server_text(get_settings(state), "task_conflicting_execution"))
            if not matching_lock:
                raise ValueError(server_text(get_settings(state), "task_lock_missing"))
            if (
                matching_lock.get("approval_id") != approval_id
                or matching_lock.get("run_id") != run_id
                or matching_lock.get("agent_id") != agent_id
            ):
                raise ValueError(server_text(get_settings(state), "task_conflicting_execution"))
            if normalize_project_root(matching_lock.get("project_root", "")) != current_root:
                raise ValueError(server_text(get_settings(state), "task_lock_current_project_mismatch"))
            if matching_lock.get("project_root") != target.get("project_root"):
                raise ValueError(server_text(get_settings(state), "task_lock_proposal_project_mismatch"))
            return target

        self._assert_start_available(state, active_run_ids)

        new_lock = {
            "project_root": target["project_root"],
            "proposal_id": target["id"],
            "run_id": run_id,
            "agent_id": agent_id,
            "approval_id": approval_id,
        }
        locks.append(new_lock)

        target["status"] = "running"
        target["run_id"] = run_id
        target["updated_at"] = datetime.now(timezone.utc).isoformat()
        return target

    def _assert_start_available(self, state, active_run_ids):
        blocked = start_blocker(state, active_run_ids)
        if blocked is not None:
            raise StartBlocked(blocked[0], _block_message(state, *blocked))

    def finish(
        self,
        state: dict,
        proposal_id: str,
        approval_id: str,
        run_id: str,
        agent_id: str,
        status: str,
        process_ended: bool,
        evidence: dict | None = None,
    ) -> dict:
        if not isinstance(state, dict):
            raise ValueError(server_text(get_settings(state), "task_state_object"))
        if not isinstance(proposal_id, str) or not proposal_id:
            raise ValueError(server_text(get_settings(state), "task_proposal_id_invalid"))
        if not isinstance(approval_id, str) or not approval_id:
            raise ValueError(server_text(get_settings(state), "task_approval_id_invalid"))
        if not isinstance(run_id, str) or not run_id:
            raise ValueError(server_text(get_settings(state), "task_run_id_invalid"))
        _validate_agent_id(agent_id)

        if status not in TERMINAL_STATUSES:
            raise ValueError(server_text(get_settings(state), "task_status_invalid"))

        if type(process_ended) is not bool:
            raise ValueError(server_text(get_settings(state), "task_process_ended_bool"))

        target = find_proposal(state, proposal_id)
        if not target:
            raise ValueError(server_text(get_settings(state), "task_proposal_not_found"))

        locks = state.get("locks", [])
        matching_lock = next((l for l in locks if l.get("proposal_id") == proposal_id), None)

        if target.get("status") in TERMINAL_STATUSES and matching_lock is None:
            if (
                target.get("id") == proposal_id
                and target.get("approval_id") == approval_id
                and target.get("run_id") == run_id
                and target.get("agent_id") == agent_id
                and target.get("status") == status
            ):
                if target.get("evidence") == evidence:
                    return target
            raise ValueError(server_text(get_settings(state), "task_termination_conflict"))

        if target.get("status") == "running" or (target.get("status") == "interrupted" and matching_lock is not None):
            if target.get("approval_id") != approval_id:
                raise ValueError(server_text(get_settings(state), "task_approval_id_mismatch"))
            if target.get("run_id") != run_id:
                raise ValueError(server_text(get_settings(state), "task_run_id_mismatch"))
            if target.get("agent_id") != agent_id:
                raise ValueError(server_text(get_settings(state), "task_agent_mismatch"))

            if not matching_lock:
                raise ValueError(server_text(get_settings(state), "task_run_lock_missing"))
            if (
                matching_lock.get("approval_id") != approval_id
                or matching_lock.get("run_id") != run_id
                or matching_lock.get("agent_id") != agent_id
                or matching_lock.get("project_root") != target.get("project_root")
            ):
                raise ValueError(server_text(get_settings(state), "task_lock_owner_mismatch"))

            if not process_ended:
                return target

            valid_evidence = None
            if evidence is not None:
                try:
                    valid_evidence = _validate_evidence(evidence)
                except ValueError:
                    if status == "completed":
                        raise
                    if isinstance(evidence, dict):
                        valid_evidence = deepcopy(evidence)
                    else:
                        valid_evidence = None
            elif status == "completed":
                raise ValueError(server_text(get_settings(state), "task_completion_evidence_required"))

            if status == "completed":
                if target.get("status") == "interrupted":
                    raise ValueError(server_text(get_settings(state), "task_interrupted_cannot_complete"))
                from ..plan.lifecycle import check_passed
                if any(not check_passed(c, valid_evidence) for c in valid_evidence["checks"]):
                    raise ValueError(server_text(get_settings(state), "task_failed_checks_cannot_complete"))

                if len(valid_evidence.get("unverified", [])) > 0:
                    raise ValueError(server_text(get_settings(state), "task_unverified_cannot_complete"))

            state["locks"] = [l for l in locks if l.get("proposal_id") != proposal_id]

            target["status"] = status
            target["evidence"] = deepcopy(valid_evidence)
            target["updated_at"] = datetime.now(timezone.utc).isoformat()
            return target

        raise ValueError(server_text(get_settings(state), "task_terminate_running_only", status=target.get('status')))
