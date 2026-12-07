from __future__ import annotations

import asyncio
from ...conversation import request_states
from ...plan import step_states
from copy import deepcopy

from ...texts import server_text
from ...storage.store_settings import get_settings
from ...storage import chat_record
from ...plan import lifecycle as plan_lifecycle, resume as plan_resume
from ...plan.applicant import is_applicant_call
from ...plan.proposals_state import all_proposals, find_proposal, require_proposal
from ...conversation import session_resume
from ...conversation.basics import all_messages, all_requests, append_message_item, require_message, require_request
from ...identity import canonical_ai
from ...message_rules import is_human_message
from ...project.rooms_state import find_room
from ...storage.store_settings import is_assertion_judge_enabled, is_test_enabled, state_settings
from ...task.start_guard import assert_plan_ended
from .. import state_edit
from ..core import now_iso
from .step_executor import restore_executor

_QUESTION_KEYS = ("proposal_id", "approval_id", "message_id")


def _mark_question_judgment(controller, request, message_id, key):
    def mark(candidate):
        require_message(candidate, message_id)["task_question"][key] = True
        require_proposal(candidate, request["proposal_id"])["task_question"][key] = True

    state_edit.edit(controller.core, mark, rooms=[request["room_id"]])


def _record_question_judgment(controller, request, message_id, outcome):
    from .assertion_judge import record_question_judgment

    def record(candidate):
        report = require_message(candidate, message_id)
        record_question_judgment(candidate, report, outcome)

    state_edit.edit(controller.core, record, rooms=[request["room_id"]])


def _check_chat_resume(candidate, request, proposal, context, reference):
    if not proposal:
        raise ValueError(server_text(get_settings(candidate), "task_answer_question_missing"))
    if proposal.get("approval_id") != reference.get("approval_id"):
        raise ValueError(server_text(get_settings(candidate), "task_answer_approval_changed"))
    if proposal.get("room_id") != request["room_id"] or not is_applicant_call(candidate, proposal, request):
        raise ValueError(server_text(get_settings(candidate), "task_resume_applicant_only"))
    question = proposal.get("task_question") or {}
    if (question.get("judgment_pending") or any(r.get("kind") == "assertion_judge"
            and r.get("status") in request_states.ACTIVE and r.get("proposal_id") == proposal["id"]
            for r in all_requests(candidate))):
        raise ValueError(server_text(get_settings(candidate), "task_resume_judgment_active"))
    assert_plan_ended(candidate, proposal, "resume")
    if (question.get("state") != "waiting" or question.get("message_id") != reference.get("message_id")
            or question.get("run_id") != context.get("run_id")
            or proposal.get("run_id") != context.get("run_id")
            or not plan_lifecycle.waiting_question(proposal)
            or question.get("approval_id") != reference.get("approval_id")
            or proposal.get("plan_progress", {}).get("target_step") != context.get("target_step")):
        raise ValueError(server_text(get_settings(candidate), "task_answer_step_changed"))


def _automatic_resume_answer(candidate, request, message, body):
    from .relay import can_answer_question, can_resume_rejected_step, can_resume_rejection, waiting_task_context
    current = waiting_task_context(candidate, request["room_id"], request=request)
    if not current or not (can_resume_rejection(current) or can_answer_question(current)
                           or can_resume_rejected_step(current)):
        raise ValueError(server_text(get_settings(candidate), "task_answer_auto_wait"))
    return require_message(candidate, message["id"]), body


def _resume_users(candidate, request, body):
    from ...storage.chat_record import deliveries
    user_ids = set(request.get("user_message_ids", [])) | {request.get("user_message_id")}
    users = [m for m in all_messages(candidate) if m.get("room_id") == request["room_id"]
             and is_human_message(m) and not m.get("deleted_at")
             and (m["id"] in user_ids or any(d.get("request_id") == request["id"]
                  and d.get("status") == "same_turn" for d in deliveries(m)))]
    if not users:
        raise ValueError(server_text(get_settings(candidate), "task_answer_user_message_missing"))
    return users, "사용자 메시지:\n" + "\n\n".join(m["text"] for m in users) + "\n\n중계 AI 정리:\n" + body


def _waiting_question(candidate, payload):
    explicit = payload.get("task_response")
    if not isinstance(explicit, dict) or set(explicit) != set(_QUESTION_KEYS):
        raise ValueError(server_text(get_settings(candidate), "task_answer_approval_link_invalid"))
    waiting = [p for p in all_proposals(candidate) if p.get("room_id") == payload["room_id"]
               and p["id"] == explicit["proposal_id"] and plan_lifecycle.waiting_question(p)]
    if len(waiting) != 1:
        raise ValueError(server_text(get_settings(candidate), "task_answer_reopen_current"))
    proposal = waiting[0]
    question = proposal["task_question"]
    if (explicit != {k: question[k] for k in _QUESTION_KEYS}
            or question["approval_id"] != proposal.get("approval_id")
            or question["run_id"] != proposal.get("run_id")):
        raise ValueError(server_text(get_settings(candidate), "task_answer_approval_changed"))
    return proposal, question


def _task_answer(question, report, human, text, assertion_judgment, relay_auto_resume, discarded, plan_revision):
    marks = {key: deepcopy(question[key]) for key in ("board_hash", "git_changes") if key in question}
    discarded = list(dict.fromkeys((discarded or []) + (question.get("discarded") or [])))
    return dict(questions=deepcopy(question["questions"] + question.get("user_questions", [])),
        text=text, kind=question["kind"],
        message_id=human["id"] if human else (assertion_judgment.get("message_id") or report["id"]),
        assertion_judgment=deepcopy(report.get("assertion_judgment")), **marks,
        **({"source": "applicant"} if relay_auto_resume else {}), **({"discarded": discarded} if discarded else {}),
        **({"plan_revision": list(plan_revision)} if plan_revision else {}))


class TaskAnswerMixin:
    async def judge_task_question(self, request, message_id):
        with self.core.project_context(request.get("project_root") or self.core.root):
            from .relay import relay_waiting_question
            report = require_message(self.core.state, message_id)
            if (report.get("status") == "question" and not report.get("assertion_requests")
                    and report.get("user_questions") and report.get("process_ended") and request.get("task_relay")):
                proposal = require_proposal(self.core.state, request["proposal_id"])
                await relay_waiting_question(self, request, proposal, message_id)
                return
            if not is_test_enabled(self.core.state):
                if report.get("status") == "question" and report.get("process_ended") and request.get("task_relay"):
                    proposal = require_proposal(self.core.state, request["proposal_id"])
                    await relay_waiting_question(self, request, proposal, message_id)
                return
            from .assertion_judge import run_assertion_judge
            if (report.get("status") != "question" or not report.get("assertion_requests")
                    or not report.get("process_ended") or report.get("assertion_judgment") is not None):
                return
            if not is_assertion_judge_enabled(self.core.state):
                _mark_question_judgment(self, request, message_id, "judgment_skipped")
                if request.get("task_relay"):
                    proposal = require_proposal(self.core.state, request["proposal_id"])
                    await relay_waiting_question(self, request, proposal, message_id)
                return
            proposal = require_proposal(self.core.state, request["proposal_id"])
            _mark_question_judgment(self, request, message_id, "judgment_pending")
            try:
                outcome = await run_assertion_judge(self, request, proposal, report)
            except Exception as error:
                outcome = dict(accepted=None, error=server_text(None, "task_judge_failed", detail=str(error) or type(error).__name__))
            _record_question_judgment(self, request, message_id, outcome)
            if outcome["accepted"] is True:
                candidate = self.core.snapshot()
                question = require_message(candidate, message_id)["task_question"]
                payload = dict(room_id=request["room_id"], task_response={key: question[key] for key in _QUESTION_KEYS})
                try:
                    await self.answer_waiting_task(candidate, payload, assertion_judgment=outcome)
                    return
                except ValueError as error:
                    outcome["resume_error"] = str(error)
                    _record_question_judgment(self, request, message_id, outcome)
            await relay_waiting_question(self, request, proposal, message_id)

    async def resume_task_from_chat(self, request, message, body, *, automatic=False, operations=None):
        from . import revision as task_revision
        from . import wait_guard
        candidate = self.core.snapshot()
        context = request.get("task_resume") or {}
        reference = context.get("task_response") or {}
        proposal = find_proposal(candidate, reference.get("proposal_id"))
        try:
            from .resume_run import check_resume, resume_stopped, resume_wave, wave_resume_source
            if proposal is None and not context:
                proposal = next((p for p in reversed(all_proposals(candidate))
                                 if p.get("room_id") == request["room_id"] and p.get("approval_id")), None)
                if proposal:
                    reference = dict(proposal_id=proposal["id"], approval_id=proposal.get("approval_id"))
                    context = dict(run_id=proposal.get("run_id"),
                                   target_step=(proposal.get("plan_progress") or {}).get("target_step"))
            kind = check_resume(candidate, request, proposal, context, reference)
            wave = wave_resume_source(candidate, proposal, kind)
            if wave:
                text = body if automatic else _resume_users(candidate, request, body)[1]
                return await resume_wave(self, candidate, proposal, kind, text, automatic, *wave)
            if kind != "question":
                text = body if automatic else _resume_users(candidate, request, body)[1]
                return await resume_stopped(self, candidate, request, message, proposal, kind, text, automatic)
            _check_chat_resume(candidate, request, proposal, context, reference)
            revision, work = await wait_guard.wait(self.core, candidate, proposal["id"], task_revision.compute(
                self, candidate, proposal, operations))
            if automatic:
                answer, text = _automatic_resume_answer(candidate, request, message, body)
            else:
                users, text = _resume_users(candidate, request, body)
                answer = users[-1]
            other = work is not None and work["next_key"] != context["target_step"]
            executor = task_revision.other_executor(candidate, proposal) if other and work["next_key"] is not None else None
            root, before = self.core.root, deepcopy(candidate) if other else None
            outcome = task_revision.apply(self, candidate, proposal, message["id"], revision, work, answer=text)
            if other:
                applied = deepcopy(candidate)
                try:
                    return await task_revision.start_other(self, candidate, proposal, outcome, executor)
                except (Exception, asyncio.CancelledError):
                    task_revision.rollback(self, root, before, applied, proposal["id"], proposal["room_id"])
                    raise
            plan_revision = revision["summary"] if outcome is not None and revision["changes"] else None
            return await self.answer_waiting_task(candidate, dict(room_id=request["room_id"], task_response=reference),
                answer_message=answer, answer_text=text, relay_auto_resume=automatic, plan_revision=plan_revision)
        except (OSError, ValueError, RuntimeError) as error:
            message_id, created_at = chat_record.new_stamp()
            held = dict(id=message_id, room_id=request["room_id"], sender="ADesk",
                        request_id=None, status="completed", created_at=created_at, text=server_text(get_settings(candidate), "task_resume_held", detail=error))
            if getattr(error, "reason", None):
                held["resume_hold"] = dict(reason=error.reason)
            state_edit.edit(self.core, lambda candidate: append_message_item(candidate, held), rooms=[request["room_id"]])
            return None

    def accept_assertion_judgment(self, payload):
        return self.core.call(self._accept_assertion_judgment(payload))

    async def _accept_assertion_judgment(self, payload):
        self.core.assert_ready()
        room = find_room(self.core.state, payload.get("room_id"))
        if room is None or room.get("deleted_at") is not None:
            raise ValueError(server_text(None, "task_answer_test_room_missing"))
        if not isinstance(payload.get("task_response"), dict):
            raise ValueError(server_text(None, "task_answer_test_approval_link_required"))
        return await self.answer_waiting_task(self.core.snapshot(), payload, accept_assertions=True)

    def _answerable_request(self, candidate, proposal, question, report, accept_assertions):
        judging = [r for r in all_requests(candidate) if r.get("kind") == "assertion_judge"
                   and r.get("status") == request_states.RUNNING and r.get("task_report_id") == question["message_id"]]
        judgment_pending = bool(judging or question.get("judgment_pending") and question["run_id"] in self.core.tasks)
        if accept_assertions and (judgment_pending or not report.get("assertion_requests")):
            raise ValueError(server_text(None, "task_answer_test_judged_only"))
        execution = dict(candidate, requests=[r for r in all_requests(candidate) if r not in judging])
        assert_plan_ended(execution, proposal, "answer")
        previous = require_request(candidate, question["request_id"])
        if previous.get("approval_id") != proposal["approval_id"] or previous.get("proposal_id") != proposal["id"]:
            raise ValueError(server_text(None, "task_answer_run_approval_mismatch"))
        return previous

    def answer_executor(self, candidate, proposal, previous):
        actual = deepcopy(previous.get("executor") or proposal["executor"])
        actual.update(restore_executor(previous, proposal))
        actual.setdefault("choice", proposal["executor"]["choice"])
        agent = next(a for a in state_settings(candidate)["agents"] if a["identity"] == previous["agent_id"])
        if not agent["installed"] or not agent["task_enabled"]:
            raise ValueError(server_text(None, "task_resume_executor_unsupported"))
        return actual, agent

    async def answer_waiting_task(self, candidate, payload, *, answer_message=None, assertion_judgment=None,
                                   accept_assertions=False, answer_text=None, relay_auto_resume=False, discarded=None,
                                   plan_revision=None):
        proposal, question = _waiting_question(candidate, payload)
        report = require_message(candidate, question["message_id"])
        previous = self._answerable_request(candidate, proposal, question, report, accept_assertions)
        if accept_assertions:
            from .assertion_judge import record_question_judgment
            assertion_judgment = dict(accepted=True, by="user", error=None,
                text=server_text(None, "task_answer_test_accepted"), at=now_iso())
            record_question_judgment(candidate, report, assertion_judgment)
        human = answer_message
        if human is None and question.get("user_questions"):
            state_edit.put(self.core, candidate, rooms=[proposal["room_id"]])
            return dict(ok=True, run_id=question["run_id"], waiting_for_answer=True)
        text = answer_text if answer_text is not None else human["text"] if human else ""
        actual, agent = self.answer_executor(candidate, proposal, previous)
        resume = session_resume.plan_call(candidate, dict(agent_id=agent["identity"], project_root=self.core.root),
            previous["model"], previous["effort"], {}, execution=previous)
        retry = dict(retry_of=previous["run_id"], retry_mode="answer", retry_choice="previous",
            retry_step=proposal["plan_progress"]["target_step"],
            task_answer=_task_answer(question, report, human, text, assertion_judgment, relay_auto_resume, discarded,
                                    plan_revision))
        if len(previous.get("wave_steps") or ()) > 1:
            retry["wave_steps"] = list(previous["wave_steps"])
        if resume["mode"] == "resume":
            retry["continue_session_id"] = resume["session_id"]
        if relay_auto_resume:
            question["auto_resume_count"] = plan_resume.consume_auto_resume(proposal, settings=get_settings(candidate))
        step = proposal["plan_progress"]["steps"][proposal["plan_progress"]["target_step"]]
        if question["kind"] == "rejected" and step["state"] in step_states.DONE:
            step_states.transition(step, step_states.VERIFICATION_FAILED)
            step.pop("review_message_id", None)
            step.pop("reviewed_at", None)
            if report.get("plan_result"):
                report["plan_result"]["review"] = "pending"
                report["plan_result"].pop("reviewed_at", None)
        question.update(state="answered", answer_message_id=human["id"] if human else None)
        question.pop("judgment_pending", None)
        report["task_question"] = deepcopy(question)
        return await self.launch_approved_task(candidate, proposal, agent, deepcopy(previous.get("git_baseline")),
            actual["choice"], actual, continue_session=False, retry=retry)
