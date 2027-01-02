from __future__ import annotations

import asyncio
from ...plan import step_states
from copy import deepcopy

from ...texts import server_text
from ...message_rules import step_numbers
from ...plan.plan_format import DIFFICULTIES
from ...storage.store_settings import get_settings, state_settings
from ...plan import lifecycle as plan_lifecycle, resume as plan_resume
from ...plan import document as plan_document
from ...plan.applicant import is_applicant_call
from ...plan.proposals_state import require_proposal
from ...storage.chat_storage import request_for_message
from ...task.start_guard import assert_plan_ended
from ...conversation import session_resume
from ...conversation.basics import all_messages, all_requests, close_question, require_request
from ...plan import progress as plan_progress
from ...conversation.prompt_files import render_prompt
from ...conversation.prompt_items import RETRY_INSTRUCTION_PRIORITY_RULE
from ..core import now_iso
from . import wait_guard
from .wave_run import WAVE_REPORT_NAME


def check_resume(state, request, proposal, context, reference):
    if not proposal:
        raise ValueError(server_text(get_settings(state), "task_resume_no_suspended_plan"))
    if proposal.get("room_id") != request["room_id"] or not is_applicant_call(state, proposal, request):
        raise ValueError(server_text(get_settings(state), "task_resume_applicant_only"))
    if proposal.get("plan_lifecycle", {}).get("state") in plan_lifecycle.CLOSED:
        raise ValueError(server_text(get_settings(state), "task_resume_plan_ended"))
    if proposal.get("approval_id") != reference.get("approval_id"):
        raise ValueError(server_text(get_settings(state), "task_resume_approval_changed"))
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


def _resume_retry(previous, step, text):
    return dict(retry_of=previous["run_id"], retry_mode="retry", retry_choice="previous", retry_step=step,
                retry_instruction=text, retry_instruction_in_chat=True,
                retry_instruction_block=f"재개 지시: {text}\n{RETRY_INSTRUCTION_PRIORITY_RULE}\n")


def _reopen(progress, keys, report):
    for key in keys:
        step = progress["steps"][key]
        if step["state"] in step_states.DONE:
            step_states.transition(step, step_states.VERIFICATION_FAILED)
            step.pop("review_message_id", None)
            step.pop("reviewed_at", None)
    if report.get("plan_result"):
        report["plan_result"].update(review="pending", controls=[])
    report.pop("step_boundary", None)


def _jump_target(state, proposal, message, automatic, operations=None):
    progress = proposal["plan_progress"]
    if automatic:
        if message is None:
            return None, None
        from ...message_rules import marker_values
        number = marker_values(dict(markers=message.get("markers") or [])).get("작업할단계")
        if not number or progress.get("requested_step") != number:
            return None, None
        document = plan_document.load(proposal)
    else:
        options, error = operations or (None, None)
        if error:
            raise ValueError(error)
        number = (options or {}).get("requested_step")
        if not number:
            return None, None
        document = plan_document.load(proposal)
        plan_progress.check_operations(state, proposal, document, progress["steps"],
                                       dict(requested_step=number), "", "")
    key = next((s["key"] for s in document["steps"] if s["number"] == number), None)
    return (key, number) if key != progress["target_step"] else (None, None)


def _launch(controller, state, proposal, agent, previous, actual, retry):
    return controller.launch_approved_task(state, proposal, agent, deepcopy(previous.get("git_baseline")),
        "custom" if previous.get("task_relay") else "direct", actual, continue_session=False, retry=retry)


async def resume_stopped(controller, state, message, proposal, kind, text, automatic, *, operations=None):
    if kind == "boundary":
        if automatic:
            raise ValueError(server_text(None, "task_resume_relay_step_blocked"))
        await controller.show_chat_step_boundary(message, proposal_id=proposal["id"])
        return dict(ok=True)
    report = plan_resume.latest_report(state, proposal)
    previous = request_for_message(state, report) if report else plan_resume.unreported_request(state, proposal)
    actual, agent = controller.answer_executor(state, proposal, previous)
    jump, jump_number = _jump_target(state, proposal, message, automatic, operations)
    from .revision import replacement_executor
    progress = proposal["plan_progress"]
    replacement = await replacement_executor(controller, state, proposal, actual,
                                              target_step=jump or progress["target_step"], require_auto=automatic)
    retry = _resume_retry(previous, progress["target_step"], text)
    if replacement:
        actual, agent = replacement
        retry["retry_choice"] = actual["choice"]
    elif not jump:
        resume = session_resume.plan_call(state, dict(agent_id=agent["identity"], project_root=controller.core.root),
                                         previous["model"], previous["effort"], {}, execution=previous)
        continued = resume["mode"] == "resume" and await wait_guard.wait(
            controller.core, state, proposal["id"],
            asyncio.to_thread(controller.parts.plan_steps.task_session_exists,
                              actual["cli"], resume.get("session_id"), controller.core.root))
        if continued:
            retry.update(continue_session_id=resume["session_id"], strict_resume=True)
        elif report or previous.get("session_id"):
            raise ValueError(server_text(None, "task_resume_executor_session_unavailable"))
    if automatic:
        plan_resume.consume_auto_resume(proposal, settings=get_settings(state))
    _reopen(progress, [progress["target_step"]], report)
    if jump:
        step_states.transition(progress["steps"][progress["target_step"]], step_states.PENDING, note="", checks=[])
        progress["requested_step"] = jump_number
        retry.pop("retry_step", None)
    return await _launch(controller, state, proposal, agent, previous, actual, retry)


def wave_resume_source(state, proposal, kind):
    if kind == "boundary":
        return None
    report = plan_resume.latest_report(state, proposal)
    previous = request_for_message(state, report) if report else None
    if not previous or len(previous.get("wave_steps") or ()) < 2:
        return None
    if (kind == "question" and not previous.get("wave_delegated")
            and (proposal.get("task_question") or {}).get("kind") != "rejected"):
        return None
    return report, previous


def _wave_delegated_request(state, proposal, previous):
    return next((r for r in reversed(all_requests(state)) if r.get("kind") == "task" and r.get("wave_delegated")
                 and r.get("proposal_id") == proposal["id"] and r.get("approval_id") == previous.get("approval_id")
                 and r.get("wave_steps") == previous["wave_steps"]), None)


async def _jump_from_wave(controller, state, proposal, kind, text, automatic, report, previous,
                          wave, requested, target_key, usage):
    settings = get_settings(state)
    from .revision import replacement_executor
    actual, agent = controller.answer_executor(state, proposal, previous)
    replacement = await replacement_executor(controller, state, proposal, actual, target_step=target_key,
                                             require_auto=automatic, usage=usage)
    if replacement:
        actual, agent = replacement
    if automatic:
        count = plan_resume.consume_auto_resume(proposal, settings=settings)
        if kind == "question":
            (proposal.get("task_question") or {})["auto_resume_count"] = count
    progress = proposal["plan_progress"]
    accepted = (set(report["plan_result"].get("steps") or ())
                if (report.get("plan_result") or {}).get("review") == "accepted" else set())
    for key in wave:
        step = progress["steps"].get(key)
        if not step:
            continue
        if step["state"] in step_states.DONE and key not in accepted:
            step_states.transition(step, step_states.VERIFICATION_FAILED)
            step.pop("review_message_id", None)
            step.pop("reviewed_at", None)
        if step["state"] not in step_states.PASSED:
            step_states.transition(step, step_states.PENDING, note="", checks=[])
    progress["requested_step"] = requested
    if report.get("plan_result"):
        report["plan_result"]["controls"] = []
    report.pop("step_boundary", None)
    if kind == "question":
        close_question(state, proposal.get("task_question") or {})
        proposal["plan_lifecycle"] = dict(state="active", at=now_iso())
    retry = _resume_retry(previous, target_key, text)
    if replacement:
        retry["retry_choice"] = actual["choice"]
    retry.pop("retry_step", None)
    return await _launch(controller, state, proposal, agent, previous, actual, retry)


def _wave_targets(wave, numbers, chosen, rows, settings):
    if chosen:
        targets = step_numbers(chosen)
        if not targets:
            raise ValueError(server_text(settings, "task_relay_invalid_step", number=chosen))
        for number in targets:
            if number not in numbers:
                raise ValueError(server_text(settings, "task_wave_resume_step_outside", number=number,
                                             steps="·".join(numbers)))
        return [numbers[number] for number in targets]
    return [key for index, key in enumerate(wave, 1)
            if (row := rows.get(f"d{index}")) and (not row.get("done") or row.get("question") is not None)]


async def _retry_items(controller, state, proposal, automatic, wave, targets, rows, source, text, usage, steps):
    from .revision import replacement_executor
    items = []
    for key in targets:
        item = f"d{wave.index(key) + 1}"
        row = rows.get(item) or {}
        feedback = text
        if row.get("question") is not None:
            feedback = render_prompt("4_step.md", "wave_answer", value_0=row["question"],
                                     value_1=row.get("report_path", ""), value_2=text)
        entry = dict(item=item, step=key, feedback=feedback)
        executor = row.get("executor") or (source.get("wave_executors") or {}).get(key)
        if executor and executor.get("cli"):
            replacement = await replacement_executor(controller, state, proposal, executor, target_step=key,
                                                     require_auto=automatic, usage=usage, steps=steps)
            if replacement:
                entry["executor"] = replacement[0]
        items.append(entry)
    return dict(agent_id=source["agent_id"], request_id=source["id"], items=items, usage=usage)


async def resume_wave(controller, state, proposal, kind, text, automatic, report, previous, *, operations=None):
    from .answer import safe_executor_usage
    from .revision import replacement_executor
    settings = get_settings(state)
    question = proposal.get("task_question") or {}
    if kind not in ("held", "retry", "question") or kind == "question" and (
            question.get("kind") not in ("question", "rejected") or question.get("message_id") != report.get("id")):
        raise ValueError(server_text(settings, "task_wave_resume_unsupported"))
    wave = list(previous["wave_steps"])
    document = plan_document.load(proposal)
    steps = [step for step in document["steps"] if step["key"] in wave]
    numbers = {step["number"]: step["key"] for step in steps}
    options, error = operations or (None, None)
    if error:
        raise ValueError(error)
    requested = (options or {}).get("requested_step")
    chosen = requested or (report.get("relay_wave_step") if automatic else None)
    if not automatic and requested and len(step_numbers(requested)) == 1 and requested not in numbers:
        plan_progress.check_operations(state, proposal, document, proposal["plan_progress"]["steps"],
                                       dict(requested_step=requested), "", "")
        target_key = next(s["key"] for s in document["steps"] if s["number"] == requested)
        usage = await safe_executor_usage(controller, state_settings(state))
        return await _jump_from_wave(controller, state, proposal, kind, text, automatic, report, previous,
                                     wave, requested, target_key, usage)
    source = previous if previous.get("wave_delegated") else (
        _wave_delegated_request(state, proposal, previous) if chosen else None)
    facts = controller.wave_result(source["agent_id"], source["id"]) if source else {}
    rows = {row["item"]: row for row in facts.get("items") or []}
    targets = _wave_targets(wave, numbers, chosen, rows, settings)
    retry = dict(_resume_retry(previous, wave[0], text), wave_steps=wave)
    actual, agent = controller.answer_executor(state, proposal, previous)
    usage = await safe_executor_usage(controller, state_settings(state))
    if targets and source and rows:
        spec = await _retry_items(controller, state, proposal, automatic, wave, targets, rows, source,
                                  text, usage, steps)
        retry.update(wave_delegated=True, wave_retry=spec)
    else:
        target = previous.get("target_step") or wave[0]
        hardest = max(steps, key=lambda step: DIFFICULTIES.index(step.get("difficulty") or "standard"))
        replacement = await replacement_executor(controller, state, proposal, actual, target_step=target,
                                                 require_auto=automatic, usage=usage, steps=[dict(hardest, key=target)])
        if replacement:
            actual, agent = replacement
            retry["retry_choice"] = actual["choice"]
        path = (controller.core.store.runtime_dir(controller.core.root, previous["agent_id"], previous["id"])
                / WAVE_REPORT_NAME)
        retry["retry_context"] = render_prompt("4_step.md", "wave_resume", value_0=path.as_posix() if path.is_file()
                                               else server_text(settings, "task_wave_no_report"))
    if automatic:
        count = plan_resume.consume_auto_resume(proposal, settings=settings)
        if kind == "question":
            question["auto_resume_count"] = count
    _reopen(proposal["plan_progress"], wave, report)
    if kind == "question":
        question.update(state="answered", answer_message_id=None)
        report["task_question"] = deepcopy(question)
        proposal["plan_lifecycle"] = dict(state="active", at=now_iso())
    return await _launch(controller, state, proposal, agent, previous, actual, retry)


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
    context = plan_resume.waiting_task_context(state, proposal["room_id"], proposal["agent_id"],
                                               proposal_id=proposal["id"])
    return bool(await controller.parts.task_execution.resume_task_from_chat(dict(relay_request, task_resume=context), message,
                                                       report["relay_resume"], automatic=True))
