# -*- coding: utf-8 -*-
from __future__ import annotations

from ...texts import server_text
from ...storage.store import store_records
from ...storage.state_copy import copy_state
from ...storage.store_settings import get_settings, setting_value
import asyncio
from copy import deepcopy

from ... import finish_trace
from ...conversation.basics import find_message, find_request, find_run, require_message
from ...plan import progress as plan_progress, lifecycle as plan_lifecycle, resume as plan_resume
from ...plan.proposals_state import find_proposal, require_proposal
from ...project.rooms_state import active_room_id, find_room
from .. import state_edit
from ..core import now_iso
from ..shell.attention_targets import task_report_sound

USAGE_REFRESH_TIMEOUT_SECONDS = 60.0


class TaskFollowupMixin:

    async def accept_held_relay(self, proposal, report):
        if (report.get("relay_next") == "next_step"
                and not (report.get("evidence") or {}).get("commit_error")):
            return True
        from ...storage.chat_storage import request_for_message
        request = request_for_message(self.core.state, report)
        await self.parts.git.commit_finished_task(request, report["id"])
        report = require_message(self.core.state, report["id"])
        if (report.get("evidence") or {}).get("commit_error"):
            await self.relay_rejected_task(request, report["id"])
            return False
        def accept(candidate):
            saved = require_proposal(candidate, proposal["id"])
            message = require_message(candidate, report["id"])
            message.update(relay_next="next_step", relay_error=None)
            message.pop("relay_final_hold", None)
            plan_lifecycle.accept(candidate, saved, message, now_iso())

        await state_edit.edit_async(self.core, accept, rooms=[proposal["room_id"]])
        return True

    async def _notify_report_sound(self, request, message_id):
        name = task_report_sound(find_proposal(self.core.state, request["proposal_id"]) or {},
                                 find_message(self.core.state, message_id),
                                 find_run(self.core.state, request["run_id"]) or {})
        if name == "failure":
            await self._mark_failure_unseen(request["room_id"])
        if name:
            self.core.notify_sound(name, message_id)

    async def _follow_up_task_result(self, request, pending_message_id, result=None, *, defer_relay_sound=False):
        reworked = False
        auto_closed = False
        schedules = False
        sound_deferred = False
        if request["id"] not in self.core.pending_results:
            finish_trace.mark(request["id"], "state_committed")
            stored = find_message(self.core.state, pending_message_id)
            if (stored is not None and stored.get("status") == "completed"
                    and stored.get("process_ended") is True
                    and (not request.get("task_relay") or not stored.get("relay_error")
                         and stored.get("relay_next") == "next_step")):
                room = find_room(self.core.state, request["room_id"]) or {}
                schedules = bool(stored.get("relay_pending_schedules")) or any(
                    item.get("proposal_id") == request["proposal_id"] for item in room.get("scheduled_calls", ()))
                if room.get("scheduled_calls"):
                    self.parts.chat.arm_schedule_timer()
                await self.parts.git.commit_finished_task(request, stored["id"])
                if schedules:
                    auto_closed = await self.parts.plan_records.close_accepted_plan(stored["id"], advance_queue=False)
                else:
                    auto_closed = await self.parts.plan_records.close_accepted_plan(stored["id"])
            if stored is not None and stored.get("relay_end_plan") and not stored.get("relay_error"):
                if await self.parts.plan_records.close_accepted_plan(stored["id"], end_plan=True):
                    await self.parts.plan_records.settle_plan_file_off_loop(request["proposal_id"])
                    return False
            if stored is not None:
                from .resume_run import resume_completion
                if await resume_completion(self.core, request, stored):
                    return False
                if (stored.get("status") == "question" and stored.get("process_ended")
                        and request.get("task_relay")):
                    from .relay import relay_waiting_question
                    proposal = require_proposal(self.core.state, request["proposal_id"])
                    await relay_waiting_question(self, request, proposal, stored["id"])
                await self.relay_rejected_task(request, stored["id"])
                reworked = await self.auto_rework_failed_step(request, stored["id"])
                if not reworked:
                    stored_report = find_message(self.core.state, stored["id"])
                    if (defer_relay_sound
                            and (stored_report or {}).get("relay_error_kind") == plan_lifecycle.RELAY_EXHAUSTED):
                        sound_deferred = True
                        if request.get("run_id"):
                            self.core.deferred_attention.add(request["run_id"])
                    else:
                        await self._notify_report_sound(request, stored["id"])
        pending = (self._direct_end_pending(request, pending_message_id)
                   if auto_closed and not request.get("task_relay") else None)
        if request["id"] not in self.core.pending_results and not reworked:
            if pending or auto_closed and schedules:
                await self.parts.plan_records.settle_plan_file_off_loop(request["proposal_id"], advance_queue=False)
                if not pending:
                    await self.parts.plan_queue.advance()
            else:
                await self.parts.plan_records.settle_plan_file_off_loop(request["proposal_id"])
        if pending:
            self.start_user_accept_relay(pending)
        current = find_proposal(self.core.state, request["proposal_id"]) or {}
        waiting_step = (current.get("plan_path") and current.get("plan_lifecycle", {}).get("state")
                        not in ("completed", "discarded") and not plan_progress.at_end(current))
        if (not self.core.storage_error and request["id"] not in self.core.pending_results
                and not waiting_step and not reworked):
            await asyncio.shield(self.start_usage_refresh(request, result))
        return sound_deferred

    async def _mark_failure_unseen(self, room_id):
        def mark(candidate):
            if self.core.is_active_slot() and active_room_id(candidate) == room_id:
                return state_edit.SKIP
            room = find_room(candidate, room_id)
            if room is None or room.get("deleted_at") is not None or room.get("failure_unseen") is True:
                return state_edit.SKIP
            room["failure_unseen"] = True

        saved = await state_edit.edit_async(self.core, mark, rooms=[room_id])
        if saved is not None and not self.core.is_active_slot():
            self.core.notify_project_chats_changed()

    def _direct_end_pending(self, request, message_id):
        from ..plan.completion import DIRECT_END_REASON, user_accept_pending
        proposal = require_proposal(self.core.state, request["proposal_id"])
        report = require_message(self.core.state, message_id)
        return user_accept_pending(proposal, report, request, False, reason=DIRECT_END_REASON)

    async def relay_rejected_task(self, request, message_id):
        from ...plan import lifecycle as plan_lifecycle
        from .finish import record_rejected_wait
        from .relay import relay_waiting_question
        with self.core.project_context(request.get("project_root") or self.core.root):
            if self.core.storage_error:
                return
            found = {}

            def record(candidate):
                report = find_message(candidate, message_id)
                proposal = find_proposal(candidate, request["proposal_id"])
                stored = find_request(candidate, request["id"])
                run = find_run(candidate, request["run_id"])
                if report is None or proposal is None or stored is None or run is None:
                    return state_edit.SKIP
                if report.get("task_question") is not None:
                    found["stored"] = stored
                    return state_edit.SKIP
                if not record_rejected_wait(candidate, stored, run, proposal, report, now_iso()):
                    return state_edit.SKIP
                if report.get("plan_result"):
                    report["plan_result"]["controls"] = plan_lifecycle.control_actions(proposal, report)
                found["stored"] = stored

            await state_edit.edit_async(self.core, record, rooms=[request["room_id"]])
            if "stored" not in found:
                return
            stored = found["stored"]
            proposal = require_proposal(self.core.state, request["proposal_id"])
            question = proposal.get("task_question") or {}
            if (question.get("kind") != "rejected" or question.get("message_id") != message_id
                    or not plan_lifecycle.waiting_question(proposal)):
                return
            await relay_waiting_question(self, stored, proposal, message_id)

    async def auto_rework_failed_step(self, request, message_id):
        from ...plan import lifecycle as plan_lifecycle
        from ..plan.retry import failure_reason
        if self.core.storage_error or request.get("task_relay"):
            return False
        proposal = find_proposal(self.core.state, request["proposal_id"])
        report = find_message(self.core.state, message_id)
        if (not proposal or not proposal.get("plan_path") or not report
                or report.get("process_ended") is not True):
            return False
        progress = proposal.get("plan_progress") or {}
        if plan_progress.report_format_invalid(report):
            return False
        target_key = request.get("target_step") or progress.get("target_step")
        step = (progress.get("steps") or {}).get(target_key)
        if not isinstance(step, dict):
            return False
        controls = (report.get("plan_result") or {}).get("controls") or []
        has_commit_error = bool((report.get("evidence") or {}).get("commit_error"))
        if (("rework" not in controls and not has_commit_error)
                or plan_resume.auto_resume_count(proposal) >= plan_resume.AUTO_RESUME_LIMIT):
            return False

        def append_note(text, note):
            base = (text or "").rstrip()
            return f"{base}\n{note}" if base else note

        reason = " / ".join(failure_reason(report).splitlines()) or (
            report.get("summary") or report.get("text") or server_text(None, "task_resume_previous_failure"))
        original_summary = report.get("summary") or report.get("text", "")
        original_text = report.get("text") or ""

        def begin(candidate):
            cand_proposal = require_proposal(candidate, proposal["id"])
            cand_report = require_message(candidate, message_id)
            if cand_proposal != proposal or cand_report != report:
                return state_edit.SKIP
            plan_resume.consume_auto_resume(cand_proposal, settings=get_settings(candidate))
            cand_report["auto_rework"] = True
            if cand_report.get("plan_result"):
                cand_report["plan_result"]["controls"] = []
            cand_report["summary"] = append_note(original_summary, server_text(None, "task_auto_rework_running", reason=reason))
            cand_report["text"] = append_note(original_text, server_text(None, "task_auto_rework_running", reason=reason))

        if await state_edit.edit_async(self.core, begin, rooms=[proposal["room_id"]]) is None:
            return False
        try:
            from ...storage.chat_storage import request_for_message
            stored_req = request_for_message(self.core.state, report) or {}
            if not (stored_req.get("session_id") or request.get("continue_session_id")):
                raise ValueError(server_text(None, "task_auto_rework_session_missing"))
            preview_state = copy_state(self.core.state)
            preview_proposal = require_proposal(preview_state, proposal["id"])
            preview_report = require_message(preview_state, message_id)
            preview = await self.parts.plan_steps.retry_report(preview_state, preview_proposal, preview_report,
                                               "preview_retry", dict(mode="rework"))
            choice = preview.get("default_choice", "previous")
            check = preview.get("checks", {}).get(choice, {})
            if not check.get("allowed") or check.get("usable") is False:
                choice = "previous"
            rework_state = copy_state(self.core.state)
            rework_proposal = require_proposal(rework_state, proposal["id"])
            rework_report = require_message(rework_state, message_id)
            await self.parts.plan_steps.retry_report(rework_state, rework_proposal, rework_report, "rework",
                                     dict(token=preview["token"], choice=choice,
                                          step=preview["step"], instruction=""))
            return True
        except (Exception, asyncio.CancelledError) as err:
            cancelled = isinstance(err, asyncio.CancelledError)

            def restore(fail_state):
                fail_proposal = require_proposal(fail_state, proposal["id"])
                fail_report = require_message(fail_state, message_id)
                fail_report.pop("auto_rework", None)
                if fail_report.get("plan_result"):
                    fail_report["plan_result"]["controls"] = plan_lifecycle.control_actions(fail_proposal, fail_report)
                if cancelled:
                    fail_report["summary"] = original_summary
                    fail_report["text"] = original_text
                else:
                    fail_report["auto_rework_error"] = str(err)
                    note = server_text(None, "task_auto_rework_failed", detail=err)
                    fail_report["summary"] = append_note(original_summary, note)
                    fail_report["text"] = append_note(original_text, note)

            await state_edit.edit_async(self.core, restore, rooms=[proposal["room_id"]])
            if cancelled:
                raise
            return False

    def start_usage_refresh(self, request, result=None):
        provider = request["agent_id"].split("(", 1)[0]
        running = self.usage_refreshes
        task = running.get(provider)
        if task is not None and not task.done():
            return task
        task = self.core.create_project_task(self._bounded_usage_refresh(request, result),
                                         root=request.get("project_root") or self.core.root)
        running[provider] = task
        task.add_done_callback(lambda done: running.pop(provider, None) if running.get(provider) is done else None)
        return task

    async def _bounded_usage_refresh(self, request, result):
        target_root = request.get("project_root") or self.core.root
        try:
            async with asyncio.timeout(USAGE_REFRESH_TIMEOUT_SECONDS):
                if (result and result.get("usage_limits") and not result.get("failed")
                        and not result.get("execution_error") and not result.get("exhaustion")):
                    await self.refresh_provider_usage(request, result)
                else:
                    await self.refresh_provider_usage(request)
        except Exception as err:
            self._record_usage_failure(target_root, err)

    def _record_usage_failure(self, target_root, err):
        store_records(self.core.store).error("usage_snapshot_failed", f"{type(err).__name__}: {err}",
                                             project_root=target_root)

    async def refresh_provider_usage(self, request, result=None):
        target_root = request.get("project_root") or self.core.root
        with self.core.project_context(target_root):
            if self.core.storage_error:
                return
            provider = request["agent_id"].split("(", 1)[0]
            discovered = deepcopy(setting_value(self.core.state, "agents", []))
            for agent in discovered:
                if agent.get("name") == provider:
                    agent["executable"] = (self.core.profiles.get(request["agent_id"]) or {}).get("executable") or agent.get("executable")
            try:
                manager = self.parts.usage.usage_manager
                applied = result is not None and manager.apply_usage_limits(
                    provider, result["usage_limits"], model=request.get("model") or result.get("model"),
                    billing=request.get("billing") or result.get("billing"))
                snapshot, _ = await manager.get_usage_snapshot(discovered, refresh=not applied, provider=provider)
                if self.core.is_active_slot(target_root):
                    self.core.events.put(dict(type="AI_USAGE_UPDATED", snapshot=deepcopy(snapshot)))
            except Exception as err:
                self._record_usage_failure(target_root, err)
