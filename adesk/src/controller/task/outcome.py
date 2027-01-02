# -*- coding: utf-8 -*-
from __future__ import annotations

from ...conversation import request_states
from ...texts import server_text
from ...storage.store_settings import ui_language
from ...cli_runner import claude_api_billing
from ...cli_runner.progress import reset_clock
from ...usage.common import parse_timestamp, utc_now
from .. import core

import asyncio
from copy import deepcopy

from ... import fileio
from ... import finish_trace
from ...git import host_commit
from ...plan import board_files as plan_board_files, document as plan_document, progress as plan_progress
from ...executor.executor_pick import candidate_usage, window_percent
from ...task.report_rules import report_absent
from ...storage.store_settings import is_test_enabled, state_settings
from ...task import assertion_changes
from ...task.start_guard import report_format_error
from . import report as task_report
from .report import read_task_report
from .wave_run import wave_ended
from ...conversation.basics import all_messages
from ...conversation.basics import all_requests
from ...conversation.basics import append_message_item
from ...conversation.basics import require_request
from ...conversation.basics import require_run
from ...message_rules import is_request_answer
from ...plan import lifecycle as plan_lifecycle
from ...plan.proposals_state import find_proposal, require_proposal, set_proposals
from ...task.locks_state import all_locks
from ...task.locks_state import set_locks

REPORT_FAILURE = "보고 형식 오류로 결과를 읽지 못했습니다: "
REPORT_ABSENT = "보고 없이 실행이 끝났습니다: "


def _unique_check_names(checks):
    seen = {c["name"] for c in checks if isinstance(c, dict) and isinstance(c.get("name"), str)}
    used = set()
    for check in checks:
        name = check.get("name") if isinstance(check, dict) else None
        if not isinstance(name, str):
            continue
        if name in used:
            number = 2
            while f"{name} ({number})" in used or f"{name} ({number})" in seen:
                number += 1
            check["name"] = f"{name} ({number})"
        used.add(check["name"])
    return checks


def usage_reset(remaining, limit_type):
    keys = [key for key in remaining.get("required_windows", ("five_hour", "weekly"))
            if limit_type is None or (key == "five_hour") == (limit_type == "five_hour")]
    keys = [key for key in keys if isinstance(remaining.get(key + "_window"), dict) or window_percent(remaining, key) is not None]
    if not keys:
        return None, None
    key = min(keys, key=lambda name: (window_percent(remaining, name) is None, window_percent(remaining, name) or 0))
    reset = (remaining.get(key + "_window") or {}).get("resets_at")
    return (key, reset) if reset is not None else (None, None)


class TaskOutcomeMixin:

    def _take_task_board(self, request, run):
        if run.board_taken or not run.proposal:
            return
        run.board_taken = True
        try:
            run.board = {"ai": plan_board_files.load(self.core.root, run.proposal["plan_path"])["ai_text"]}
        except (OSError, ValueError) as exc:
            run.board_errors = [server_text(None, "task_board_read_failed", detail=exc)]

    def read_task_outcome(self, request, run):
        proposal = run.proposal
        report, errors = read_task_report(run.raw_text, request.get("report_context"))
        run.report = report
        finish_trace.mark(request["id"], "report_parsed")
        run_failed = bool(run.execution_error) or run.result.get("returncode", 0) != 0
        if errors:
            settings = None
            if run_failed and not run.execution_error:
                run.execution_error = server_text(settings, "cli_task_process_exit", code=run.result["returncode"])
            run.report_fields["report_note"] = server_text(settings, "task_report_no_format")
            run.report_fields["report_format_invalid"] = True
            run.report_fields["report_format_errors"] = errors
            key = "task_report_absent" if report_absent(run.raw_text) else "task_report_invalid"
            detail = "; ".join(errors) if ui_language(settings) == "ko" else server_text(settings, "task_report_format_hint")
            run.summary = run.raw_text if run_failed else server_text(settings, key, detail=detail)
            run.evidence = dict(changed_files=[], commit=None, checks=[], unverified=[])
            run.status = request_states.FAILED
            if not run.execution_error:
                run.processing_errors.append(server_text(settings, "task_report_unverified_format", detail=detail))
            return
        run.summary = report["summary"]
        run.report_fields["qa"] = deepcopy(report["qa"])
        run.report_fields["details"] = deepcopy(report["details"])
        if report["session_recommended"]:
            run.report_fields["session_recommended"] = True
        evidence = run.evidence = dict(changed_files=[], commit=None, checks=_unique_check_names(deepcopy(report["checks"])),
                                       unverified=deepcopy(report["unverified"]))
        format_error = report_format_error(report)
        if format_error:
            run.status = request_states.FAILED
            settings = None
            run.report_fields["report_format_errors"] = [format_error]
            run.processing_errors.append(format_error if ui_language(settings) == "ko" else server_text(settings, "task_report_format_hint"))
        elif report["status"] == "failed":
            run.status = request_states.FAILED
            run.processing_errors.append(server_text(None, "task_model_reported_failure"))
        elif run_failed:
            run.status = request_states.FAILED
        elif report["status"] == "question":
            run.status = request_states.QUESTION
            evidence["commit"] = None
            run.report_fields["questions"] = [] if report["user_questions"] else [run.summary]
            run.report_fields["user_questions"] = deepcopy(report["user_questions"])
        elif evidence["unverified"] and (request.get("report_context") or {}).get("last_step"):
            run.status = request_states.FAILED
            run.processing_errors.append(server_text(None, "task_unverified_cannot_complete"))
        else:
            try:
                if self.core.pending_results:
                    trial = self.core.snapshot()
                else:
                    target = find_proposal(self.core.state, request["proposal_id"])
                    trial = dict(self.core.state)
                    set_proposals(trial, [] if target is None else [deepcopy(target)])
                trial_evidence = deepcopy(evidence)
                for check in trial_evidence["checks"]:
                    if check.get("preexisting") is True:
                        check["passed"] = True
                self.core.task_manager.finish(trial, request["proposal_id"], request["approval_id"], run.run_id,
                                          proposal["agent_id"], "completed", True, trial_evidence)
            except ValueError as err:
                format_error = str(err)
            run.status = request_states.FAILED if format_error else request_states.COMPLETED
            if format_error:
                run.processing_errors.append(format_error)

    async def collect_task_changes(self, request, run, *, stage_report=True):
        proposal, evidence = run.proposal, run.evidence
        if stage_report and (run.report or {}).get("staging"):
            from ...git import host_staging
            skipped = await asyncio.to_thread(host_staging.stage, self.core.root, run.report["staging"],
                                              request.get("git_baseline"))
            if skipped and evidence is not None:
                evidence.setdefault("git_warnings", []).append(
                    server_text(None, "git_staging_skipped", paths=", ".join(skipped)))
        if evidence is not None:
            baseline = request.get("git_baseline")
            board = plan_board_files.board_relative(proposal["plan_path"])
            if baseline is not None:
                from ...git import host_staging
                try:
                    is_repo = await asyncio.to_thread(host_commit.is_repo_root, self.core.root)
                    changed = await asyncio.to_thread(host_staging.staged_files, self.core.root) if is_repo else []
                except host_commit.GitError as error:
                    changed = []
                    evidence.setdefault("git_warnings", []).append(str(error))
                remaining = host_staging.remaining_staging(baseline, changed, proposal["plan_path"])
                if remaining:
                    changed = [path for path in changed if path not in remaining]
                    evidence.setdefault("git_warnings", []).append(
                        server_text(None, "git_staging_remaining", paths=", ".join(remaining)))
            else:
                evidence["git_absent"] = True
                changed = (await asyncio.to_thread(task_report.attempt_changes, self.core.root, self.core.state, request,
                                                   self.task_scope(proposal, request),
                                                   details=(run.report or {}).get("details") or {}))[0]
            evidence["changed_files"] = [path for path in changed
                                         if path != board and not host_commit.protected_path(self.core.root, path)]
            if (run.report and run.report["status"] == "failed"
                    and not evidence.get("git_warnings") and not evidence["changed_files"]
                    and not run.execution_error and run.result.get("returncode", 0) == 0
                    and not any(check.get("passed") is False for check in evidence["checks"])
                    and not evidence.get("commit_error") and not run.result.get("exhaustion")):
                run.processing_errors.append(server_text(None, "task_no_changes_without_failure"))

    async def collect_interrupted_changes(self, request, run):
        if not run.proposal:
            return
        collected = run.evidence
        run.evidence = dict(collected or dict(changed_files=[], commit=None, checks=[], unverified=[]))
        try:
            await self.collect_task_changes(request, run, stage_report=False)
        except Exception as error:
            run.evidence = collected
            self.core.store.records.error("task_interrupted_changes_failed", f"{type(error).__name__}: {error}",
                                          project_root=self.core.root)

    def _check_task_run_ended(self, request, run):
        if request.get("wave_delegated"):
            run.ended = wave_ended(run.wave_batch_path)
            return
        owner = request.get("process_owner")
        if owner:
            self.core.pending_owners[request["id"]] = owner
        scope = owner.get("scope_evidence", {}) if owner else {}
        ended = (not owner and run.result is None and request.get("pid") is None) or (
            owner and owner.get("cleanup_status") == "reaped" and scope.get("active_processes") == 0
            and scope.get("root_ended") is True and scope.get("assigned_before_resume") is True)
        run.ended = bool(ended)

    async def _collect_test_evidence(self, request, run):
        evidence = run.evidence
        evidence["preexisting_checks"] = deepcopy([check for check in evidence["checks"]
            if check.get("passed") is False and check.get("preexisting") is True])
        if is_test_enabled(self.core.state):
            changes = await asyncio.to_thread(assertion_changes.collect, self.core.root,
                                              request.get("git_baseline"), evidence["changed_files"])
            evidence.update(changes)
        else:
            evidence.update(assertion_changes=[], assertion_changes_truncated=0, assertion_check_error=None)

    async def executor_reset(self, executor, exhausted):
        limit_type = exhausted.get("limit_type")
        reset, window = exhausted.get("resets_at"), "five_hour" if limit_type == "five_hour" else None
        if reset is None and exhausted.get("five_hour_resets_at") is not None:
            reset, window = exhausted["five_hour_resets_at"], "five_hour"
        if reset is None and exhausted.get("kind") != "api_credit":
            try:
                usage = await self.read_executor_usage(state_settings(self.core.state))
                window, reset = usage_reset(candidate_usage(usage, executor), limit_type)
                reset_at = parse_timestamp(reset)
                if reset_at is not None and reset_at < utc_now():
                    window, reset = None, None
            except Exception:
                window, reset = None, None
        return window, reset

    async def _add_output_and_exhaustion_notices(self, request, run):
        result = run.result
        if isinstance(result, dict) and result.get("output_warning"):
            run.summary += server_text(None, "task_output_notice", detail=result["output_warning"])
        if not (isinstance(result, dict) and result.get("exhaustion")):
            return
        exhausted = deepcopy(result["exhaustion"])
        window, reset = await self.executor_reset(request.get("executor") or {}, exhausted)
        reset_text = reset_clock(reset)
        if reset_text is None:
            reset_text, window = server_text(None, "task_reset_unknown"), None
        target = request.get("target_step")
        try:
            steps = plan_document.load(run.proposal)["steps"]
        except (OSError, ValueError):
            steps = ()
        number = next((s["number"] for s in steps
                       if s["key"] == target), server_text(None, "task_reset_unknown"))
        exhausted.update(text=claude_api_billing.exhaustion_text(state_settings(self.core.state), request, exhausted, number,
                                                                 reset_text, window),
                         details=run.summary, resets_at=reset,
                         five_hour_resets_at=reset if window == "five_hour" else exhausted.get("five_hour_resets_at"))
        run.report_fields["exhaustion"] = exhausted
        run.summary = exhausted["text"]

    def preserve_failed_task_result(self, request, result, err):
        failure = dict(kind="task", storage_failure=True, original=deepcopy(result),
                       error=server_text(None, "task_result_save_failed", error_type=type(err).__name__, detail=err))
        path = self.core.store.runtime_dir(self.core.root, request["agent_id"], request["id"]) / "result-storage-failure.json"
        try:
            fileio.atomic_json(path, dict(request_id=request["id"], run_id=request["run_id"],
                                  approval_id=request["approval_id"], error=failure["error"], result=result))
            failure["backup_path"] = str(path)
        except OSError as backup_error:
            failure["backup_error"] = str(backup_error)
        return failure

    def apply_failed_task_result(self, state, request_id, failure):
        request = require_request(state, request_id)
        original, error = failure["original"], failure["error"]
        run = require_run(state, request["run_id"])
        proposal = require_proposal(state, request["proposal_id"])
        proposal.update(status="interrupted", verification="not_verified", error=error,
                        evidence=deepcopy(original.get("evidence") or {}))
        if proposal.get("plan_progress"):
            plan_progress.interrupt(proposal["plan_progress"], error, error[:2000])
            proposal["plan_file"] = dict(proposal.get("plan_file") or {}, status="pending", error=error)
        for related in all_requests(state):
            if related["id"] == request_id or (related["run_id"] == run["id"] and related["status"] in request_states.ACTIVE):
                request_states.transition_request(related, request_states.FAILED, error=error, updated_at=core.now_iso())
        request_states.transition_run(run, request_states.FAILED, error=error, updated_at=core.now_iso())
        if original.get("process_ended") is True:
            set_locks(state, [lock for lock in all_locks(state) if not (
                lock.get("proposal_id") == proposal["id"] and lock.get("run_id") == run["id"]
                and lock.get("approval_id") == request["approval_id"])])
        if any(is_request_answer(m, request_id) for m in all_messages(state)):
            return
        message = dict(id=original["message_id"], room_id=request["room_id"], run_id=run["id"],
            request_id=request_id, proposal_id=proposal["id"], sender=request["agent_id"],
            text=error, status="failed", proposal_status="interrupted", verification="not_verified",
            created_at=original["created_at"], raw_text=original.get("raw_text", ""),
            execution_error=error, evidence=deepcopy(original.get("evidence") or {}),
            process_ended=original.get("process_ended") is True,
            result_backup=failure.get("backup_path"))
        if "backup_error" in failure:
            message.update(result_backup_error=failure["backup_error"], original_result=deepcopy(original))
        if proposal.get("plan_progress"):
            plan_lifecycle.attach(proposal, message, request)
            message["plan_result"]["controls"] = plan_lifecycle.control_actions(proposal, message)
        append_message_item(state, message)

    def task_scope(self, proposal, request=None, *, target_step=None):
        from ...plan import files as plan_files
        return plan_files.operation_scope(self.core.root, self.core.store.data_dir, proposal,
                                          target_step or (request or {}).get("target_step"))

    def task_snapshot(self, proposal, request=None, *, target_step=None):
        return host_commit.snapshot(self.core.root, scope=self.task_scope(proposal, request, target_step=target_step))
