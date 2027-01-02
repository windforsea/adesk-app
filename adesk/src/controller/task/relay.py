from __future__ import annotations

from ...conversation import request_states
from ...plan import step_states
from ...texts import server_text
from ...storage import chat_record
from ...storage.store_settings import get_settings, ui_language, state_settings
from ..conversation import billing_request
from .. import state_edit

import asyncio
from copy import deepcopy
from datetime import datetime
import inspect
import json
import re
from pathlib import Path
import uuid
import time

from ...conversation.schedule_rules import MIN_DELAY_SECONDS

from ...plan import resume as plan_resume
from ...plan.resume import waiting_task_context, can_resume_rejected_step, can_answer_question
from ...git import host_commit, host_staging
from ...project import project_map
from ...project.rooms_state import find_room, require_room
from ...plan import board_files as plan_board_files, document as plan_document, lifecycle as plan_lifecycle, progress as plan_progress
from ...plan.applicant import relay_effort
from ...plan.proposals_state import require_proposal
from ...cli_runner.call_usage import merge_call_usage
from ...cli_runner.progress import exhaustion_result, task_exhaustion
from ...conversation import session_resume
from ...conversation.basics import (
    all_messages, append_request, find_message, find_request, require_message, require_request,
)
from ...conversation.desk_guide import (
    prepare_shared_blocks, relay_state_line, prepare_memory_guide,
)
from ...conversation.guide_ledger import select_call
from ...conversation.applicant_guide import wave_steps
from ...conversation.prompt_files import read_section, render_prompt
from ...conversation.prompting import session_handoff, session_size_line
from ...conversation.delivery import omitted_history_line, select_agent_messages
from ...identity import CLI_NAMES, canonical_ai
from ...message_rules import check_markers, is_human_message, marker_list, marker_values, parse_markers, valid_commit_message
from .. import core
from .relay_review import relay_stdout_path, review_items, step_summary
from .relay_turns import RelayTurnSession, resolve_followup_errors, select_retry_turn, turn_failure_error
from ..conversation.reply_results import rejoin_markers
from .outcome import REPORT_ABSENT, REPORT_FAILURE
from ..conversation import session_discard
from ..conversation.session_discard import SessionWaitTimeout, relay_session


def _omitted_history(count):
    return [dict(sender="ADesk", text=omitted_history_line(count))] if count else []


def _new_session_history(state, room, agent_id=None):
    handoff = session_handoff(state, room, "none")
    return [dict(sender="ADesk", text=handoff)] if handoff else []


def waiting_task_prompt(context, payload=None):
    if context is None:
        return None
    excluded = {"task_response", "run_id", "target_step", "applicant_agent_id", "auto_resume_count", "executor_auto",
                "exhausted", "has_resume_candidate"}
    if payload is not None:
        excluded.update({"step_number", "step_title", "questions"})
        if "user_questions" in payload:
            excluded.add("user_questions")
    return {key: deepcopy(value) for key, value in context.items()
            if key not in excluded and value not in (None, "", [], {})}


def commit_failure_only(proposal, task, report):
    progress = proposal.get("plan_progress") or {}
    target = task.get("target_step") or progress.get("target_step")
    step = progress.get("steps", {}).get(target) or {}
    question = report.get("task_question") or {}
    codes = question.get("reason_codes")
    if codes is None:
        codes = ["commit_failed" if reason.startswith("커밋 실패: ") else "other"
                 for reason in question.get("questions") or []]
    return (step.get("state") in step_states.DONE and bool((report.get("evidence") or {}).get("commit_error"))
            and bool(codes) and all(code == "commit_failed" for code in codes))


def relay_failure(error):
    detail = str(error) or type(error).__name__
    return dict(error_kind="relay_failed", error=re.sub(r"^(?:중계 실패:\s*)+", "", detail) or detail)


def call_relay_exhaustion(core, request, error, result=None):
    stdout = relay_stdout_path(core, request)
    if stdout is None:
        return None
    stderr = stdout.with_name(f"stderr_{request['id']}.log")

    def lines(path):
        try:
            return path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return []

    exhaustion = task_exhaustion(canonical_ai(request["agent_id"]), (result or {}).get("returncode") or 1,
                                 lines(stdout), lines(stderr) or str(error).splitlines(), billing=request.get("billing"))
    if not exhaustion and getattr(error, "kind", None) == "exhausted":
        exhaustion = exhaustion_result("exhausted")
    if exhaustion:
        return dict(error_kind=plan_lifecycle.RELAY_EXHAUSTED, exhaustion=exhaustion,
                    error=server_text(get_settings(core.state), "task_relay_exhausted"))


def relay_human_update(proposal, relay=None):
    if relay and relay.get("error"):
        return None
    progress = proposal.get("plan_progress") or {}
    target = progress.get("target_step")
    if not target or not proposal.get("plan_path"):
        return None
    try:
        steps = plan_document.load(proposal)["steps"]
    except (OSError, ValueError):
        return None
    step = next((s for s in steps if s["key"] == target), None)
    if step is None:
        return None
    try:
        language = plan_board_files.board_language(proposal["project_root"], proposal["plan_path"])
    except (OSError, ValueError, KeyError):
        language = plan_board_files.human_language("")
    label = plan_progress.state_label(progress.get("steps", {}).get(target, {}).get("state"), dict(ui_language=language))
    line = plan_board_files.current_line(language, step["number"], step["title"], label)
    return f"### {plan_board_files.human_titles(language)[1]}\n{line}"


async def flush_room_followups(chat, room_id, root=None):
    flush = getattr(chat, "flush_chat_followups", None)
    if room_id and callable(flush):
        flushed = flush(room_id, root=root)
        if inspect.isawaitable(flushed):
            await flushed


async def relay_waiting_question(controller, request, proposal, message_id, *, relay_request_id=None):
    request = find_request(controller.core.state, request.get("id")) or request
    report = require_message(controller.core.state, message_id)
    relay_task = dict(request, relay_request_id=relay_request_id) if relay_request_id else request
    try:
        relay = await run_task_relay(controller.core, relay_task, proposal, report, report.get("evidence"), None)
    except Exception as err:
        if relay_request_id is None:
            raise
        relay = dict(request_id=relay_request_id, message_id=chat_record.new_id(), usage={}, **relay_failure(err))
    saved = {}

    def save(candidate):
        report = require_message(candidate, message_id)
        if relay_request_id is not None:
            if report.get("relay_pending") != relay_request_id:
                return state_edit.SKIP
            report.pop("relay_pending")
        room = require_room(candidate, request["room_id"])
        saved["proposal"] = require_proposal(candidate, proposal["id"])
        controller.apply_task_relay(candidate, saved["proposal"], report, relay, room)

    await state_edit.edit_async(controller.core, save, rooms=[request["room_id"]])
    if not saved:
        return
    try:
        await controller.parts.chat.resend_queued_inputs_async(request["run_id"])
        proposal = saved["proposal"]
        owner = controller.core.pending_owners.get(relay["request_id"], {})
        if owner.get("cleanup_status") in ("exited", "reaped"):
            controller.core.pending_owners.pop(relay["request_id"], None)
        human = relay_human_update(proposal, relay)
        if human is not None:
            await controller.parts.plan_records.apply_board_updates_async([dict(board_update=dict(proposal_id=proposal["id"], human=human))])
        if relay.get("end_plan") and not relay.get("error"):
            if await controller.end_relay_plan(proposal["id"]):
                await controller.parts.plan_records.settle_plan_file_off_loop(proposal["id"])
            elif (proposal.get("plan_lifecycle") or {}).get("state") not in plan_lifecycle.CLOSED:
                latest_report = require_message(controller.core.state, message_id)
                detail = (latest_report.get("evidence") or {}).get("commit_error")
                reason = (server_text(None, "task_commit_failed", detail=detail) if detail
                          else server_text(None, "plan_result_close_run_active"))
                source = find_message(controller.core.state, relay["message_id"]) or latest_report
                await controller.parts.chat.record_step_accept_failure_async(source, reason, "plan_end")
            return
        body = relay.get("resume_body")
        if body is not None and not relay.get("error"):
            relay_request = require_request(controller.core.state, relay["request_id"])
            message = require_message(controller.core.state, relay["message_id"])
            requested = relay.get("requested_step")
            operations = (dict(requested_step=requested), None) if requested else None
            await controller.resume_task_from_chat(relay_request, message, body, automatic=True,
                                                    operations=operations)
    finally:
        await flush_room_followups(
            controller.parts.chat,
            request["room_id"],
            request.get("project_root") or controller.core.root,
        )


def prepare_first_board(root, proposal):
    document = plan_document.load(proposal)
    human = relay_human_update(proposal) or ""
    current = plan_board_files.current_work(human) or ""
    return plan_board_files.prepare(root, proposal, document, current)


def _read_relay_board(path, previous):
    if path is None:
        return ""
    text = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    return text if text != previous["human_text"] else ""


async def _repair_relay_reply(controller, request, result, path, previous, kind, context):
    original = result.get("text", "")
    context["now"] = time.time()
    parsed = parse_markers(original)
    marker_errors = check_markers(kind, parsed, context)
    if not marker_errors:
        return result, parsed, await asyncio.to_thread(_read_relay_board, path, previous), []
    prompt = ("중계 형식 오류:\n" + "\n".join(marker_errors) + f"\n보드 파일: {path.as_posix() if path else '없음'}\n"
              + read_section("2_chat.md", "marker_repair") + "\n")
    repaired = await controller.parts.chat.resume_for_markers(request, result, prompt)
    if repaired is None:
        return result, parsed, "", marker_errors
    retry, usage = repaired
    result = dict(result, usage=usage)
    if "error" in retry:
        return result, parsed, "", [str(retry["error"]) or type(retry["error"]).__name__]
    if retry.get("session"):
        result["session"] = retry["session"]
    for key in ("process_ended", "scope_evidence"):
        if key in retry:
            result[key] = retry[key]
    retry, followups = select_retry_turn(kind, retry)
    failure = turn_failure_error(retry)
    if failure:
        return result, parsed, "", [failure]
    if retry.get("terminated_processes"):
        result["terminated_processes"] = list(result.get("terminated_processes") or []) + list(
            retry.get("terminated_processes") or []
        )
    result["text"], revised = rejoin_markers(parsed["body"], retry.get("text", ""))
    context["now"] = time.time()
    parsed = parse_markers(result["text"])
    marker_errors = revised["errors"] + check_markers(kind, parsed, context)
    for followup in followups:
        marker_errors = resolve_followup_errors(kind, parsed, marker_errors, followup)
    return result, parsed, await asyncio.to_thread(_read_relay_board, path, previous), marker_errors


def relay_excluded_markers(kind, *, completed=True, can_resume=False, can_answer=False, hub=False):
    excluded = () if kind == "completion_relay" and completed and not hub else ("예약호출",)
    if kind == "completion_relay" and not completed:
        return excluded + ("단계수락", "구현지시")
    if (kind == "rejected_relay" and not can_resume) or (kind == "question_relay" and not can_answer):
        return excluded + ("재개",)
    return excluded


def _relay_stage_data(kind, payload, history, *, commit_only=False,
                      last_step=False, can_resume=False, can_answer=False, completed=True,
                      exhausted_resume=False, excluded=None):
    if excluded is None:
        excluded = relay_excluded_markers(kind, completed=completed, can_resume=can_resume, can_answer=can_answer)
    if kind == "completion_relay":
        relay_kind = "완료 중계"
        condition = f"같은 단계 자동 재개 {plan_resume.AUTO_RESUME_LIMIT}회까지, 마지막 단계: {'예' if last_step else '아니오'}"
    elif kind == "user_accept_relay":
        relay_kind = "사용자 수락 중계"
        condition = "본문만 쓰고 보드는 고치지 않음"
    elif kind == "rejected_relay":
        relay_kind = "커밋 반려 중계" if commit_only else "반려 중계"
        if can_resume and exhausted_resume:
            condition = "자동 [재개] 허용: 예, 한도 소진 이어 하기 허용(④여도 [재개] 가능)"
        elif can_resume:
            condition = "자동 [재개] 허용: 예, ①·② 사유면 [재개] 가능"
        else:
            condition = "자동 [재개] 허용: 아니오"
    else:
        relay_kind = "질문 대기 중계"
        if can_answer:
            condition = "자동 [재개] 허용: 예, 되돌리기 쉬운 판단은 [재개] 가능"
        else:
            condition = "자동 [재개] 허용: 아니오"
    allowed = f"{marker_list(kind, excluded)} ({condition})"
    data_json = json.dumps(dict(report=payload, conversation=history), ensure_ascii=False, separators=(",", ":"))
    return render_prompt("5_relay.md", "main", value_0=relay_kind, value_1=allowed) + "\n" + data_json


async def run_task_relay(controller, task, proposal, report, evidence, board, *, user_accept=None):
    blocked = controller.parts.worktrees.run_blocked(controller.root, busy=False)
    if blocked:
        raise ValueError(blocked)
    async with controller.chat_call(task["room_id"],
                                    controller.session_call_key(proposal["agent_id"], proposal["model"])):
        return await _run_task_relay(controller.parts.task_execution, task, proposal, report, evidence, board,
                                     user_accept=user_accept)


def user_accept_payload(proposal, report, forced):
    evidence = report.get("evidence") or {}
    details = report.get("details") or {}
    target = (proposal.get("plan_progress") or {}).get("target_step")
    try:
        steps = plan_document.load(proposal)["steps"]
    except (OSError, ValueError):
        steps = None
    step = next((s for s in steps or () if s["key"] == target), dict(number=target, title=""))
    payload = dict(status=report.get("status"), forced=forced, step=step_summary(step, steps),
                   summary=report.get("summary"), commit_message=report.get("commit_message") or "없음")
    for key, value in (*review_items(evidence, details),
                       ("map_audit", report.get("map_audit"))):
        if value:
            payload[key] = deepcopy(value)
    return payload


async def _run_task_relay(controller, task, proposal, report, evidence, board, *, user_accept=None):
    async with relay_session(controller.parts.chat, task, proposal, own=user_accept is None) as ready:
        return await _relay_call(controller, task, proposal, report, evidence, board, user_accept, ready)


async def _exhaustion_relay_info(controller, state, task, proposal, report, steps, now):
    active = plan_resume.active_exhaustions(report, now=now)
    if not active:
        return None, None
    from .answer import exhaustion_resume_choice
    target = task.get("target_step") or (proposal.get("plan_progress") or {}).get("target_step")
    raw_executor = task.get("executor") or {}
    if not raw_executor.get("cli") and task.get("agent_id"):
        try:
            raw_executor = dict(cli=CLI_NAMES.get(canonical_ai(task["agent_id"])),
                                model=task.get("model"), effort=task.get("effort"))
        except ValueError:
            raw_executor = {}
    usage = None
    choices = []
    for entry in active:
        key = entry.get("target_step") or target
        _, first, _, usage = await exhaustion_resume_choice(
            controller, state, proposal, target_step=key, steps=steps, now=now, usage=usage)
        executor = entry if entry.get("cli") else raw_executor
        choices.append(dict(
            executor={k: executor[k] for k in ("cli", "model", "effort") if executor.get(k)},
            resets_at=plan_lifecycle.exhaustion_reset(entry), kind=entry.get("kind"),
            next_executor=({k: first[k] for k in ("cli", "model", "effort") if first.get(k)} if first else None),
        ))
        if entry.get("target_step"):
            choices[-1]["target_step"] = key
    info = dict(items=choices) if report.get("wave_exhaustions") else choices[0]
    return info, all(choice["next_executor"] for choice in choices)


async def _relay_result_data(controller, state, task, proposal, report, evidence, rejected, plan, board_path, *, now):
    from .relay_review import build_payload, relay_stdout_path

    document = await asyncio.to_thread(plan_document.load, deepcopy(proposal)) if proposal.get("plan_path") else None
    steps = document["steps"] if document is not None else None
    exhaustion_info, has_resume_candidate = (
        await _exhaustion_relay_info(controller, state, task, proposal, report, steps, now)
        if rejected or report.get("status") == "question" else (None, None))
    last_step = next_number = None
    if not rejected and report.get("status") != "question" and document is not None:
        following = deepcopy(proposal)
        progress = following.get("plan_progress") or {}
        target = task.get("target_step") or progress.get("target_step")
        for key in task.get("wave_steps") or [target]:
            if key in progress.get("steps", {}):
                step_states.transition(progress["steps"][key], step_states.VERIFIED, records=controller.core.store.records)
        following = plan_progress.next_step(following, document=document)
        last_step, next_number = following is None, (following or {}).get("number")
    audit_inputs = None
    if last_step:
        audit_state = dict(state, messages=[m for m in all_messages(state) if m["id"] != report.get("id")] + [
            dict(report, proposal_id=proposal["id"], evidence=evidence or {})])
        audit_inputs = plan_lifecycle.mapping_audit_inputs(audit_state, proposal)
    calls = [asyncio.to_thread(
        build_payload, controller.core.root, relay_stdout_path(controller.core, task),
        deepcopy(task), deepcopy(proposal), deepcopy(report), deepcopy(evidence), rejected,
        dict(mode=plan["mode"], session_id=plan.get("session_id")),
        steps=steps, exhaustion_info=exhaustion_info,
    )]
    if audit_inputs is not None:
        calls.append(asyncio.to_thread(plan_lifecycle.check_mapping_audit, controller.core.root, *audit_inputs))
    results = await asyncio.gather(*calls, return_exceptions=True)
    for result in results:
        if isinstance(result, BaseException):
            raise result
    payload, snapshot = results[0]
    payload["board_path"] = board_path
    payload.update(auto_resume_count=plan_resume.auto_resume_count(proposal),
                   auto_resume_limit=plan_resume.AUTO_RESUME_LIMIT)
    if last_step is not None:
        payload["last_step"] = last_step
    if last_step:
        payload["map_audit"] = results[1]
    return payload, snapshot, bool(last_step), next_number, has_resume_candidate, bool(exhaustion_info)


async def _prepare_relay_call(controller, state, room, task, proposal, report, evidence, user_accept):
    now = core.now_iso()
    current_now = datetime.fromisoformat(now)
    request = dict(id=task.get("relay_request_id") or uuid.uuid4().hex, kind="task_relay", run_id=task["run_id"],
                   room_id=room["id"], agent_id=proposal["agent_id"], proposal_id=proposal["id"],
                   model=proposal["model"], effort=relay_effort(state, proposal), turn=2,
                   created_at=now, pid=None, error=None, project_root=controller.core.root)
    request_states.transition_request(request, request_states.RUNNING)
    await billing_request.prepare_request(controller.core, request, state_settings(state))
    plan = session_resume.plan_call(state, request, request["model"], request["effort"], {},
                                    slot=controller.parts.chat.session_slot(request))
    request["chat_session"] = controller.parts.chat.chat_args(request, plan["mode"], plan.get("session_id"))
    board_path = plan_board_files.board_relative(proposal["plan_path"]) if proposal.get("plan_path") and user_accept is None else ""
    relayed = user_accept is None
    rejected = relayed and (report.get("task_question") or {}).get("kind") == "rejected"
    if user_accept is not None:
        payload, snapshot, last_step, next_number = deepcopy(user_accept), None, False, None
        has_resume_candidate, exhausted_resume = None, False
    else:
        payload, snapshot, last_step, next_number, has_resume_candidate, exhausted_resume = await _relay_result_data(
            controller, state, task, proposal, report, evidence, rejected, plan, board_path, now=current_now)
    waiting = relayed and report.get("status") == "question"
    if waiting:
        payload.update(status="question", summary=report.get("summary"),
                       questions=deepcopy((report.get("task_question") or {}).get("questions", [])),
                       user_questions=deepcopy((report.get("task_question") or {}).get("user_questions", [])))
    if waiting or rejected:
        context = plan_resume.waiting_task_context(state, room["id"], proposal["agent_id"],
                                                   proposal_id=proposal["id"],
                                                   has_resume_candidate=has_resume_candidate,
                                                   now=current_now)
        request["task_resume"] = context
        prompt_context = waiting_task_prompt(context, payload)
        if prompt_context is not None:
            payload["waiting_task"] = prompt_context
    if plan["mode"] == "resume":
        diff = [m for m in plan.get("diff", []) if m.get("id") != report.get("id")]
        messages, omitted = select_agent_messages(state, diff, request["agent_id"], request["model"])
        history = [{key: m.get(key) for key in ("sender", "text")}
                   for m in messages if is_human_message(m)] + _omitted_history(omitted)
    else:
        history = _new_session_history(state, room, request["agent_id"])
    kind = ("user_accept_relay" if user_accept is not None
            else "rejected_relay" if rejected else "question_relay" if waiting else "completion_relay")
    context = request.get("task_resume") or {}
    commit_only = rejected and commit_failure_only(proposal, task, report)
    permissions = dict(can_resume=bool(context and can_resume_rejected_step(context)),
                       can_answer=bool(context and can_answer_question(context)),
                       completed=report.get("status") == "completed")
    excluded = relay_excluded_markers(kind, hub=bool(room.get("hub")), **permissions)
    stage_data = _relay_stage_data(kind, payload, history, commit_only=commit_only, last_step=last_step,
                                   exhausted_resume=exhausted_resume, excluded=excluded, **permissions)
    wave = (payload.get("wave") or {}).get("steps") if not waiting else None
    if wave:
        stage_data = wave_steps([step["number"] for step in wave]) + "\n" + stage_data
    controller.parts.chat.prepare_memory(request)
    await prepare_memory_guide(request)
    structure = await asyncio.to_thread(project_map.index_block, controller.core.root)
    shared = await prepare_shared_blocks(state, controller.core.store.data_dir, controller.core.root,
                                         room_id=room["id"], work_root=request.get("work_root"))
    request.update(await asyncio.to_thread(
        controller.parts.worktrees.call_fields,
        controller.core.root,
        room=room,
        computer=bool(request.get("work_root")),
    ))
    record = plan.get("record") if plan["mode"] == "resume" else None
    selected = select_call(state, request, kind, excluded, record=record, structure=structure,
                           shared_blocks=shared, commit_only=commit_only, wave=bool(wave))
    state_line = relay_state_line(state, room["id"], work_root=request.get("work_root"))
    size = session_size_line(record, get_settings(state))
    prompt = "\n".join(filter(None, (size, selected.chat_header(state, request),
                                     controller.parts.chat.temporary_line(request), state_line, stage_data)))

    def add_request(latest):
        if find_room(latest, room["id"]) is None:
            raise ValueError(server_text(None, "task_relay_room_disappeared"))
        append_request(latest, deepcopy(request))

    await state_edit.edit_async(controller.core, add_request, rooms=[room["id"]])
    rules_context = dict(project_root=controller.core.root, excluded_markers=excluded,
        now=time.time(), active_proposal_id=proposal["id"], work_root=request.get("work_root"), completed=report.get("status") == "completed",
        commit_message_needed=bool(task.get("commit_message_needed")),
        automatic_resume=can_resume_rejected_step(context) if rejected else can_answer_question(context))
    try:
        previous = plan_board_files.load(controller.core.root, proposal["plan_path"]) if board_path else None
        path = plan_board_files.board_path(controller.core.root, proposal["plan_path"]) if board_path else None
        if proposal.get("plan_path") and proposal.get("project_root") and user_accept is None:
            rules_context["step_numbers"] = [s["number"] for s in plan_document.load(proposal)["steps"]]
    except Exception as error:
        if not task.get("relay_request_id"):
            def fail(latest):
                saved = require_request(latest, request["id"])
                request_states.transition_request(saved, request_states.FAILED,
                    error=relay_failure(error)["error"], updated_at=core.now_iso())

            await state_edit.edit_async(controller.core, fail, rooms=[room["id"]])
        raise
    if kind == "completion_relay":
        rules_context.update(last_step=last_step, next_step_number=next_number)
    used_blocks = selected.blocks
    return request, plan, prompt, kind, last_step, rules_context, used_blocks, path, previous, snapshot


def _relay_session_record(controller, request, used_blocks, outcome, session_id, session, *, previous):
    return session_resume.record_after_call(
        previous=previous, session_id=session_id,
        model=request["model"], effort=request["effort"], blocks=used_blocks,
        cursor_message_id=outcome["message_id"], request_id=request["id"],
        measured_tokens=session.get("context_tokens"), now=core.now_iso(),
        context_usage=session.get("context_usage"),
        cwd=Path(controller.core.root).as_posix() if canonical_ai(request["agent_id"]) == "Claude" else None,
        pc_id=controller.core.store.records.pc_id(),
        compacted=bool(session.get("compacted")))


async def _apply_relay_reply(controller, task, request, plan, result, parsed, human, errors, used_blocks, outcome, now):
    outcome["usage"] = deepcopy(result.get("usage") or {})
    outcome.update(chat=result.get("text", ""), next=None, board_human=human)
    if errors:
        detail = " · ".join(errors) if ui_language(None) == "ko" else server_text(None, "task_relay_board_check_format")
        outcome.update(chat=parsed["body"], board_human="",
                       board_warning=server_text(None, "task_relay_board_format_warning", detail=detail))
    else:
        values = marker_values(parsed)
        if "예약호출" in values:
            outcome["scheduled_calls"] = parsed["schedule_requests"]
            for item in outcome["scheduled_calls"]:
                if outcome["last_step"] and item["trigger"] == "time" and item["run_at"] <= now + MIN_DELAY_SECONDS:
                    item["priority_proposal_id"] = request["proposal_id"]
        if "스테이징" in values:
            paths = [line.strip()[2:].strip() for line in values["스테이징"].splitlines() if line.strip()]
            skipped = await asyncio.to_thread(host_staging.stage, controller.core.root, paths, task.get("git_baseline"))
            if skipped:
                outcome["git_warning"] = server_text(None, "git_staging_skipped", paths=", ".join(skipped))
        outcome["resume_body"] = values.get("재개")
        outcome["next"] = "next_step" if "단계수락" in values else None
        outcome["end_plan"] = "계획종료" in values
        outcome["requested_step"] = values.get("작업할단계")
        outcome["directive"] = values.get("구현지시")
        if "커밋" in values:
            outcome["commit_message"] = host_commit.validate_message(values["커밋"])
    outcome["message_id"] = chat_record.new_id()
    info = result.get("session") or {}
    if info.get("session_id"):
        outcome["session_record"] = _relay_session_record(
            controller, request, used_blocks, outcome, info["session_id"], info,
            previous=plan.get("record") if plan["mode"] == "resume" else None)


async def _relay_staged_files(root):
    try:
        return await asyncio.to_thread(host_staging.staged_files, root)
    except host_commit.GitError:
        return None


async def _relay_call(controller, task, proposal, report, evidence, board, user_accept, ready):
    state = controller.core.snapshot()
    room = require_room(state, task["room_id"])
    request, plan, prompt, kind, last_step, rules_context, used_blocks, path, previous, snapshot = (
        await _prepare_relay_call(controller, state, room, task, proposal, report, evidence, user_accept))

    outcome = dict(request_id=request["id"], error=None, usage={}, last_step=last_step)
    if snapshot is not None:
        outcome["relay_snapshot"] = snapshot
    result = None
    session_id = plan.get("session_id")
    stopped = controller.parts.cli_runs.stopped_relay_calls
    before = None
    turns = RelayTurnSession(
        controller, room["id"], report, request, proposal, kind, path, previous, rules_context, _repair_relay_reply,
    )
    controller.parts.chat.acquire_session(session_id)
    try:
        if not ready:
            raise SessionWaitTimeout(server_text(None, "task_relay_session_wait_timeout", seconds=f'{session_discard.SESSION_WAIT_SECONDS:g}'))
        if request["id"] in stopped:
            raise asyncio.CancelledError()
        if task.get("git_baseline"):
            before = await _relay_staged_files(controller.core.root)
        exit_error = None
        try:
            result = await controller.parts.chat.run_relay_with_live_input(
                request, prompt, controller.core.profiles.get(request["agent_id"]),
                controller.core.store.runtime_dir(controller.core.root, request["agent_id"], request["id"]),
                turns.handle_turn,
            )
        except Exception as error:
            if turns.settled_action != "decision":
                raise
            exit_error = str(error) or type(error).__name__
        if request["id"] in stopped:
            raise asyncio.CancelledError()
        if "billing" in request:
            outcome["billing"] = request["billing"]
        if isinstance(result, dict) and result.get("terminated_processes"):
            await controller.parts.chat.record_background_terminated(request, result.get("terminated_processes"))
        if isinstance(result, dict) and (result.get("failed") or result.get("returncode", 0) != 0
                                         or result.get("execution_error")):
            exit_error = result.get("execution_error") or server_text(None, "task_relay_unexpected_exit")
            if turns.settled_action != "decision":
                outcome["usage"] = deepcopy(result.get("usage") or {})
                outcome["raw_text"] = result.get("text", "")
                raise ValueError(exit_error)
        if exit_error:
            controller.core.store.records.error(
                "task_relay_exit_after_decision",
                f"request_id={request['id']} 중계 판정 답을 받은 뒤 CLI가 비정상 종료했습니다. 판정은 처리합니다. {exit_error}",
                project_root=controller.core.root)
        if turns.settled is not None:
            repaired_result, parsed, human, errors, raw_text = turns.settled
            outcome["usage"] = deepcopy(repaired_result.get("usage") or {})
            outcome["raw_text"] = raw_text
        else:
            outcome["usage"] = deepcopy(result.get("usage") or {})
            outcome["raw_text"] = result.get("text", "")
            repaired_result, parsed, human, errors = await _repair_relay_reply(
                controller, request, result, path, previous, kind, rules_context)
        await _apply_relay_reply(
            controller, task, request, plan, repaired_result, parsed, human, errors, used_blocks, outcome, rules_context["now"])
    except (Exception, asyncio.CancelledError) as err:
        outcome.setdefault("message_id", chat_record.new_id())
        result = getattr(err, "task_result", result)
        session = (result.get("session") or {}) if isinstance(result, dict) else {}
        failed_session = session.get("session_id") or getattr(err, "session_id", None) or (
            result.get("session_id") if isinstance(result, dict) else None)
        if failed_session and not outcome.get("session_record"):
            has_output = (controller.parts.chat.has_request_output(request["id"])
                          or bool((isinstance(result, dict) and result.get("text"))
                                  or getattr(err, "partial_text", None)
                                  or getattr(err, "last_progress", None)
                                  or turns.progress_count > 0))
            previous_blocks = (plan.get("record") or {}).get("blocks") if plan["mode"] == "resume" else None
            effective_blocks = session_resume.blocks_for_failed_call(
                previous_blocks, used_blocks, has_output=has_output)
            outcome["session_record"] = _relay_session_record(
                controller, request, effective_blocks, outcome, failed_session, session,
                previous=plan.get("record"))
        if not outcome["usage"]:
            err_usage = err.usage if isinstance(getattr(err, "usage", None), dict) else {}
            if turns.progress_usage or err_usage:
                outcome["usage"] = merge_call_usage(turns.progress_usage, err_usage)
        if request["id"] in stopped:
            outcome["stopped"] = True
        else:
            exhaustion = await asyncio.to_thread(call_relay_exhaustion, controller.core, request, err, result)
            outcome.update(exhaustion or relay_failure(err))
        if outcome.get("session_record"):
            latest_state = controller.core.snapshot()
            outcome["session_record"]["cursor_message_id"] = next(
                (m["id"] for m in reversed(all_messages(latest_state)) if m.get("room_id") == room["id"]), None)
            if outcome["session_record"]["cursor_message_id"] is None:
                outcome.pop("session_record")
    finally:
        if "billing" in request:
            outcome["billing"] = request["billing"]
        if request.get("process_owner"):
            controller.core.pending_owners[request["id"]] = request["process_owner"]
        controller.parts.chat.clear_request_output(request["id"])
        controller.parts.chat.release_session(session_id)
        stopped.discard(request["id"])
    if before is not None:
        after = await _relay_staged_files(controller.core.root)
        if after is not None:
            previous_staging = set(before)
            outcome["staged"] = [path for path in after if path not in previous_staging]
    session_message = dict(mode=plan["mode"], context_tokens=0, estimated=True)
    if plan["mode"] == "new":
        session_message["reason"] = plan.get("reason", "none")
    if outcome.get("session_record"):
        session_message.update(session_resume.message_session(plan["mode"], outcome["session_record"]))
    outcome["chat_session"] = session_message
    return outcome
