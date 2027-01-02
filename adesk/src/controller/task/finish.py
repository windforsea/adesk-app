from __future__ import annotations

from ...conversation import request_states
from ...plan import step_states
from copy import deepcopy
import asyncio
from pathlib import Path

from ... import finish_trace
from ...conversation import session_resume
from ...conversation.basics import all_messages, append_message_item, require_request, require_run
from ...identity import canonical_ai
from ...message_rules import is_request_answer, recommends_new_session
from ...plan import lifecycle as plan_lifecycle, progress as plan_progress
from ...plan.proposals_state import require_proposal
from ...project.room_recipient import room_toggle
from ...project.rooms_state import require_room
from ...storage.store import normalize_project_root, store_records
from ...storage.store_settings import get_settings, is_test_enabled, state_settings
from ...texts import server_text
from ...usage.task_cost import task_cost
from ..core import now_iso
from .relay import relay_human_update
from .report import question_marks


REPORT_STATUSES = ("completed", "failed")


def _append_task_report(state, request, run, proposal, result):
    report = append_message_item(state, dict(id=result["message_id"], room_id=request["room_id"], run_id=run["id"],
        request_id=request["id"], proposal_id=proposal["id"], sender=request["agent_id"], text=result.get("summary") or result.get("raw_text") or result.get("text", ""),
        raw_text=result.get("raw_text", ""), summary=result.get("summary"), evidence=result.get("evidence"),
        execution_error=result.get("execution_error"), processing_errors=result.get("processing_errors") or [],
        commit_message=result.get("commit_message"),
        commit_message_source=result.get("commit_message_source"),
        created_at=result["created_at"], process_ended=result["process_ended"], verification=proposal["verification"],
        proposal_status=proposal["status"], status=(result["status"] if result["status"] in ("completed", "question")
                                                   and result["process_ended"] else "failed")))
    if result.get("session_id"):
        report["session_id"] = result["session_id"]
    return report


def rejected_reasons(proposal, request, run, report, *, settings=None):
    if (not request.get("task_relay")
            or report.get("status") == "question" or run.get("stopped_by_user")):
        return None
    evidence = report.get("evidence") or {}
    progress = proposal.get("plan_progress") or {}
    step = progress.get("steps", {}).get(request.get("target_step")) or {}
    if (step.get("state") in step_states.DONE and not evidence.get("commit_error")
            and report.get("process_ended") is True):
        return None
    errors = report.get("processing_errors") or []
    reasons = ([("execution_failed", server_text(settings, "task_relay_execution_error", detail=report["execution_error"]))]
               if report.get("execution_error") else [])
    reasons += [("processing_failed", server_text(settings, "task_relay_processing_error", detail=error)) for error in errors]
    if evidence.get("commit_error"):
        reasons.append(("commit_failed", evidence["commit_error"]))
    names = [c.get("name") or server_text(settings, "task_relay_unnamed_check") for c in evidence.get("checks", [])
             if isinstance(c, dict) and not plan_lifecycle.check_passed(c, evidence)]
    if names:
        reasons.append(("check_failed", server_text(settings, "task_relay_checks_failed", names=", ".join(dict.fromkeys(names)))))
    if not reasons:
        reasons.append(("step_incomplete", progress.get("report_error") or server_text(settings, "task_step_incomplete",
                        state=plan_progress.state_label(step.get("state"), settings))))
    return list(dict.fromkeys(reasons))


def _store_task_question(state, request, run, proposal, report, stamp, kind, questions, user_questions, *, reason_codes=None):
    question = dict(proposal_id=proposal["id"], approval_id=request["approval_id"],
        run_id=run["id"], request_id=request["id"],
        message_id=report["id"], state="waiting", kind=kind, questions=deepcopy(questions),
        user_questions=deepcopy(user_questions))
    if reason_codes is not None:
        question["reason_codes"] = reason_codes
    from ...plan.resume import AUTO_RESUME_LIMIT, auto_resume_count
    question["target_step"] = request.get("target_step")
    question["auto_resume_count"] = auto_resume_count(proposal)
    question["auto_resume_limit"] = AUTO_RESUME_LIMIT
    if request.get("project_root"):
        question.update(question_marks(request["project_root"], request, proposal["plan_path"]))
    report["user_questions"] = deepcopy(question["user_questions"])
    proposal["task_question"] = question
    report["task_question"] = deepcopy(question)
    proposal["plan_lifecycle"] = dict(state="question", at=stamp)


def record_rejected_wait(state, request, run, proposal, report, stamp):
    settings = get_settings(state)
    reasons = rejected_reasons(proposal, request, run, report, settings=settings)
    if reasons is None:
        return False
    questions = [server_text(settings, "task_commit_failed", detail=detail) if code == "commit_failed" else detail
                 for code, detail in reasons]
    _store_task_question(state, request, run, proposal, report, stamp, "rejected", questions, [],
                         reason_codes=[code for code, _ in reasons])
    return True


def _record_task_question(state, request, run, proposal, report, result):
    if not (result["process_ended"]
            and (result["status"] == "question" or result["status"] == "cancelled" and run.get("stopped_by_user"))):
        record_rejected_wait(state, request, run, proposal, report, result["created_at"])
        return
    _store_task_question(state, request, run, proposal, report, result["created_at"],
        "question" if result["status"] == "question" else "stopped",
        result.get("questions") or ([] if result.get("user_questions") else [server_text(get_settings(state), "task_question_continue_interrupted")]),
        result.get("user_questions", []))


def attach_relay_cost(profile, report, relay, created_at):
    from .relay_result import relay_report_fields
    relay_report_fields(report, relay)
    relay_cost = task_cost(relay.get("usage"), canonical_ai(profile["agent_id"]),
                           profile["model"], profile["effort"], None, created_at)
    if relay_cost is not None:
        previous = report.get("relay_cost")
        if previous:
            relay_cost["rows"] = previous["rows"] + relay_cost["rows"]
            relay_cost["total"] = {key: previous["total"][key] + value for key, value in relay_cost["total"].items()}
        report["relay_cost"] = relay_cost


def _attach_task_costs(request, proposal, report, result):
    relay = result.get("relay")
    if relay is not None:
        attach_relay_cost(proposal, report, relay, result["created_at"])
    plan_lifecycle.attach(proposal, report, request)
    if result["status"] in REPORT_STATUSES and result["process_ended"]:
        report["qa"] = deepcopy(result.get("qa", []))
    cost = task_cost(request.get("usage"), canonical_ai(request["agent_id"]), request.get("model"),
                     request.get("effort"), result.get("delegations"),
                     request.get("created_at") or result["created_at"])
    if cost is not None:
        report["task_cost"] = cost
    for field in ("delegations", "delegation_reports", "delegation_warning", "report_note", "report_format_errors", "report_format_invalid",
                  "session_continue", "exhaustion", "wave_exhaustions", "billing"):
        if field in result:
            report[field] = deepcopy(result[field])


class TaskFinishMixin:
    def apply_task_result(self, state, request_id, result):
        request = require_request(state, request_id)
        run = require_run(state, request["run_id"])
        if any(is_request_answer(m, request_id) for m in all_messages(state)):
            return
        continuation = result.get("session_continue")
        room = require_room(state, request["room_id"])
        shared = self._store_task_session(room, request, result, continuation)
        proposal = require_proposal(state, request["proposal_id"])
        self._finish_task_progress(state, request, run, proposal, result)
        recommended, board_warning = self.apply_task_board(state, proposal, result)
        self._update_task_request(request, run, proposal, result, continuation, shared)
        report = _append_task_report(state, request, run, proposal, result)
        _record_task_question(state, request, run, proposal, report, result)
        report["applicant_agent_id"] = proposal["agent_id"]
        if board_warning:
            report["board_warning"] = board_warning
        if "details" in result:
            report["details"] = deepcopy(result["details"])
        self._attach_task_audit(state, request, proposal, report, result)
        _attach_task_costs(request, proposal, report, result)
        self.settle_task_report(state, room, proposal, report, result, recommended)

    def _store_task_session(self, room, request, result, continuation):
        previous = (session_resume.get_record(room, self.parts.chat.session_slot(request), request["model"])
                    if continuation and continuation["fallback"] is None else None)
        if previous is None or previous["session_id"] != continuation["session_id"]:
            return False
        pc_id = self.core.store.records.pc_id()
        if "session_blocks" in result:
            previous = session_resume.record_after_call(
                previous=previous, session_id=continuation["session_id"],
                model=request["model"], effort=request["effort"], blocks=result["session_blocks"],
                cursor_message_id=result["message_id"], request_id=request["id"],
                measured_tokens=result.get("session_tokens"), now=result["created_at"],
                context_usage=result.get("session_context_usage"),
                cwd=Path(self.core.root).as_posix() if canonical_ai(request["agent_id"]) == "Claude" else None,
                pc_id=pc_id, compacted=bool(result.get("session_compacted")))
        else:
            previous = dict(deepcopy(previous), pc_id=pc_id)
        session_resume.store_record(room, self.parts.chat.session_slot(request), previous)
        return True

    def _finish_task_progress(self, state, request, run, proposal, result):
        plan_progress.finish(proposal, result, settings=get_settings(state), records=self.core.store.records,
                             checks_required=(request.get("report_context") or {}).get("test_required", is_test_enabled(state)))
        if proposal.get("plan_progress") and result["status"] != "question":
            checks = (result.get("evidence") or {}).get("checks", [])
            if any(isinstance(c, dict) and not plan_lifecycle.check_passed(c, result.get("evidence") or {}) for c in checks):
                normalized = {c["name"]: {k: c[k] for k in ("name", "passed", "detail")} for c in checks
                    if isinstance(c, dict) and isinstance(c.get("name"), str) and type(c.get("passed")) is bool
                    and isinstance(c.get("detail"), str)}
                for key in request.get("wave_steps") or [request["target_step"]]:
                    step_states.transition(proposal["plan_progress"]["steps"][key], step_states.VERIFICATION_FAILED,
                                           records=self.core.store.records, checks=list(normalized.values()))
        finish_trace.mark(request["id"], "plan_progress")
        if result["process_ended"]:
            self.core.task_manager.finish(state, proposal["id"], request["approval_id"], run["id"], proposal["agent_id"],
                                      result["status"], True, result.get("evidence"))
        else:
            proposal.update(status="interrupted", error=server_text(get_settings(state), "task_execution_scope_lock_held"))
        proposal["verification"] = "reported" if result["status"] == "completed" else "not_verified"
        if result.get("execution_error"):
            proposal["error"] = result["execution_error"]
        elif result.get("processing_errors"):
            proposal["error"] = "; ".join(result["processing_errors"])

    def apply_task_board(self, state, proposal, result):
        if result.get("relay_pending"):
            return False, None
        relay = result.get("relay")
        recommended = (result["process_ended"] and result["status"] == "completed" and not (relay or {}).get("error")
                       and (recommends_new_session(relay.get("chat")) if relay is not None
                            else result.get("session_recommended") is True))
        human = relay_human_update(proposal, relay)
        if human is not None:
            result["board"] = dict(result.get("board") or {}, human=human)
        board_warning = (self.parts.plan_records.apply_board_report(state, proposal, result)
                         if result["status"] == "completed" and (result.get("board") is not None or recommended) else None)
        return recommended, board_warning

    def _update_task_request(self, request, run, proposal, result, continuation, shared):
        req_error = result.get("execution_error") or ("; ".join(result["processing_errors"]) if result.get("processing_errors") else None)
        status = result["status"]
        request_states.transition_request(
            request, status, error=req_error if status != request_states.COMPLETED else None)
        if isinstance(result.get("usage"), dict):
            request["usage"] = deepcopy(result["usage"])
        if continuation:
            request["session_continue"] = deepcopy(continuation)
        request_states.transition_run(run, status, turn=1, error=request["error"], updated_at=now_iso())
        if result.get("session_id"):
            session = dict(session_id=result["session_id"], session_pc_id=self.core.store.records.pc_id(), session_cwd=self.core.root)
            if "usage_blocks" in result:
                request["usage_blocks"] = deepcopy(result["usage_blocks"])
            request.update(session)
            run.update(session)
            record = dict(engine=canonical_ai(request["agent_id"]), session_id=result["session_id"],
                          pc_id=session["session_pc_id"], shared=shared)
            sessions = proposal.setdefault("plan_sessions", [])
            if not any(all(item[key] == record[key] for key in ("engine", "session_id", "pc_id"))
                       for item in sessions):
                sessions.append(record)

    async def task_map_audit(self, request, evidence):
        proposal = require_proposal(self.core.state, request["proposal_id"])
        report = dict(proposal_id=proposal["id"], request_id=request["id"], evidence=evidence)
        audit = await self.optional_map_audit(plan_lifecycle.audit_off_loop(self.core.state, self.core.root, proposal, [report]))
        return dict(map_audit=audit) if audit is not None else {}

    async def optional_map_audit(self, audit):
        root = self.core.root
        try:
            return await audit
        except Exception as err:
            store_records(self.core.store).error("task_map_audit_failed", f"{type(err).__name__}: {err}",
                                                 project_root=root)
            return None

    def _attach_task_audit(self, state, request, proposal, report, result):
        if not result["process_ended"] or result["status"] == "question":
            return
        if "map_audit" in result:
            report["map_audit"] = deepcopy(result["map_audit"])

    def settle_task_report(self, state, room, proposal, report, result, recommended):
        if recommended:
            report["session_recommendation"] = dict(state="pending", kind="task")
        relay = result.get("relay")
        if relay is not None:
            self.apply_task_relay(state, proposal, report, relay, room)
        if recommended and room_toggle(room, state_settings(state), "task_session_auto_reset"):
            self.parts.chat.reset_sessions(state, room["id"], self.parts.chat.recommendation_slots(state, report), automatic=True)
        if result.get("relay_pending"):
            report["relay_pending"] = result["relay_pending"]
        plan_lifecycle.settle_review(state, proposal, report, relay,
                                     result["status"] == "completed" and bool(result["process_ended"]), now_iso())

    @property
    def user_accept_relays(self):
        return self.__dict__.get("_user_accept_relays", ())

    def user_accept_relay_running(self, proposal_id=None, *, root=None):
        keys = self.__dict__.get("_user_accept_relay_keys") or {}
        if not keys:
            return False
        try:
            current = asyncio.current_task()
        except RuntimeError:
            current = None
        norm_root = normalize_project_root(root) if root else None
        for task, (task_root, task_proposal_id) in keys.items():
            if task is current or task.done():
                continue
            if norm_root is not None and task_root and task_root != norm_root:
                continue
            if proposal_id is None or task_proposal_id == proposal_id:
                return True
        return False

    def start_user_accept_relay(self, pending):
        from .relay_result import relay_user_accept
        root = pending["task"].get("project_root") or self.core.root
        task = self.core.create_project_task(relay_user_accept(self.core, pending), root=root)
        relays = self.__dict__.setdefault("_user_accept_relays", set())
        keys = self.__dict__.setdefault("_user_accept_relay_keys", {})
        relays.add(task)
        keys[task] = (normalize_project_root(root) if root else "", pending.get("proposal_id"))

        def done(finished):
            relays.discard(finished)
            keys.pop(finished, None)
            self.core.release_idle_project_lock(root)

        task.add_done_callback(done)

    def apply_task_relay(self, state, proposal, report, relay, room):
        from .relay_result import apply_relay_result
        apply_relay_result(self, state, proposal, report, relay, room)
