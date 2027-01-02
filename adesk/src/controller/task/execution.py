# -*- coding: utf-8 -*-
from __future__ import annotations

from ...conversation import request_states
from ...texts import server_text
import asyncio
import traceback
import uuid
from copy import deepcopy

from ... import finish_trace
from ...executor.model_availability import AvailabilityCache, is_model_unavailable_error
from ...identity import CLI_NAMES, canonical_ai
from ...plan import document as plan_document, lifecycle as plan_lifecycle
from ...storage import chat_record
from ...conversation.basics import require_request
from ...storage.chat_storage import request_for_message
from ...storage.store_settings import normalize_project_root
from .. import state_edit
from ..core import copy_state
from .answer import TaskAnswerMixin
from .approval_start import TasksFlowMixin
from .approved_launch import ApprovedLaunchMixin
from .execution_call import TaskExecutionCallMixin, _collect_delegations
from .execution_prompt import (
    BOARD_AI_PROMPT_LIMIT, MAP_TASK_GUIDE, TaskExecutionPromptMixin,
    _board_ai_prompt_block, format_task_footer,
)
from .finish import TaskFinishMixin
from .followup import TaskFollowupMixin
from .outcome import TaskOutcomeMixin
from . import relay as task_relay
from .relay import valid_commit_message
from .step_boundary import StepBoundaryMixin
from .wave_run import TaskWaveRunMixin


def app_commit_message(proposal, target_step=None, *, settings=None):
    document = plan_document.load(proposal)
    progress = proposal.get("plan_progress") or {}
    target = target_step or progress.get("target_step")
    step = next((s for s in document["steps"] if s["key"] == target), None)
    wave = [s for s in document["steps"] if s["key"] in (progress.get("wave_steps") or ())]
    if step is not None and target == progress.get("target_step") and len(wave) > 1:
        message = server_text(settings, "task_commit_wave_title", title=document["title"], steps=" · ".join(
            server_text(settings, "task_commit_wave_step", number=s["number"], step=s["title"]) for s in wave))
    elif step is None:
        message = server_text(settings, "task_commit_plan_title", title=document["title"])
    else:
        message = server_text(settings, "task_commit_title", title=document["title"], number=step["number"], step=step["title"])
    return " ".join(message.splitlines())


class _TaskRun:

    def __init__(self, request):
        self.result, self.status, self.evidence, self.report = None, request_states.FAILED, None, None
        self.raw_text, self.summary, self.execution_error, self.processing_errors = "", "", None, []
        self.proposal, self.runtime_dir, self.task_temporary = None, None, None
        self.board, self.board_errors = None, []
        self.current_board, self.delegation_progress, self.session_blocks = None, None, None
        self.new_session_blocks, self.previous_blocks = None, {}
        self.prompt = self.new_prompt = None
        self.answer_context = None
        self.session_id, self.session_fields, self.report_fields = None, {}, {}
        self.ended, self.message_id, self.board_taken = False, None, False
        self.api_fallback_attempted = False
        self.raised = False
        self.wave_batch_path = None
        self.run_id = request["run_id"]
        self.continue_session_id = request.get("continue_session_id")
        self.continued = bool(self.continue_session_id)
        if self.continued:
            self.report_fields["session_continue"] = dict(session_id=self.continue_session_id, fallback=None)


class TaskExecutionPart(
    TasksFlowMixin,
    ApprovedLaunchMixin,
    TaskExecutionPromptMixin,
    TaskExecutionCallMixin,
    TaskOutcomeMixin,
    TaskFollowupMixin,
    TaskFinishMixin,
    StepBoundaryMixin,
    TaskAnswerMixin,
    TaskWaveRunMixin,
):
    PART_DEPENDENCIES = (
        "chat", "cli_runs", "git", "plan_queue", "plan_records", "plan_review", "plan_steps", "projects", "rooms", "task_review", "usage",
        "worktrees",
    )

    def __init__(self, core, parts):
        self.core = core
        self.parts = parts
        self._user_accept_relays = set()
        self.usage_refreshes = {}
        self.task_stop_waiting = {}

    def record_model_failure(self, request, result, source="task_run"):
        cli = CLI_NAMES.get(canonical_ai(request["agent_id"]))
        model = result.get("model") or request.get("model")
        if (cli and model and self.core.store.load_settings().get("model_availability_check", True)
                and is_model_unavailable_error(cli, result["execution_error"])):
            AvailabilityCache(self.core.store.data_dir / "model-availability.json").record_failure(cli, model, source)

    def record_task_result_error(self, request, err):
        records = self.core.store.records
        row = dict(kind="task_result", request_id=request["id"], run_id=request["run_id"],
                   proposal_id=request["proposal_id"], exception_type=type(err).__name__,
                   summary=str(err), traceback="".join(traceback.format_exception(err)))
        try:
            records.append("errors", row, self.core.root)
        except Exception as log_error:
            self.core.events.put(dict(type="ERROR", error=server_text(None, "task_result_error_log_failed", detail=log_error)))
        self.core.events.put(dict(type="ERROR", error=server_text(None, "task_result_save_failed", error_type=type(err).__name__, detail=err)))

    def apply_pending_task_result(self, state, request_id, result):
        if not result.get("storage_failure"):
            trial = copy_state(state)
            try:
                self.apply_task_result(trial, request_id, result)
            except Exception as err:
                request = require_request(state, request_id)
                self.record_task_result_error(request, err)
                result = self.preserve_failed_task_result(request, result, err)
                self.core.pending_results[request_id] = result
            else:
                return trial
        self.apply_failed_task_result(state, request_id, result)
        return state

    def settle_saved_results(self, results):
        tasks = [deepcopy(result) for result in results if result.get("kind") == "task"]
        self.parts.plan_records.apply_board_updates(tasks)
        self._cleanup_ended_runtime(tasks)

    async def settle_saved_results_async(self, results):
        tasks = [deepcopy(result) for result in results if result.get("kind") == "task"]
        await self.parts.plan_records.apply_board_updates_async(tasks)
        self._cleanup_ended_runtime(tasks)

    def _cleanup_ended_runtime(self, results):
        if any(result.get("process_ended") for result in results):
            self.parts.projects.cleanup_expired_runtime(self.core.root, self.core.state)

    async def _drive_task(self, request):
        with self.core.project_context(request.get("project_root") or self.core.root):
            await self._drive_task_in_context(request)

    async def _drive_task_in_context(self, request):
        run = _TaskRun(request)
        acquired_session = run.continue_session_id
        self.parts.chat.acquire_session(acquired_session)
        try:
            if request.get("wave_delegated"):
                await self.run_wave(request, run)
            else:
                await self.prepare_task_prompt(request, run)
                await self.call_task_executor(request, run)
                self._take_task_board(request, run)
                self.read_task_outcome(request, run)
            await self.collect_task_changes(request, run)
        except BaseException as err:
            run.raised = True
            if isinstance(err, asyncio.CancelledError) and hasattr(err, "task_result"):
                run.result = err.task_result
                run.raw_text = run.result.get("text", "")
                run.session_id = run.result.get("session_id")
            run.session_id = run.session_id or getattr(err, "session_id", None)
            if isinstance(err, asyncio.CancelledError):
                run.status = request_states.CANCELLED
                run.execution_error = server_text(None, "task_execution_cancelled")
            else:
                run.status = request_states.FAILED
                run.execution_error = str(err)
            if not run.summary:
                run.summary = run.execution_error
        finally:
            self.parts.chat.release_session(acquired_session)
            self._take_task_board(request, run)
        if not run.summary and run.raw_text:
            run.summary = run.raw_text
        elif not run.summary and run.execution_error:
            run.summary = run.execution_error
        pending_message_id = None
        sound_deferred = False
        switched = False
        try:
            delegation_fields = await self._collect_session_and_delegations(request, run)
            self._check_task_run_ended(request, run)
            if run.raised and run.ended:
                await self.collect_interrupted_changes(request, run)
            run.message_id = chat_record.new_id()
            if run.ended and run.status == request_states.COMPLETED:
                await self._collect_test_evidence(request, run)
            commit_message, commit_message_needed = self._executor_commit_message(request, run)
            relay_request_id = (uuid.uuid4().hex if run.ended and run.status == request_states.COMPLETED and request["task_relay"]
                                else None)
            await self._add_output_and_exhaustion_notices(request, run)
            result = run.result
            if relay_request_id:
                run.report_fields["relay_pending"] = relay_request_id
            if run.ended and run.status != request_states.QUESTION:
                run.report_fields.update(await self.task_map_audit(request, run.evidence))
            self.core.pending_results[request["id"]] = dict(kind="task", text=run.summary, raw_text=run.raw_text,
                summary=run.summary, status=run.status, evidence=run.evidence, execution_error=run.execution_error,
                processing_errors=run.processing_errors, board=run.board, board_errors=run.board_errors,
                commit_message=commit_message,
                usage=deepcopy(result.get("usage", {})) if isinstance(result, dict) and isinstance(result.get("usage"), dict) else {},
                process_ended=run.ended, message_id=run.message_id, created_at=chat_record.id_to_created_at(run.message_id),
                session_id=run.session_id or run.continue_session_id,
                **run.session_fields, **delegation_fields, **run.report_fields)
            pending_message_id = self.core.pending_results[request["id"]]["message_id"]
            await self.core.flush_owners_async()
            if relay_request_id:
                relay_request = dict(request, session_id=run.session_id or run.continue_session_id)
                report = dict(run.report, id=run.message_id, status=run.status, process_ended=run.ended,
                              commit_message=commit_message)
                await self._relay_after_report(relay_request, run.proposal, report, run.evidence,
                    relay_request_id, commit_message_needed, board=run.board, board_errors=run.board_errors,
                    board_ai=(run.current_board or {}).get("ai_text", ""))
            sound_deferred = await self._follow_up_task_result(
                request, pending_message_id,
                result if run.status == request_states.COMPLETED else None,
                defer_relay_sound=True)
            if request["id"] not in self.core.pending_results:
                switched = await self.parts.plan_records.auto_switch_relay_async(
                    request["proposal_id"], pending_message_id, request["approval_id"])
        except Exception as err:
            self.record_task_result_error(request, err)
        finally:
            self.parts.chat.clear_request_output(request["id"])
            finish_trace.close(request["id"])
            try:
                if not switched:
                    await self.handle_step_boundary(request, relay=True)
            except Exception as err:
                self.core.events.put(dict(type="ERROR", error=server_text(None, "task_step_boundary_failed", detail=err)))
            finally:
                self.core.tasks.pop(run.run_id, None)
                if not switched:
                    if sound_deferred and pending_message_id:
                        await self._notify_report_sound(request, pending_message_id)
                    self.core.finish_deferred_attention(request["proposal_id"], run.run_id)
                root = request.get("project_root") or self.core.root
                try:
                    await task_relay.flush_room_followups(self.parts.chat, request["room_id"], root)
                finally:
                    self.core.release_idle_project_lock(root)

    def _executor_commit_message(self, request, run):
        report = run.report
        commit_message = report.get("commit_message") if isinstance(report, dict) else None
        if valid_commit_message(commit_message):
            run.report_fields["commit_message_source"] = "executor"
        commit_message_needed = (not valid_commit_message(commit_message)
                                 and request.get("git_baseline") is not None)
        if (run.ended and run.status == request_states.COMPLETED and commit_message_needed and not request["task_relay"]):
            commit_message = app_commit_message(run.proposal, request.get("target_step"))
            run.report_fields["commit_message_source"] = "app"
        return commit_message, commit_message_needed

    def _claim_relay_switch_owner(self, root_key, proposal_id, relay_request_id):
        owners = self.__dict__.setdefault("_relay_switch_owners", {})
        owners[(root_key, proposal_id)] = relay_request_id

    def _release_relay_switch_owner(self, root_key, proposal_id, relay_request_id):
        owners = self.__dict__.get("_relay_switch_owners") or {}
        key = (root_key, proposal_id)
        if owners.get(key) != relay_request_id:
            return False
        owners.pop(key, None)
        return True

    def start_rerun_report_relay(self, root, proposal, report, relay_request_id):
        root_key = normalize_project_root(root)
        self._claim_relay_switch_owner(root_key, proposal["id"], relay_request_id)

        async def run():
            with self.core.project_context(root):
                await self.rerun_report_relay(proposal, report, relay_request_id)

        task = self.core.create_project_task(run(), root=root)
        relays = self.__dict__.setdefault("_user_accept_relays", set())
        relays.add(task)

        def cleanup(done):
            relays.discard(done)
            with self.core.project_context(root):
                if self._release_relay_switch_owner(root_key, proposal["id"], relay_request_id):
                    if proposal["id"] in self.core.relay_switching:
                        previous_question_id = self.core.relay_switching.pop(proposal["id"], None)
                        self.core.finish_deferred_attention(
                            proposal["id"], proposal.get("run_id") or report.get("run_id"),
                            from_relay_switch=True, previous_question_id=previous_question_id)
                self.core.release_idle_project_lock(root)

        task.add_done_callback(cleanup)
        return task

    async def rerun_report_relay(self, proposal, report, relay_request_id):
        proposal_id = proposal["id"]
        run_id = proposal.get("run_id") or report.get("run_id")
        root_key = normalize_project_root(self.core.root)
        switched = False
        sound_deferred = False
        request = None
        try:
            request = request_for_message(self.core.state, report)
            if plan_lifecycle.waiting_question(proposal):
                await task_relay.relay_waiting_question(self, request, proposal, report["id"],
                                                       relay_request_id=relay_request_id)
                switched = await self.parts.plan_records.auto_switch_relay_async(
                    proposal_id, report["id"], proposal["approval_id"])
                return
            request = dict(request, task_relay=True, session_id=report.get("session_id") or request.get("session_id"))
            commit_needed = (request.get("git_baseline") is not None
                             and (report.get("commit_message_source") == "app"
                                  or not valid_commit_message(report.get("commit_message"))))
            if await self._relay_after_report(request, proposal, report, report.get("evidence"),
                                              relay_request_id, commit_needed):
                sound_deferred = await self._follow_up_task_result(
                    request, report["id"], defer_relay_sound=True)
                switched = await self.parts.plan_records.auto_switch_relay_async(
                    proposal_id, report["id"], proposal["approval_id"])
                if not switched:
                    await self.handle_step_boundary(request, relay=True)
        finally:
            if not switched and self._release_relay_switch_owner(root_key, proposal_id, relay_request_id):
                if sound_deferred and request is not None:
                    await self._notify_report_sound(request, report["id"])
                previous_question_id = self.core.relay_switching.pop(proposal_id, None)
                self.core.finish_deferred_attention(
                    proposal_id, run_id, from_relay_switch=True, previous_question_id=previous_question_id)

    async def _relay_after_report(self, request, proposal, report, evidence, relay_request_id,
                                  commit_message_needed, *, board=None, board_errors=(), board_ai=None):
        from .relay_result import apply_after_report
        try:
            relay = await task_relay.run_task_relay(self.core, dict(request, commit_message_needed=commit_message_needed,
                                                    relay_request_id=relay_request_id),
                                                   proposal, report, evidence, board)
        except Exception as err:
            relay = dict(request_id=relay_request_id, message_id=chat_record.new_id(), usage={},
                         **task_relay.relay_failure(err))
        result = dict(relay=relay, message_id=report["id"], created_at=chat_record.id_to_created_at(report["id"]),
                      status=report["status"], process_ended=report["process_ended"], board=board, board_errors=board_errors)
        if not relay.get("error") and valid_commit_message(relay.get("commit_message")):
            result.update(commit_message=relay["commit_message"], commit_message_source="relay")
        elif commit_message_needed:
            result.update(commit_message=app_commit_message(proposal, request.get("target_step")),
                          commit_message_source="app")
        if relay.get("board_human"):
            result["board"] = dict(board or {}, human=relay["board_human"])
            if board_ai is not None:
                result["board"].setdefault("ai", board_ai)
        saved = await state_edit.edit_async(self.core, lambda candidate: apply_after_report(self, candidate, request, result),
                                            rooms=[request["room_id"]])
        await self.parts.chat.resend_queued_inputs_async(request["run_id"])
        await self.core.flush_owners_async()
        await self.parts.plan_records.apply_board_updates_async([result])
        await task_relay.flush_room_followups(
            self.parts.chat,
            request["room_id"],
            request.get("project_root") or self.core.root,
        )
        return saved is not None


__all__ = [
    "BOARD_AI_PROMPT_LIMIT",
    "MAP_TASK_GUIDE",
    "TaskExecutionPart",
    "_TaskRun",
    "_board_ai_prompt_block",
    "_collect_delegations",
    "app_commit_message",
    "format_task_footer",
    "valid_commit_message",
]
