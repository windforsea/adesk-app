from __future__ import annotations

from ...conversation import request_states
from ...plan import step_states
from copy import deepcopy

from ...texts import server_text
from ...storage.store_settings import get_settings
from ...plan import lifecycle as plan_lifecycle, resume as plan_resume
from ...plan.applicant import is_applicant_call
from ...plan.proposals_state import require_proposal
from ...storage.chat_storage import request_for_message
from ...task.start_guard import assert_plan_ended
from ...conversation import session_resume
from ...conversation.basics import all_messages, all_requests, require_request
from ...conversation.prompt_items import RETRY_INSTRUCTION_PRIORITY_RULE


def check_resume(state, request, proposal, context, reference):
    if not proposal:
        raise ValueError(server_text(get_settings(state), "task_resume_no_suspended_plan"))
    if proposal.get("room_id") != request["room_id"] or not is_applicant_call(state, proposal, request):
        raise ValueError(server_text(get_settings(state), "task_resume_applicant_only"))
    if proposal.get("plan_lifecycle", {}).get("state") in plan_lifecycle.CLOSED:
        raise ValueError(server_text(get_settings(state), "task_resume_plan_ended"))
    if proposal.get("approval_id") != reference.get("approval_id"):
        raise ValueError(server_text(get_settings(state), "task_resume_approval_changed"))
    if ((proposal.get("task_question") or {}).get("judgment_pending")
            or any(r.get("kind") == "assertion_judge" and r.get("status") in request_states.ACTIVE
                   and r.get("proposal_id") == proposal["id"] for r in all_requests(state))):
        raise ValueError(server_text(get_settings(state), "task_resume_judgment_active"))
    assert_plan_ended(state, proposal, "resume")
    if (proposal.get("run_id") != context.get("run_id")
            or proposal.get("plan_progress", {}).get("target_step") != context.get("target_step")):
        raise ValueError(server_text(get_settings(state), "task_resume_step_changed"))
    kind = plan_resume.stopped_kind(state, proposal)
    if kind is None or kind != context.get("resume_kind", "question"):
        raise ValueError(server_text(get_settings(state), "task_resume_suspension_changed"))
    if kind != "question" and plan_resume.latest_report(state, proposal).get("id") != reference.get("message_id"):
        raise ValueError(server_text(get_settings(state), "task_resume_report_changed"))
    return kind


async def resume_stopped(controller, state, request, message, proposal, kind, text, automatic):
    if kind == "boundary":
        if automatic:
            raise ValueError(server_text(None, "task_resume_relay_step_blocked"))
        await controller.show_chat_step_boundary(message, proposal_id=proposal["id"])
        return dict(ok=True)
    report = plan_resume.latest_report(state, proposal)
    previous = request_for_message(state, report) if report else plan_resume.unreported_request(state, proposal)
    actual, agent = controller.answer_executor(state, proposal, previous)
    resume = session_resume.plan_call(state, dict(agent_id=agent["identity"], project_root=controller.core.root),
                                     previous["model"], previous["effort"], {}, execution=previous)
    continued = resume["mode"] == "resume" and controller.parts.plan_steps.task_session_exists(
        actual["cli"], resume.get("session_id"), controller.core.root)
    if not continued and (report or previous.get("session_id")):
        raise ValueError(server_text(None, "task_resume_executor_session_unavailable"))
    if automatic:
        plan_resume.consume_auto_resume(proposal, settings=get_settings(state))
    progress = proposal["plan_progress"]
    step = progress["steps"][progress["target_step"]]
    if step["state"] in step_states.DONE:
        step_states.transition(step, step_states.VERIFICATION_FAILED)
        step.pop("review_message_id", None)
        step.pop("reviewed_at", None)
    if report:
        report["plan_result"].update(review="pending", controls=[])
        report.pop("step_boundary", None)
    retry = dict(retry_of=previous["run_id"], retry_mode="retry", retry_choice="previous",
        retry_step=progress["target_step"], retry_instruction=text, retry_instruction_in_chat=True,
        retry_instruction_block=f"재개 지시: {text}\n{RETRY_INSTRUCTION_PRIORITY_RULE}\n")
    if continued:
        retry.update(continue_session_id=resume["session_id"], strict_resume=True)
    return await controller.launch_approved_task(state, proposal, agent, deepcopy(previous.get("git_baseline")),
        "custom" if previous.get("task_relay") else "direct", actual, continue_session=False, retry=retry)


async def resume_completion(controller, request, report):
    if report.get("relay_error") or not report.get("relay_resume"):
        return False
    state = controller.snapshot()
    proposal = require_proposal(state, request["proposal_id"])
    if plan_resume.auto_resume_count(proposal) >= plan_resume.AUTO_RESUME_LIMIT:
        return False
    relay_request = require_request(state, report["relay_request_id"])
    message = next((m for m in all_messages(state) if m.get("request_id") == relay_request["id"]
                    and m.get("purpose") == "task_relay"), None)
    if message is None:
        return False
    context = plan_resume.waiting_task_context(state, proposal["room_id"], proposal["agent_id"])
    return bool(await controller.parts.task_execution.resume_task_from_chat(dict(relay_request, task_resume=context), message,
                                                       report["relay_resume"], automatic=True))
