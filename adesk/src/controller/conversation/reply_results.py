# -*- coding: utf-8 -*-
from __future__ import annotations

from ...conversation import request_states
from ...conversation.prompt_files import read_section
from ...texts import server_text
from ...storage import chat_record
from . import billing_request

import asyncio
from copy import deepcopy
import uuid

from ... import finish_trace
from ...identity import canonical_ai
from ...storage.chat_record import deliveries
from ...conversation import completion
from ...conversation.basics import all_messages, find_request, find_run, is_completed_reply, require_request, require_run
from ...conversation.desk_guide import waiting_step
from ...cli_runner.call_usage import merge_call_usage
from ...cli_runner.progress import reset_clock
from ...message_rules import is_request_answer, parse_markers
from ...plan import lifecycle, resume
from ...plan.applicant import is_applicant_call
from ...plan.proposals_state import all_proposals, find_proposal
from ...storage.store_settings import state_settings
from ...task.start_guard import StartBlocked, assert_plan_ended
from .. import state_edit


def _same_turn_messages(state, request):
    return [m for m in state["messages"]
            if any(d.get("request_id") == request["id"] and d.get("status") == "same_turn"
                   for d in deliveries(m, agent_id=request["agent_id"]))]



def rejoin_markers(body, retry_text):
    revised = parse_markers(retry_text)
    return body + "\n" + "\n".join(m["text"] for m in revised["markers"]), revised


def _trace_id(request):
    return request.get("process_request_id") or request["id"]


def exhaustion_notice(core, request, error, result=None):
    if request.get("task_resume"):
        return None
    from ..task.relay import call_relay_exhaustion
    try:
        found = call_relay_exhaustion(core, dict(request, id=_trace_id(request)), error, result)
    except ValueError:
        return None
    if not found:
        return None
    info, settings = found["exhaustion"], state_settings(core.state)
    agent = canonical_ai(request["agent_id"])
    if info.get("kind") == "api_credit":
        return server_text(settings, "chat_credit_exhausted", agent=agent)
    limit_type = str(info.get("limit_type") or "")
    window = "five_hour" if limit_type == "five_hour" else "weekly" if limit_type.startswith("seven_day") else None
    clock = reset_clock(info.get("resets_at"))
    return server_text(
        settings, "chat_usage_exhausted", agent=agent,
        limit=server_text(settings, "chat_usage_limit", limit=server_text(settings, "executor_window_" + window)) if window else "",
        reset=server_text(settings, "chat_usage_reset", reset=clock) if clock else "")


def with_exhaustion_notice(notice, text):
    return f"{notice}\n{text}" if notice and text else notice or text


def _record_applicant_exhaustion(state, request, failed, exhaustion):
    if failed:
        reference = (request.get("task_resume") or {}).get("task_response") or {}
        proposal = find_proposal(state, reference.get("proposal_id"))
        if (not exhaustion or not is_applicant_call(state, proposal, request)
                or proposal.get("approval_id") != reference.get("approval_id")
                or proposal.get("run_id") != request["task_resume"].get("run_id")
                or proposal.get("status") in ("approved", "running")
                or not resume.stopped_kind(state, proposal)):
            return
        report = resume.latest_report(state, proposal)
        if report and not report.get("relay_pending"):
            lifecycle.set_relay_exhaustion(proposal, report, exhaustion)
        return
    for proposal in all_proposals(state):
        if (proposal.get("room_id") == request["room_id"]
                and proposal.get("plan_lifecycle", {}).get("state") not in lifecycle.CLOSED
                and is_applicant_call(state, proposal, request)):
            lifecycle.clear_relay_exhaustion(state, proposal)


def _copy_billing_usage(target, result):
    if "billing" in result:
        target["billing"] = result["billing"]
    if "usage" in result:
        target["usage"] = deepcopy(result["usage"])


class RunsResultsMixin:
    def apply_pending_reply(self, state, request_id, result):
        request = find_request(state, request_id)
        if request is not None:
            _copy_billing_usage(request, result)
        message_stamp = None
        if "message_id" in result and "created_at" in result:
            message_stamp = (result["message_id"], result["created_at"])
        if not self.core.engine.complete(state, request_id, result["agent_id"], result["text"],
                                         failed=result["failed"], message_stamp=message_stamp):
            return
        message = next(item for item in all_messages(state) if is_request_answer(item, request_id))
        if result.get("chat"):
            self.apply_chat_outcome(state, message, result["chat"])
        self.parts.plan_review.apply_message_effects(state, message, result.get("executor_usage"))

    async def record_conversation_result(self, request, result, chat):
        trace = _trace_id(request)
        if not result.get("failed"):
            with finish_trace.span(trace, "marker_repair"):
                result = await self._repair_chat_markers(request, result)
        delivered = _same_turn_messages(self.core.state, request)
        if chat and delivered:
            chat = deepcopy(chat)
            chat["cursor"] = delivered[-1]["id"]
        chat_outcome = self._chat_outcome(request, chat, result) if chat else None
        raw_usage = deepcopy(result.get("usage")) if isinstance(result, dict) and isinstance(result.get("usage"), dict) else {}
        from ...message_rules import step_options, submission_path
        from ...task.report_rules import task_resume_body
        executor_usage = None
        if submission_path(result.get("text")):
            with finish_trace.span(trace, "executor_usage"):
                executor_usage = await self.parts.task_execution.read_executor_usage(state_settings(self.core.state))
        is_queue_check = bool(self.find_run(request["run_id"]).get("queue_check_proposal_id"))
        exhaustion = None
        if result.get("failed") and (request.get("task_resume") or is_queue_check):
            from ..task.relay import call_relay_exhaustion
            try:
                exhaustion = await asyncio.to_thread(call_relay_exhaustion, self.core, dict(request, id=trace),
                                                      result.get("execution_error") or "", result)
            except ValueError:
                exhaustion = None
        text = result["text"]
        if result.get("failed"):
            notice = await asyncio.to_thread(exhaustion_notice, self.core, request,
                                             result.get("execution_error") or "", result)
            text = with_exhaustion_notice(notice, text)
        saved = await self._finish(request, text, failed=result.get("failed", False), usage=raw_usage,
                                   chat=chat_outcome, executor_usage=executor_usage, relay_exhaustion=exhaustion)
        await self._live_turn_saved(request)
        if saved is False:
            if self.find_run(request["run_id"]).get("stopped_by_user"):
                self.parts.task_execution.start_usage_refresh(request)
            return
        message = next((m for m in self.core.state["messages"] if m.get("request_id") == request["id"]
                        and is_completed_reply(m)), None)
        ending = None
        marker_text = "\n".join(m["text"] for m in (message or {}).get("markers", []))
        if message and not result.get("failed") and not is_queue_check:
            if message.get("schedule_requests") or message.get("schedule_cancel_ids"):
                run = self.find_run(request["run_id"])
                if saved and not run.get("stopped_by_user"):
                    await self.apply_message_schedules(message["room_id"], run, message)
            await self.apply_chat_delegation_stops(request, message)
            from ...plan import document as plan_document, lifecycle as plan_lifecycle, progress as plan_progress
            from ...message_rules import marker_values
            values = marker_values(parse_markers(marker_text))
            found = {}

            def open_proposal(state):
                return next((p for p in reversed(all_proposals(state))
                    if p.get("room_id") == message["room_id"] and p.get("approval_id")
                    and p.get("plan_lifecycle", {}).get("state") not in plan_lifecycle.CLOSED), None)

            def requests_step(proposal):
                return bool(proposal and values.get("작업할단계") and not {"재개", "신청"}.intersection(values))

            def step_needed(state):
                proposal = open_proposal(state)
                if requests_step(proposal):
                    return True
                found["proposal"] = deepcopy(proposal)
                return False

            def request_step(candidate):
                proposal = found["proposal"] = open_proposal(candidate)
                if not requests_step(proposal):
                    return state_edit.SKIP
                number = values["작업할단계"]
                document = plan_document.load(proposal)
                plan_progress.check_operations(candidate, proposal, document, {}, dict(requested_step=number), "", "")
                proposal.setdefault("plan_progress", plan_progress.initial(proposal))["requested_step"] = number

            await state_edit.edit_async(self.core, request_step, rooms=[message["room_id"]], needed=step_needed)
            proposal = found["proposal"]
            if "계획종료" in values:
                ending = proposal
        body = task_resume_body(marker_text) if message and not is_queue_check else None
        if body is not None and not result.get("failed") and self.find_run(request["run_id"])["kind"] == "mention":
            with finish_trace.span(trace, "task_resume"):
                await self.parts.task_execution.resume_task_from_chat(request, message, body, operations=step_options(marker_text))
        if not result.get("failed") and message is not None and not is_queue_check:
            self._enqueue_chat_delegation(request, message)
        if not is_queue_check:
            with finish_trace.span(trace, "implementation_control"):
                await self.parts.task_review.apply_implementation_controls(request["id"])
        if ending:
            await self._end_plan_from_chat(trace, message, ending)
        elif (message and not result.get("failed") and not is_queue_check
                and self.find_run(request["run_id"])["kind"] == "mention"
                and any(m["name"] == "단계수락" for m in message.get("markers", []))):
            try:
                waiting = waiting_step(self.core.state, message["room_id"])
                with finish_trace.span(trace, "step_accept"):
                    if waiting and waiting[1] is None:
                        proposal = waiting[0]
                        report = resume.latest_report(self.core.state, proposal)
                        await self.parts.plan_records.review_task_report_async(report["id"], proposal["approval_id"], "accept",
                                                       by_user=False)
                    else:
                        await self.parts.task_execution.show_chat_step_boundary(message)
            except Exception as err:
                self.core.events.put(dict(type="ERROR", error=server_text(None, "chat_step_boundary_failed", err=err)))
                await self.record_step_accept_failure_async(message, err)
        with finish_trace.span(trace, "usage_refresh"):
            self.parts.task_execution.start_usage_refresh(request, result)
        if not result.get("failed"):
            with finish_trace.span(trace, "background_terminated"):
                await self._record_background_terminated(request, result.get("terminated_processes"))

    async def _end_plan_from_chat(self, trace, message, proposal):
        plan_id = proposal["id"]
        try:
            if any(m["name"] == "단계수락" for m in message.get("markers", [])):
                report = resume.last_plan_report(self.core.state, plan_id)
                if report:
                    with finish_trace.span(trace, "accept_held_relay"):
                        await self.parts.task_execution.accept_held_relay(proposal, report)
            if await self.parts.task_execution.end_relay_plan(plan_id):
                with finish_trace.span(trace, "plan_settle"):
                    await self.parts.plan_records.settle_plan_file_off_loop(plan_id)
                return
            reason = self._plan_end_failure(plan_id)
        except Exception as err:
            reason = err
        if reason:
            await self.record_step_accept_failure_async(message, reason, "plan_end")

    def _plan_end_failure(self, plan_id):
        proposal = find_proposal(self.core.state, plan_id)
        if proposal is None or (proposal.get("plan_lifecycle") or {}).get("state") in lifecycle.CLOSED:
            return None
        try:
            assert_plan_ended(self.core.state, proposal, "end")
        except StartBlocked as err:
            return err
        report = resume.last_plan_report(self.core.state, plan_id)
        if report is None:
            return server_text(None, "chat_plan_end_no_report")
        detail = (report.get("evidence") or {}).get("commit_error")
        return server_text(None, "task_commit_failed", detail=detail) if detail else server_text(
            None, "plan_result_close_run_active")

    def _failure_notice(self, message, err, action):
        return chat_record.notice_message(
            message["room_id"], server_text(None, f"chat_{action}_failed", err=err), f"{action}_failed",
            request_id=None, source_message_id=message["id"])

    async def record_step_accept_failure_async(self, message, err, action="step_accept"):
        try:
            notice = self._failure_notice(message, err, action)
            await state_edit.edit_async(self.core, lambda candidate: candidate["messages"].append(notice), rooms=[message["room_id"]])
        except Exception as error:
            self.core.events.put(dict(type="ERROR", error=server_text(None, f"chat_{action}_record_failed", error=error)))

    async def _repair_chat_markers(self, request, result):
        parsed, errors = completion.reply_markers(self.core.state, request, result["text"])
        if not errors:
            return result
        repair = dict(original_text=result["text"])
        prompt = "표시 형식 오류:\n" + "\n".join(errors) + "\n" + read_section("2_chat.md", "marker_repair")
        retry, usage = await self.resume_for_markers(request, result, prompt) or (None, None)
        if retry is not None and "error" in retry:
            errors = [str(retry["error"])]
        elif retry is not None:
            combined, revised = rejoin_markers(parsed["body"], retry["text"])
            _, errors = completion.reply_markers(self.core.state, request, combined)
            errors = revised["errors"] + errors
            if retry.get("failed"):
                errors = [retry["text"]] + errors
            repair["response_text"] = retry["text"]
        if errors:
            repair["errors"] = errors
            combined = parsed["body"]
        merged = dict(result, text=combined)
        if retry is not None:
            merged["usage"] = usage
            if "session" in retry:
                merged["session"] = retry["session"]
            combined_terminated = list(result.get("terminated_processes") or []) + list(
                retry.get("terminated_processes") or []
            )
            if combined_terminated:
                merged["terminated_processes"] = combined_terminated
        await state_edit.edit_async(self.core, lambda candidate: require_request(candidate, request["id"])
                                    .update(marker_repair=repair), rooms=[request["room_id"]])
        return merged

    async def resume_for_markers(self, request, result, prompt):
        session_id = ((result.get("session") or {}).get("session_id")
                      or (request.get("chat_session") or {}).get("session_id"))
        if not session_id:
            return None
        retry_request = dict(request, chat_session=self.chat_args(request, "resume", session_id))
        try:
            retry = await self.retry_marker_reply(retry_request, prompt, session_id)
        except Exception as err:
            retry = dict(usage=getattr(err, "usage", {}) or {}, error=err)
        finally:
            for key in ("process_owner", "pid", "billing"):
                if key in retry_request:
                    request[key] = retry_request[key]
        return retry, merge_call_usage(result.get("usage") or {}, retry.get("usage") or {})

    async def _retry_in_process(self, entry, task, process_id, prompt):
        future = asyncio.get_running_loop().create_future()
        entry["marker_retry"] = future
        entry.pop("marker_retry_delivery", None)
        entry.pop("marker_retry_same_turn", None)

        def finished(completed):
            if not future.done():
                future.set_exception(RuntimeError("표시 재요청의 답을 받기 전에 실행이 끝났습니다."))

        task.add_done_callback(finished)
        try:
            delivered = await self.core.runner.deliver(process_id, prompt, [])
            if delivered["status"] not in ("same_turn", "next_turn"):
                if not self._live_input_open(process_id):
                    return None
                raise RuntimeError("같은 세션에 표시 재요청을 전달하지 못했습니다.")
            if delivered["status"] == "next_turn" and delivered.get("delivery_id") is not None:
                entry["marker_retry_delivery"] = delivered["delivery_id"]
            elif delivered["status"] == "same_turn":
                entry["marker_retry_same_turn"] = True
            return await future
        finally:
            entry.pop("marker_retry", None)
            entry.pop("marker_retry_delivery", None)
            entry.pop("marker_retry_same_turn", None)
            task.remove_done_callback(finished)
            if not future.done():
                future.cancel()

    async def retry_marker_reply(self, request, prompt, session_id):
        process_id = request.get("process_request_id") or request["id"]
        entry = getattr(self.core, 'live_inputs', {}).get(process_id)
        task = (entry or {}).get("task")
        if task is not None and not task.done() and self._live_input_open(process_id):
            retried = await self._retry_in_process(entry, task, process_id, prompt)
            if retried is not None:
                return retried
        await self._await_live_process_end(task)
        turn_events = []
        wait_state = {"active": False}

        def on_event(event):
            if event.get("type") == "BACKGROUND_WAIT":
                wait_state["active"] = bool(event.get("active"))
            elif event.get("type") == "TURN_COMPLETED":
                turn_events.append(dict(
                    result=deepcopy(event.get("result") or {}),
                    after_wait=bool(event.get("after_wait")),
                    command_wait=wait_state["active"],
                ))
                return
            self.on_request_event(request, event)

        with self.using_session(session_id):
            await billing_request.prepare_request(self.core, request)
            await billing_request.publish_request(self, request)
            result = await self.core.runner.run(
                request, prompt, self.core.profiles.get(request["agent_id"]),
                self.core.store.runtime_dir(self.core.root, request["agent_id"], request["id"]),
                on_event)
        if len(turn_events) > 1 and isinstance(result, dict):
            merged_usage = {}
            for item in turn_events:
                merged_usage = merge_call_usage(merged_usage, item["result"].get("usage") or {})
            primary = next((item["result"] for item in turn_events if not item["after_wait"]), turn_events[-1]["result"])
            merged = dict(
                result,
                text=primary.get("text", result.get("text", "")),
                usage=merged_usage or deepcopy(result.get("usage") or {}),
                turn_events=turn_events,
            )
            if primary.get("session") and not merged.get("session"):
                merged["session"] = primary["session"]
            return merged
        return result

    def _record_continued_failure(self, candidate, request, res_dict, relay_exhaustion):
        if not res_dict["failed"]:
            return None
        run = require_run(candidate, request["run_id"])
        current = require_request(candidate, request["id"])
        if current["status"] != request_states.COMPLETED or run.get("stopped_by_user"):
            return None
        missing_live_error = server_text(None, "chat_live_result_missing")
        if run["status"] == request_states.FAILED and run.get("error") != missing_live_error:
            return False
        if run["status"] not in (request_states.RUNNING, request_states.FAILED):
            return None
        delivery_match = next(((m, d) for m in candidate["messages"]
                               for d in deliveries(m, run_id=run["id"], agent_id=request["agent_id"])
                               if d.get("request_id") == request["id"]
                               and d.get("status") == "next_turn"
                               and not d.get("reply_request_id")), None)
        message_obj, delivery = delivery_match if delivery_match else (None, None)
        if run["status"] == request_states.RUNNING:
            if delivery is not None:
                turn_request = self.core.engine.continue_request(candidate, request["id"], delivery["delivery_id"])
            else:
                turn_request = self.core.engine.continue_after_wait(candidate, request["id"])
            _copy_billing_usage(turn_request, res_dict)
            accepted = self.core.engine.complete(
                candidate, turn_request["id"], res_dict["agent_id"], res_dict["text"],
                failed=True, message_stamp=(res_dict["message_id"], res_dict["created_at"]))
            if not accepted:
                return None
            message = next(item for item in all_messages(candidate) if is_request_answer(item, turn_request["id"]))
        else:
            user_message_id = message_obj["id"] if message_obj is not None else current.get("user_message_id")
            turn_request = {key: current.get(key) for key in
                            ("run_id", "room_id", "agent_id", "model", "effort", "stage", "kind")}
            turn_request["user_message_id"] = user_message_id
            for key in ("implementation_task_request_id", "consultation", "work_root", "worktree_offer"):
                if key in current:
                    turn_request[key] = current[key]
            request_states.transition_request(
                turn_request, request_states.RUNNING,
                id=uuid.uuid4().hex, turn=run["turn"] + 1, pid=None, error=None,
                created_at=res_dict["created_at"], process_request_id=request["id"],
            )
            request_states.transition_request(turn_request, request_states.FAILED, error=res_dict["text"])
            _copy_billing_usage(turn_request, res_dict)
            candidate["requests"].append(turn_request)
            if delivery is not None:
                delivery["reply_request_id"] = turn_request["id"]
            run["max_turns"] += 1
            run["live_turns"] = run.get("live_turns", 0) + 1
            text = res_dict["text"]
            request_states.transition_run(run, request_states.FAILED, error=text, updated_at=res_dict["created_at"])
            message = dict(
                id=res_dict["message_id"], room_id=run.get("room_id"), run_id=run["id"],
                request_id=turn_request["id"], sender=res_dict["agent_id"], text=text, raw_text=text,
                created_at=res_dict["created_at"], status="failed",
            )
            if "billing" in turn_request:
                message["billing"] = turn_request["billing"]
            if user_message_id:
                message["user_message_id"] = user_message_id
            candidate.setdefault("messages", []).append(message)
        if res_dict.get("chat"):
            self.apply_chat_outcome(candidate, message, res_dict["chat"])
        _record_applicant_exhaustion(candidate, turn_request, True, relay_exhaustion)
        return True

    async def _finish(self, request, text, failed, usage=None, chat=None, executor_usage=None, relay_exhaustion=None):
        async with self.core.project_save_lock():
            has_owner = "process_owner" in request
            owner = request["process_owner"] if has_owner else None
            if has_owner:
                self.core.pending_owners[request["id"]] = owner
            saved = find_request(self.core.state, request["id"]) or {}
            run = self.find_run(request["run_id"])
            stopped_chat = run.get("kind") == "mention" and saved.get("status") in request_states.ACTIVE
            if (failed and run.get("stopped_by_user") and (stopped_chat or saved.get("status") in (
                    request_states.CANCELLED, request_states.COMPLETED))):
                def close(latest):
                    if stopped_chat:
                        self.core.engine.stop(latest, request["run_id"])

                await state_edit.edit_async(self.core, close, rooms=[request["room_id"]])
                if has_owner and self.core.pending_owners.get(request["id"]) is owner:
                    self.core.pending_owners.pop(request["id"], None)
                return False
            unsaved = self.core.pending_results.get(request["id"])
            if failed and unsaved is not None and not unsaved["failed"]:
                return False
            message_id, created_at = chat_record.new_stamp()
            res_dict = dict(
                agent_id=request["agent_id"], text=text, failed=failed,
                message_id=message_id, created_at=created_at,
            )
            if request.get("billing") in ("api", "subscription"):
                res_dict["billing"] = request["billing"]
            if usage:
                res_dict["usage"] = deepcopy(usage)
            if chat:
                res_dict["chat"] = deepcopy(chat)
            if executor_usage is not None:
                res_dict["executor_usage"] = deepcopy(executor_usage)
            self.core.pending_results[request["id"]] = res_dict
            saving = {}

            def save(candidate):
                if self.core.pending_results.get(request["id"]) is res_dict:
                    self.core.pending_results.pop(request["id"], None)
                accepted = saving["accepted"] = any(m["id"] == res_dict["message_id"] for m in candidate["messages"])
                if accepted:
                    _record_applicant_exhaustion(candidate, request, failed, relay_exhaustion)
                    if failed and relay_exhaustion:
                        saved_run = find_run(candidate, request["run_id"])
                        if saved_run and saved_run.get("queue_check_proposal_id"):
                            saved_msg = next((m for m in candidate["messages"] if m["id"] == res_dict["message_id"]), None)
                            if saved_msg is not None:
                                saved_msg["exhaustion"] = deepcopy(relay_exhaustion["exhaustion"])
                else:
                    continued = self._record_continued_failure(candidate, request, res_dict, relay_exhaustion)
                    if continued is not None:
                        saving["accepted"] = continued
                        return
                    error = server_text(None, "chat_reply_save_rejected", id=request['id'])
                    run = require_run(candidate, request["run_id"])
                    request_states.transition_run(run, request_states.FAILED, error=error)
                    current = require_request(candidate, request["id"])
                    if current["status"] in request_states.ACTIVE:
                        request_states.transition_request(current, request_states.FAILED, error=error)
                    self.core.events.put(dict(type="ERROR", request_id=request["id"], run_id=request["run_id"], error=error))

            try:
                await state_edit.edit_async(self.core, save,
                                            rooms=state_edit.reply_rooms(self.core.state, request["room_id"], text))
            except BaseException:
                self.core.pending_results.setdefault(request["id"], res_dict)
                raise
            accepted = saving["accepted"]
            if has_owner and self.core.pending_owners.get(request["id"]) is owner:
                self.core.pending_owners.pop(request["id"], None)
            if accepted:
                finish_trace.mark(_trace_id(request), "saved")
            return accepted
