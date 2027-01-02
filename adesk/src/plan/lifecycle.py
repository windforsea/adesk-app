from ..conversation import request_states
import asyncio
from copy import deepcopy
from datetime import datetime
from ..texts import server_text
from ..storage.store_settings import get_settings, setting_value
from ..conversation.basics import all_messages, all_requests, all_runs, close_question, find_message, find_run
from ..identity import CLI_NAMES, canonical_ai
from ..project import project_map
from ..project.rooms_state import find_room
from .proposals_state import all_proposals, find_proposal
from . import progress as plan_progress
from . import step_states
from ..storage.store_settings import normalize_project_root
from ..storage.chat_storage import request_for_message
from ..task.locks_state import all_locks, set_locks
from ..task.wave_status import request_waves_ended
from ..usage.common import parse_timestamp, to_iso_utc


CLOSED = {"completed", "discarded"}
HELD_CLOSED_REASON = "계획이 종료되거나 닫혀 전달하지 않았습니다."


def expire_held(state, proposal):
    for message in all_messages(state):
        control = message.get("implementation_control") or {}
        if control.get("status") == "held" and control.get("proposal_id") == proposal["id"]:
            control.update(status="expired", reason=HELD_CLOSED_REASON)


def check_passed(check, evidence):
    if check.get("passed") is True:
        return True
    if check.get("passed") is not False or check.get("preexisting") is not True:
        return False
    legacy = evidence.get("completion_judgment")
    if isinstance(legacy, dict):
        return legacy.get("accepted") is True and check in legacy.get("preexisting_checks", [])
    return check in evidence.get("preexisting_checks", [])


def plan_closed(proposal):
    question = proposal.get("task_question") or {}
    lifecycle_state = (proposal.get("plan_lifecycle") or {}).get("state")
    stopped = (question.get("kind") == "stopped" and question.get("approval_id") == proposal.get("approval_id")
               and lifecycle_state == "question")
    return (lifecycle_state in CLOSED
            or proposal.get("status") == "rejected" or proposal.get("status") == "cancelled" and not stopped)


def unfinished_steps(proposal):
    return [key for key, step in (proposal.get("plan_progress") or {}).get("steps", {}).items()
            if step.get("state") not in step_states.DONE]


def plan_file_keep(state, proposal):
    unfinished = unfinished_steps(proposal)
    shared = any(other["id"] != proposal["id"] and other.get("plan_path") == proposal["plan_path"]
                 and other.get("status") in ("pending", "approved", "running") for other in all_proposals(state))
    retain = (bool(unfinished) or shared
              or proposal.get("retain_plan_file", setting_value(state, "retain_plan_files", False)))
    return unfinished, shared, retain


def plan_file_removable(state, proposal, request):
    if not proposal.get("plan_path") or not proposal.get("plan_progress"):
        return False
    document, reason = plan_progress.checked_document(proposal)
    if reason:
        return False
    trial = deepcopy(proposal)
    steps = trial["plan_progress"]["steps"]
    for key in request.get("wave_steps") or [request.get("target_step")]:
        if key in steps:
            step_states.transition(steps[key], step_states.VERIFIED)
    return (plan_progress.next_step(trial, document=document) is None
            and not plan_file_keep(state, trial)[2])


def continue_reason(state, proposal):
    if plan_closed(proposal):
        return server_text(get_settings(state), "task_plan_closed")
    progress = proposal.get("plan_progress") or {}
    if not progress or progress.get("execution") == "not_started":
        return server_text(get_settings(state), "plan_continue_use_revision")
    if not ended(state, proposal):
        return server_text(get_settings(state), "plan_process_lock_unconfirmed")
    reason = plan_progress.read_error(proposal, get_settings(state))
    if reason:
        return reason
    if (not any(s["state"] not in step_states.PASSED for s in progress.get("steps", {}).values())
            and not (proposal.get("evidence") or {}).get("commit_error")):
        return server_text(get_settings(state), "plan_continue_accept_report")
    return ""


def waiting_question(proposal):
    question = proposal.get("task_question") or {}
    status = proposal.get("status")
    return (question.get("state") == "waiting" and proposal.get("plan_lifecycle", {}).get("state") == "question"
            and (status in ("question", "cancelled")
                 or question.get("kind") == "rejected" and status not in ("approved", "running")))


def close_rejected_wait(state, proposal):
    question = proposal.get("task_question") or {}
    if question.get("kind") != "rejected" or not waiting_question(proposal):
        return
    close_question(state, question)
    proposal["plan_lifecycle"] = dict(state="active", at=proposal["plan_lifecycle"].get("at"))


RELAY_EXHAUSTED = "relay_exhausted"
RELAY_SWITCH = "relay_switch"


def relay_switch_available(proposal, report):
    return (report.get("relay_error_kind") == RELAY_EXHAUSTED
            and proposal.get("run_id") == report.get("run_id")
            and proposal.get("status") not in ("approved", "running")
            and proposal.get("plan_lifecycle", {}).get("state") not in CLOSED
            and not report.get("relay_pending"))


def exhaustion_reset(exhaustion):
    reset = exhaustion.get("resets_at")
    if reset is None:
        reset = exhaustion.get("five_hour_resets_at")
    return reset if isinstance(reset, str) else to_iso_utc(parse_timestamp(reset))


def exhaustion_entry(cli, model, exhaustion, target_step=None):
    entry = dict(cli=cli, model=model, resets_at=exhaustion_reset(exhaustion), kind=exhaustion.get("kind"))
    if target_step is not None:
        entry["target_step"] = target_step
    return entry


def record_relay_exhaustion(proposal, report, *, target_step=None):
    exhaustion = report.get("relay_exhaustion")
    if not isinstance(exhaustion, dict) or not exhaustion or not proposal.get("agent_id"):
        return
    try:
        cli = CLI_NAMES.get(canonical_ai(proposal["agent_id"]))
    except ValueError:
        return
    if not cli:
        return
    step = target_step if target_step is not None else (proposal.get("plan_progress") or {}).get("target_step")
    entry = exhaustion_entry(cli, proposal.get("model"), exhaustion, step)
    history = report.setdefault("relay_exhaustions", [])
    for item in history:
        if isinstance(item, dict):
            item["resets_at"] = exhaustion_reset(item)
    key = (entry["cli"], entry["model"], entry["resets_at"], entry["kind"])
    if not any((item.get("cli"), item.get("model"), item.get("resets_at"), item.get("kind")) == key
               for item in history if isinstance(item, dict)):
        history.append(entry)


def set_relay_exhaustion(proposal, report, failure=None):
    if failure:
        report.update(relay_error=failure["error"], relay_error_kind=RELAY_EXHAUSTED,
                      relay_exhaustion=deepcopy(failure["exhaustion"]), report_collapsed=False)
        record_relay_exhaustion(proposal, report)
    elif report.get("relay_error_kind") == RELAY_EXHAUSTED:
        for key in ("relay_error", "relay_error_kind", "relay_exhaustion"):
            report.pop(key, None)
    if report.get("plan_result"):
        report["plan_result"]["controls"] = control_actions(proposal, report)


def clear_relay_exhaustion(state, proposal):
    for report in all_messages(state):
        if report.get("relay_error_kind") != RELAY_EXHAUSTED:
            continue
        result = report.get("plan_result") or {}
        if result.get("proposal_id") == proposal["id"] and result_approval(result) == proposal.get("approval_id"):
            set_relay_exhaustion(proposal, report)


def control_actions(proposal, report):
    actions = _report_actions(proposal, report)
    if relay_switch_available(proposal, report):
        actions.append(RELAY_SWITCH)
    return actions


def _report_actions(proposal, report):
    if ((report.get("task_question") or {}).get("kind") not in (None, "rejected")
            or report.get("auto_rework") or report.get("relay_pending")):
        return []
    if (proposal.get("run_id") != report.get("run_id") or proposal.get("status") in ("approved", "running")
            or proposal.get("plan_lifecycle", {}).get("state") in CLOSED):
        return []
    document, reason = plan_progress.checked_document(proposal)
    if reason:
        return []
    actions = _redo_actions(proposal, report)
    if actions == ["retry"]:
        return actions
    if (actions or plan_progress.at_end(proposal, document=document)
            or report.get("relay_final_hold")
            or (report.get("evidence") or {}).get("commit_error")):
        actions.append("accept")
    return actions


def _redo_actions(proposal, report):
    evidence = report.get("evidence") or {}
    if evidence.get("commit_error"):
        return ["rework"]
    if any(not check_passed(c, evidence) for c in evidence.get("checks", [])):
        return ["rework"]
    progress = proposal.get("plan_progress") or {}
    step = progress.get("steps", {}).get(progress.get("target_step"), {})
    if report.get("status") != "completed" or step.get("state") not in step_states.DONE:
        return ["retry"]
    return []


def run_unfinished(proposal, report):
    return _redo_actions(proposal, report) == ["retry"]


def ended(state, proposal):
    if any(lock.get("proposal_id") == proposal["id"] for lock in all_locks(state)):
        return False
    active_run_ids = None
    for request in all_requests(state):
        if request.get("proposal_id") != proposal["id"]:
            continue
        if request.get("status") in request_states.ACTIVE:
            return False
        owner = request.get("process_owner") or {}
        scope = owner.get("scope_evidence") or {}
        if request.get("kind") in ("task_board", "task_relay", "assertion_judge"):
            if owner and owner.get("cleanup_status") not in ("exited", "reaped"):
                return False
            if request.get("kind") == "task_board" and scope and (
                    scope.get("active_processes") != 0 or scope.get("root_ended") is not True
                    or scope.get("assigned_before_resume") is not True):
                return False
        elif owner and (owner.get("cleanup_status") != "reaped" or scope.get("active_processes") != 0
                      or scope.get("root_ended") is not True or scope.get("assigned_before_resume") is not True):
            return False
        if active_run_ids is None:
            active_run_ids = {r["id"] for r in all_runs(state) if r.get("status") in request_states.ACTIVE}
        if request.get("run_id") in active_run_ids:
            return False
    return proposal.get("status") not in ("approved", "running")


def release_reaped_lock(state, run_id, *, runtime_dir=None, startup=False):
    requests = [r for r in all_requests(state) if r["run_id"] == run_id]
    owners = [r.get("process_owner") for r in requests]
    if any(o and o.get("cleanup_status") not in ("exited", "reaped") for o in owners):
        return False
    run = find_run(state, run_id)
    if not run or run["status"] in request_states.ACTIVE:
        return False
    stale = (request_states.INTERRUPTED, request_states.CANCELLED) if startup else (request_states.INTERRUPTED,)
    if not any(owners) and run["status"] not in stale:
        return False
    for request in requests:
        if request.get("wave_steps"):
            if runtime_dir is None or not request_waves_ended(runtime_dir(request)):
                return False
    locks = all_locks(state)
    remaining = [lock for lock in locks if lock.get("run_id") != run_id]
    released = len(remaining) != len(locks)
    set_locks(state, remaining)
    return released


def unresolved(state, proposal):
    progress = proposal.get("plan_progress") or {}
    issues = []
    evidence = proposal.get("evidence") or {}
    issues.extend(evidence.get("unverified") or [])
    notices = set()
    if "preexisting_changes" in evidence:
        notices.add(server_text(get_settings(state), "plan_lifecycle_preexisting",
                                paths=", ".join(item["path"] for item in evidence["preexisting_changes"])))
    issues.extend(text for text in evidence.get("git_warnings", []) if text not in notices)
    if evidence.get("commit_error"):
        issues.append(server_text(get_settings(state), "task_commit_failed", detail=evidence["commit_error"]))
    if progress.get("report_error"):
        issues.append(progress["report_error"])
    if not ended(state, proposal):
        issues.append(server_text(get_settings(state), "plan_process_lock_unconfirmed"))
    return list(dict.fromkeys(issues))


def attach(proposal, message, request):
    progress = proposal.get("plan_progress")
    if not progress:
        return
    root = (request.get("process_owner") or {}).get("work_dir", proposal["project_root"])
    binding = dict(project_root=normalize_project_root(root), proposal_id=proposal["id"], request_id=request["id"],
                   run_id=request["run_id"], approval_id=request["approval_id"])
    message["plan_result"] = dict(proposal_id=proposal["id"], approval_id=request["approval_id"],
        binding=binding, steps=[key for key, step in progress["steps"].items()
            if key in (progress.get("wave_steps") or [progress["target_step"]]) and step["state"] in step_states.DONE],
        review="pending")


def result_approval(result):
    return result.get("approval_id") or (result.get("binding") or {}).get("approval_id")


def target(state, message_id, approval_id, *, card=False):
    report = find_message(state, message_id)
    boundary = (report or {}).get("step_boundary")
    if card and report and not report.get("plan_result") and isinstance(boundary, dict):
        if report.get("deleted_at"):
            raise ValueError(server_text(get_settings(state), "plan_result_reopen_current"))
        host = report
        report = next((m for m in reversed(all_messages(state)) if m.get("plan_result")
                       and m.get("run_id") == boundary.get("run_id")), None)
        if report is not None and report.get("room_id") != host.get("room_id"):
            report = None
    result = (report or {}).get("plan_result") or {}
    proposal = find_proposal(state, result.get("proposal_id"))
    request = request_for_message(state, report or {})
    run = find_run(state, (report or {}).get("run_id"))
    if run is None and request is not None and (report or {}).get("call", {}).get("kind") == "task":
        run = dict(id=report.get("run_id"), room_id=report.get("room_id"), kind="task", participants=[report.get("sender")])
    if (not report or report.get("deleted_at") or report.get("progress") or not proposal or not request or not run
            or not isinstance(approval_id, str) or result_approval(result) != approval_id
            or proposal.get("approval_id") != approval_id
            or proposal.get("plan_lifecycle", {}).get("state") == "discarded"):
        raise ValueError(server_text(get_settings(state), "plan_result_reopen_current"))
    origin_root = (request.get("process_owner") or {}).get("work_dir", proposal["project_root"])
    expected = dict(project_root=normalize_project_root(origin_root), proposal_id=proposal["id"], request_id=request["id"],
        run_id=run["id"], approval_id=approval_id)
    room = find_room(state, report["room_id"])
    binding = {k: v for k, v in (result.get("binding") or {}).items() if k != "execution_plan_hash"}
    if (binding != expected
            or request.get("kind") != "task" or run.get("kind") != "task"
            or request.get("proposal_id") != proposal["id"] or request.get("run_id") != run["id"]
            or proposal.get("run_id") != run["id"]
            or any(request.get(k) != proposal.get(k) for k in ("room_id", "approval_id"))
            or request.get("agent_id") not in run.get("participants", [])
            or report.get("room_id") != request.get("room_id") or report.get("sender") != request.get("agent_id")
            or run.get("room_id") != request.get("room_id") or not room or room.get("deleted_at")):
        raise ValueError(server_text(get_settings(state), "plan_result_links_mismatch"))
    return proposal, report


def accept(state, proposal, report, stamp):
    result = report["plan_result"]
    if result["review"] == "accepted":
        return
    if (result["review"] != "pending" or proposal.get("status") != "completed"
            or report.get("status") != "completed" or report.get("process_ended") is not True
            or proposal["plan_progress"]["execution"] != "completed"):
        raise ValueError(server_text(get_settings(state), "plan_result_review_exit_and_completion_only"))
    for key in result["steps"]:
        step = proposal["plan_progress"]["steps"][key]
        if step["state"] != step_states.VERIFIED:
            raise ValueError(server_text(get_settings(state), "plan_result_review_evidence_changed"))
        step.update(review_message_id=report["id"], reviewed_at=stamp)
    result.update(review="accepted", reviewed_at=stamp)
    report["verification"] = "verified"
    proposal["verification"] = ("verified" if all(s["state"] == step_states.VERIFIED
        for s in proposal["plan_progress"]["steps"].values()) else "reported")


def settle_review(state, proposal, report, relay, completed, stamp):
    hold = bool(report.get("plan_result") and relay is not None
                and (relay.get("error") or relay.get("next") != "next_step"))
    if hold and completed:
        report["relay_final_hold"] = True
    elif relay is not None and completed:
        report.pop("relay_final_hold", None)
    if (hold or report.get("relay_pending") and report.get("plan_result")) and completed:
        for key in report["plan_result"]["steps"]:
            proposal["plan_progress"]["steps"][key]["review_message_id"] = report["id"]
    if (report.get("plan_result") and completed and report["plan_result"]["steps"]
            and not hold and not report.get("relay_pending")):
        accept(state, proposal, report, stamp)
    if report.get("plan_result"):
        report["plan_result"]["controls"] = control_actions(proposal, report)


def clear_auto_starting(state):
    changed = False
    for item in (*all_proposals(state), *all_messages(state)):
        boundary = item.get("step_boundary")
        if isinstance(boundary, dict) and boundary.pop("auto_starting", None) is not None:
            changed = True
    return changed


def stop_pending_relays(state, stamp):
    reports = [m for m in all_messages(state) if m.get("relay_pending")]
    for report in reports:
        request_id = report.pop("relay_pending")
        report.update(relay_request_id=request_id, relay_error=None, report_collapsed=False,
                      relay_next=None, relay_stopped=True)
        proposal = find_proposal(state, report.get("proposal_id"))
        if proposal is not None:
            settle_review(state, proposal, report, dict(request_id=request_id, stopped=True),
                          report.get("status") == "completed" and report.get("process_ended") is True, stamp)
    return bool(reports)


def mapping_audit(state, root, proposal):
    return check_mapping_audit(root, *mapping_audit_inputs(state, proposal))


def mapping_audit_inputs(state, proposal, extra=()):
    messages = [*all_messages(state), *extra]
    paths = []
    for message in messages:
        if message.get("proposal_id") != proposal["id"]:
            continue
        paths.extend((message.get("evidence") or {}).get("changed_files") or [])
    requests = [request for request in all_requests(state)
                if request.get("kind") == "task" and request.get("proposal_id") == proposal["id"]
                and request.get("approval_id") == proposal.get("approval_id")]
    request_ids = {request.get("id") for request in requests if request.get("id")}
    committed_paths = [path for message in messages
                       if message.get("proposal_id") == proposal["id"] and message.get("request_id") in request_ids
                       for path in (message.get("evidence") or {}).get("committed_files") or []]
    baseline_head = (requests[0].get("git_baseline") or {}).get("head") if requests else None
    return paths, committed_paths, baseline_head


def check_mapping_audit(root, paths, committed_paths, baseline_head):
    from ..git import host_commit, host_staging
    staged = host_commit.is_repo_root(root)
    if staged:
        paths = list(dict.fromkeys(committed_paths + host_staging.staged_files(root)))
    else:
        baseline_head = None
    return project_map.completion_map_audit(root, paths, baseline_head=baseline_head, staged=staged)


async def audit_off_loop(state, root, proposal, extra=()):
    return await asyncio.to_thread(check_mapping_audit, root, *mapping_audit_inputs(state, proposal, extra))


def _close_audit(root, audited, inputs):
    from ..git import host_commit
    if audited and host_commit.is_repo_root(root):
        return None
    return check_mapping_audit(root, *inputs)


async def close_audit(state, root, proposal, report):
    return await asyncio.to_thread(_close_audit, root, "map_audit" in report, mapping_audit_inputs(state, proposal))


def close(state, proposal, report, stamp, audit):
    if audit is not None:
        report["map_audit"] = audit
    proposal["plan_lifecycle"] = dict(state="completed", at=stamp, accepted_message_id=report["id"])
    question = proposal.get("task_question")
    if isinstance(question, dict) and question.get("state") in ("waiting", "paused"):
        close_question(state, question)
    expire_held(state, proposal)


def validate_saved(state):
    reports = {m["id"]: m for m in all_messages(state)}
    proposals = {p["id"]: p for p in all_proposals(state)}
    for message in reports.values():
        result = message.get("plan_result")
        if result is None:
            continue
        if not isinstance(result, dict) or result.get("review") not in ("pending", "accepted"):
            raise ValueError("저장된 완료 검토 형식이 유효하지 않습니다.")
        proposal = proposals.get(result.get("proposal_id"))
        if not proposal or not proposal.get("plan_path"):
            raise ValueError("완료 검토의 계획 연결이 유효하지 않습니다.")
        keys = set((proposal.get("plan_progress") or {}).get("steps", {}))
        steps = result.get("steps")
        if (not isinstance(steps, list) or any(not isinstance(k, str) or k not in keys for k in steps)
                or len(set(steps)) != len(steps) or not isinstance(result.get("binding"), dict)
                or any(result["binding"].get(k) != v for k, v in (("proposal_id", proposal["id"]),
                    ("request_id", message.get("request_id")), ("run_id", message.get("run_id"))))):
            raise ValueError("완료 검토의 단계·실행 연결이 유효하지 않습니다.")
        if result["review"] != "pending":
            try:
                datetime.fromisoformat(result["reviewed_at"])
            except (ValueError, TypeError, KeyError) as exc:
                raise ValueError("완료 검토 시각이 유효하지 않습니다.") from exc
    for proposal in proposals.values():
        lifecycle = proposal.get("plan_lifecycle")
        if lifecycle is not None:
            if not isinstance(lifecycle, dict) or lifecycle.get("state") not in CLOSED | {"active", "question"}:
                raise ValueError("계획 수명 상태가 유효하지 않습니다.")
            try:
                datetime.fromisoformat(lifecycle["at"])
            except (ValueError, TypeError, KeyError) as exc:
                raise ValueError("계획 수명 시각이 유효하지 않습니다.") from exc
        for key, step in (proposal.get("plan_progress") or {}).get("steps", {}).items():
            if step["state"] not in step_states.DONE:
                continue
            inherited = step.get("inherited_from")
            if inherited:
                seen, origin = {proposal["id"]}, inherited
                while origin:
                    if origin["proposal_id"] in seen:
                        raise ValueError("이어받은 단계의 신청 연결이 순환합니다.")
                    seen.add(origin["proposal_id"])
                    parent = proposals.get(origin["proposal_id"], {})
                    origin = ((parent.get("plan_progress") or {}).get("steps", {}).get(key, {}).get("inherited_from"))
                source = proposals.get(inherited.get("proposal_id"), {})
                original = (source.get("plan_progress") or {}).get("steps", {}).get(key, {})
                if (not source
                        or source.get("project_root") != proposal.get("project_root")
                        or source.get("plan_path") != proposal.get("plan_path")
                        or original.get("state") != step["state"]):
                    raise ValueError("이어받은 단계의 이전 신청·완료·커밋 근거가 없습니다.")
                continue
            report = reports.get(step.get("review_message_id"), {})
            review = report.get("plan_result") or {}
            pending_final = (step["state"] == step_states.VERIFIED and review.get("review") == "pending"
                             and (report.get("relay_final_hold") is True and report.get("relay_request_id")
                                  and report.get("relay_next") is None or bool(report.get("relay_pending")))
                             and report.get("status") == "completed" and report.get("process_ended") is True
                             and report.get("run_id") == proposal.get("run_id")
                             and (lifecycle or {}).get("state") != "completed")
            if (review.get("proposal_id") != proposal["id"]
                    or (review.get("review") != "accepted" and not pending_final) or key not in review.get("steps", [])):
                raise ValueError("검토 통과 단계의 완료 보고 근거가 없습니다.")
            if step["state"] == step_states.USER_ACCEPTED and not (report.get("verification") == "user_accepted"
                                                          or (report.get("reverify") or {}).get("accepted_at")):
                raise ValueError("사용자 수락 단계의 강제 수락 근거가 없습니다.")
