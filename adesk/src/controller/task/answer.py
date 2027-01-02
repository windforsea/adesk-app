from __future__ import annotations

import asyncio
from ...plan import progress as plan_progress, step_states
from copy import deepcopy
from datetime import datetime

from ...texts import server_text
from ...storage.store_settings import get_settings, state_settings
from ...storage import chat_record
from ...executor.executor_pick import is_executor_exhausted
from ...plan import document as plan_document, lifecycle as plan_lifecycle, resume as plan_resume
from ...plan.proposals_state import all_proposals, find_proposal, require_proposal
from ...project.room_recipient import room_toggle
from ...project.rooms_state import find_room
from ...conversation import session_resume
from ...conversation.basics import all_messages, append_message_item, require_message, require_request
from ...message_rules import is_human_message, step_numbers
from ...identity import find_agent
from ...task.delegation_pick import validated_task_agent
from ...task.start_guard import assert_plan_ended
from .. import core, state_edit
from .step_executor import executor_reason, restore_executor

_QUESTION_KEYS = ("proposal_id", "approval_id", "message_id")


def _check_chat_resume(candidate, proposal, reference):
    question = proposal.get("task_question") or {}
    if (not plan_lifecycle.waiting_question(proposal)
            or question.get("message_id") != reference.get("message_id")
            or question.get("run_id") != proposal.get("run_id")
            or question.get("approval_id") != reference.get("approval_id")):
        raise ValueError(server_text(get_settings(candidate), "task_answer_step_changed"))


def _plan_without_context(candidate, request):
    if request.get("proposal_id"):
        return find_proposal(candidate, request["proposal_id"])
    stopped = plan_resume.stopped_plans(candidate, request["room_id"], request=request)
    if len(stopped) > 1:
        titles = ", ".join(plan_document.title_or_path(proposal) for proposal, _ in stopped)
        raise ValueError(server_text(get_settings(candidate), "chat_resume_plan_ambiguous", titles=titles))
    return next((p for p in reversed(all_proposals(candidate))
                 if p.get("room_id") == request["room_id"] and p.get("approval_id")), None)


def _step_difficulty(proposal, target_step=None, steps=None):
    target = target_step or (proposal.get("plan_progress") or {}).get("target_step")
    if steps is None and proposal.get("plan_path"):
        try:
            steps = plan_document.load(proposal)["steps"]
        except (OSError, ValueError):
            steps = None
    step = next((s for s in steps or () if s.get("key") == target), None)
    return (step or {}).get("difficulty") or proposal.get("difficulty")


def _auto_enabled(state, room_id):
    return room_toggle(find_room(state, room_id) or {}, get_settings(state), "executor_auto") is True


async def safe_executor_usage(controller, settings):
    try:
        return await controller.read_executor_usage(settings)
    except Exception:
        return {}


async def exhaustion_resume_choice(controller, state, proposal, *, target_step=None, usage=None, steps=None, now=None,
                                   blocked=None):
    current_now = now if now is not None else datetime.fromisoformat(core.now_iso())
    target = target_step or (proposal.get("plan_progress") or {}).get("target_step")
    exhausted = plan_resume.exhausted_executors(state, proposal, target_step=target, now=current_now)
    if blocked:
        exhausted.append(blocked)
    if usage is None:
        usage = await safe_executor_usage(controller, state_settings(state))
    difficulty = _step_difficulty(proposal, target_step=target, steps=steps)
    pick, _, _ = controller.recommend_executor(proposal, difficulty, state_settings(state), usage,
                                               exhausted=exhausted)
    first = (deepcopy(pick["first"]) if pick.get("chosen") == "first" and isinstance(pick.get("first"), dict)
             else None)
    return pick, first, exhausted, usage


async def pick_exhausted_resume(controller, state, proposal, *, target_step=None, require_auto=False,
                                usage=None, steps=None, now=None, blocked=None):
    settings = state_settings(state)
    if require_auto and not _auto_enabled(controller.core.state, proposal["room_id"]):
        raise ValueError(server_text(settings, "task_answer_auto_wait"))
    pick, first, exhausted, usage = await exhaustion_resume_choice(
        controller, state, proposal, target_step=target_step, usage=usage, steps=steps, now=now, blocked=blocked)
    if require_auto and not _auto_enabled(controller.core.state, proposal["room_id"]):
        raise ValueError(server_text(settings, "task_answer_auto_wait"))
    if first is None:
        raise ValueError(pick.get("reason") or server_text(settings, "executor_no_recommendation"))
    actual = dict(first, choice="first", reason=executor_reason(settings, "first"))
    agent = validated_task_agent(settings, actual, controller.parts.usage.model_choices())
    return actual, agent, usage, exhausted


def _resume_users(candidate, request, body):
    from ...storage.chat_record import deliveries
    user_ids = set(request.get("user_message_ids", [])) | {request.get("user_message_id")}
    users = [m for m in all_messages(candidate) if m.get("room_id") == request["room_id"]
             and is_human_message(m)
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


def _task_answer(question, answer_message, answer_text, relay_auto_resume, plan_revision):
    marks = {key: deepcopy(question[key]) for key in ("board_hash", "git_changes") if key in question}
    return dict(questions=plan_progress.question_lines(question),
        text=answer_text, kind=question["kind"], **marks,
        message_id=answer_message["id"],
        **({"source": "applicant"} if relay_auto_resume else {}),
        **({"plan_revision": list(plan_revision)} if plan_revision else {}))


class TaskAnswerMixin:
    async def _automatic_resume_answer(self, candidate, request, proposal_id, message, body):
        from .relay import can_answer_question, can_resume_rejected_step, waiting_task_context
        now = datetime.fromisoformat(core.now_iso())
        live = self.core.state
        current = waiting_task_context(live, request["room_id"], request=request, proposal_id=proposal_id, now=now)
        if not current:
            raise ValueError(server_text(get_settings(candidate), "task_answer_auto_wait"))
        if current.get("exhausted"):
            if (current.get("executor_auto") is not True
                    or current.get("auto_resume_count", 0) >= current.get("auto_resume_limit", plan_resume.AUTO_RESUME_LIMIT)):
                raise ValueError(server_text(get_settings(live), "task_answer_auto_wait"))
            proposal = find_proposal(live, proposal_id)
            pick, first, _, _ = await exhaustion_resume_choice(
                self, live, proposal, target_step=current.get("target_step"), now=now)
            current["executor_auto"] = _auto_enabled(self.core.state, request["room_id"])
            current["has_resume_candidate"] = first is not None
            if not can_resume_rejected_step(current):
                if current["executor_auto"] is not True:
                    raise ValueError(server_text(get_settings(self.core.state), "task_answer_auto_wait"))
                raise ValueError(pick.get("reason") or server_text(get_settings(live), "executor_no_recommendation"))
        elif not (can_answer_question(current) or can_resume_rejected_step(current)):
            raise ValueError(server_text(get_settings(candidate), "task_answer_auto_wait"))
        return require_message(candidate, message["id"]), body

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
                proposal = _plan_without_context(candidate, request)
                if proposal:
                    reference = dict(proposal_id=proposal["id"], approval_id=proposal.get("approval_id"))
                    context = dict(run_id=proposal.get("run_id"),
                                   target_step=(proposal.get("plan_progress") or {}).get("target_step"))
            kind = check_resume(candidate, request, proposal, context, reference)
            self.parts.worktrees.assert_run_allowed(self.core.root)
            if kind == "question":
                _check_chat_resume(candidate, proposal, reference)
            wave = wave_resume_source(candidate, proposal, kind)
            if wave:
                text = body if automatic else _resume_users(candidate, request, body)[1]
                return await resume_wave(self, candidate, proposal, kind, text, automatic, *wave,
                                         operations=operations)
            options, _ = operations or (None, None)
            requested = (options or {}).get("requested_step")
            if requested and len(step_numbers(requested)) > 1:
                raise ValueError(server_text(get_settings(candidate), "task_relay_invalid_step", number=requested))
            if kind != "question":
                text = body if automatic else _resume_users(candidate, request, body)[1]
                return await resume_stopped(self, candidate, message, proposal, kind, text, automatic,
                                            operations=operations)
            revision, work = await wait_guard.wait(self.core, candidate, proposal["id"], task_revision.compute(
                self, candidate, proposal, operations))
            if automatic:
                answer, text = await self._automatic_resume_answer(candidate, request, proposal["id"], message, body)
            else:
                users, text = _resume_users(candidate, request, body)
                answer = users[-1]
            other = work is not None and work["next_key"] != context["target_step"]
            executor = (await task_revision.other_executor(
                self, candidate, proposal, target_step=work["next_key"], require_auto=automatic)
                if other and work["next_key"] is not None else None)
            root = self.core.root
            if work is not None:
                outcome = await task_revision.apply(self, candidate, proposal, revision, work, answer=text)
                candidate = self.core.snapshot()
                proposal = require_proposal(candidate, proposal["id"])
            else:
                outcome = None
            if other:
                try:
                    return await task_revision.start_other(self, candidate, proposal, outcome, executor,
                                                           automatic=automatic)
                except (Exception, asyncio.CancelledError):
                    await task_revision.rollback(self, root, outcome["before"], outcome["applied"],
                                                 proposal["id"], proposal["room_id"])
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
            await state_edit.edit_async(self.core, lambda candidate: append_message_item(candidate, held), rooms=[request["room_id"]])
            return None

    def _answerable_request(self, candidate, proposal, question):
        assert_plan_ended(candidate, proposal, "answer")
        previous = require_request(candidate, question["request_id"])
        if previous.get("approval_id") != proposal["approval_id"] or previous.get("proposal_id") != proposal["id"]:
            raise ValueError(server_text(None, "task_answer_run_approval_mismatch"))
        return previous

    def answer_executor(self, candidate, proposal, previous):
        actual = deepcopy(previous.get("executor") or proposal["executor"])
        actual.update(restore_executor(previous, proposal))
        actual.setdefault("choice", proposal["executor"]["choice"])
        agent = find_agent(state_settings(candidate)["agents"], previous["agent_id"])
        if agent is None:
            raise StopIteration
        if not agent["installed"] or not agent["task_enabled"]:
            raise ValueError(server_text(None, "task_resume_executor_unsupported"))
        return actual, agent

    async def answer_waiting_task(self, candidate, payload, *, answer_message, answer_text,
                                  relay_auto_resume=False, plan_revision=None):
        proposal, question = _waiting_question(candidate, payload)
        report = require_message(candidate, question["message_id"])
        previous = self._answerable_request(candidate, proposal, question)
        actual, agent = self.answer_executor(candidate, proposal, previous)
        now = datetime.fromisoformat(core.now_iso())
        target_step = proposal["plan_progress"]["target_step"]
        settings = state_settings(candidate)
        exhausted_list = plan_resume.exhausted_executors(candidate, proposal, target_step=target_step, now=now)
        is_wave = len(previous.get("wave_steps") or ()) > 1
        switched_exhausted = False
        usage = None
        if (not is_wave and question.get("kind") == "rejected"
                and (plan_resume.report_exhaustion_active(candidate, proposal, report, now=now) or exhausted_list)):
            usage = await safe_executor_usage(self, settings)
            switched_exhausted = is_executor_exhausted(actual, exhausted_list, usage, now=now, settings=settings)
        if switched_exhausted:
            actual, agent, _, _ = await pick_exhausted_resume(
                self, candidate, proposal, target_step=target_step,
                require_auto=relay_auto_resume, usage=usage, now=now)
            retry = dict(retry_of=previous["run_id"], retry_mode="answer", retry_choice="first",
                retry_step=target_step,
                task_answer=_task_answer(question, answer_message, answer_text, relay_auto_resume,
                                        plan_revision))
        else:
            resume = session_resume.plan_call(candidate, dict(agent_id=agent["identity"], project_root=self.core.root),
                previous["model"], previous["effort"], {}, execution=previous)
            retry = dict(retry_of=previous["run_id"], retry_mode="answer", retry_choice="previous",
                retry_step=target_step,
                task_answer=_task_answer(question, answer_message, answer_text, relay_auto_resume,
                                        plan_revision))
            if is_wave:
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
        question.update(state="answered", answer_message_id=answer_message["id"])
        report["task_question"] = deepcopy(question)
        return await self.launch_approved_task(candidate, proposal, agent, deepcopy(previous.get("git_baseline")),
            actual["choice"], actual, continue_session=False, retry=retry)
