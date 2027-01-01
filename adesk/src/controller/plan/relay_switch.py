from __future__ import annotations

from copy import deepcopy
from datetime import datetime
import uuid

from ...conversation.basics import append_message_item, find_message, find_run
from ...identity import CLI_NAMES, canonical_ai
from ...plan import lifecycle, resume as plan_resume
from ...plan.proposals_state import find_proposal
from ...project.room_recipient import room_toggle
from ...project.rooms_state import find_room
from ...storage import chat_record
from ...storage.store_settings import get_settings
from ...texts import server_text
from .. import core as controller_core, state_edit


def _waiting_question_id(proposal):
    question = proposal.get("task_question")
    if isinstance(question, dict) and question.get("state") == "waiting":
        return question.get("message_id") or proposal["id"]
    return None


def _switch_available(state, proposal, report):
    return lifecycle.relay_switch_available(proposal, report) and lifecycle.ended(state, proposal)


def _can_auto_switch(state, proposal, report):
    if not proposal or not report or not _switch_available(state, proposal, report):
        return False
    if lifecycle.plan_closed(proposal) or report.get("relay_stopped"):
        return False
    run = find_run(state, proposal.get("run_id")) or {}
    if run.get("stopped_by_user"):
        return False
    room = find_room(state, proposal.get("room_id"))
    if room is None:
        return False
    return room_toggle(room, get_settings(state), "executor_auto") is True


def switch_candidates(settings, proposal, catalog):
    current = (proposal["agent_id"], proposal["model"])
    candidates = []
    for agent in settings.get("agents", []):
        if not agent.get("installed"):
            continue
        agent_id = agent["identity"]
        models = [model for model in catalog.get(agent["name"], ()) if (agent_id, model["id"]) != current]
        if models:
            candidates.append(dict(agent_id=agent_id, name=agent["name"], models=models))
    return candidates


def validate_switch_choice(choices, agent_id, model, effort):
    return any(agent["agent_id"] == agent_id and row["id"] == model and effort in row["efforts"]
               for agent in choices for row in agent["models"])


def agent_id_for_cli(settings, cli):
    for agent in settings.get("agents", []):
        if agent.get("installed") and CLI_NAMES.get(agent.get("name")) == cli:
            return agent["identity"]
    return None


async def _start_relay_switch(controller, root, proposal, report, agent_id, model, effort, *, auto=False):
    core = controller.core
    settings = get_settings(core.state)
    room_id, message_id = proposal["room_id"], report["id"]
    approval_id = proposal["approval_id"]
    relay_id = uuid.uuid4().hex
    switching = core.relay_switching

    def begin(state):
        if core.root != root:
            if auto:
                return state_edit.SKIP
            raise ValueError(server_text(get_settings(state), "task_relay_switch_unavailable"))
        try:
            current, saved = lifecycle.target(state, message_id, approval_id)
        except ValueError:
            if auto:
                return state_edit.SKIP
            raise
        current_settings = get_settings(state)
        available = _can_auto_switch(state, current, saved) if auto else _switch_available(state, current, saved)
        if not available or (current["agent_id"], current["model"]) != (proposal["agent_id"], proposal["model"]):
            if auto:
                return state_edit.SKIP
            raise ValueError(server_text(current_settings, "task_relay_switch_unavailable"))
        if not any(a.get("identity") == agent_id and a.get("installed") for a in current_settings.get("agents", [])):
            if auto:
                return state_edit.SKIP
            raise ValueError(server_text(current_settings, "task_relay_switch_invalid"))
        lifecycle.record_relay_exhaustion(current, saved)
        old = f"{canonical_ai(current['agent_id'])} · {current['model']}"
        current.update(agent_id=agent_id, model=model, effort=effort, updated_at=controller_core.now_iso())
        saved["relay_pending"] = relay_id
        lifecycle.set_relay_exhaustion(current, saved)
        if current["id"] not in switching:
            switching[current["id"]] = _waiting_question_id(current)
        append_message_item(state, chat_record.notice_message(
            room_id, server_text(current_settings, "task_relay_switched", old=old,
                                 new=f"{canonical_ai(agent_id)} · {model}"), "relay_switch"))

    if core.root != root:
        if auto:
            return False
        raise ValueError(server_text(settings, "task_relay_switch_unavailable"))
    owns_switching = proposal["id"] not in switching
    if owns_switching:
        switching[proposal["id"]] = _waiting_question_id(proposal)
    started = False
    try:
        saved_state = await state_edit.edit_async(core, begin, project=True, rooms=[room_id])
        if saved_state is None:
            return False
        with core.project_context(root):
            current, saved = lifecycle.target(core.state, message_id, approval_id)
            controller.parts.task_execution.start_rerun_report_relay(
                root, deepcopy(current), deepcopy(saved), relay_id,
            )
            started = True
    finally:
        if not started and owns_switching:
            switching.pop(proposal["id"], None)
            core.publish()
    return True


async def review_relay_switch(controller, candidate, proposal, report, action, values):
    settings = get_settings(candidate)
    if not _switch_available(candidate, proposal, report):
        raise ValueError(server_text(settings, "task_relay_switch_unavailable"))
    core = controller.core
    root = core.root
    choices = switch_candidates(settings, proposal, controller.parts.usage.model_choices())
    if action == "preview_relay_switch":
        return dict(candidates=choices)

    values = values if isinstance(values, dict) else {}
    agent_id, model, effort = (values.get(key) for key in ("agent_id", "model", "effort"))
    if not validate_switch_choice(choices, agent_id, model, effort):
        raise ValueError(server_text(settings, "task_relay_switch_invalid"))

    await _start_relay_switch(controller, root, proposal, report, agent_id, model, effort, auto=False)
    return {"ok": True}


async def auto_switch_relay(controller, proposal_id, message_id, approval_id):
    core = controller.core
    root = core.root
    state = core.state
    proposal = find_proposal(state, proposal_id)
    report = find_message(state, message_id)
    if not proposal or not report or proposal.get("approval_id") != approval_id:
        return False
    if not _can_auto_switch(state, proposal, report):
        return False
    settings = get_settings(state)
    try:
        usage = await controller.parts.task_execution.read_executor_usage(settings)
    except Exception:
        usage = {}
    if core.root != root:
        return False
    fresh_state = core.state
    fresh_proposal = find_proposal(fresh_state, proposal_id)
    fresh_report = find_message(fresh_state, message_id)
    if not fresh_proposal or not fresh_report or fresh_proposal.get("approval_id") != approval_id:
        return False
    if not _can_auto_switch(fresh_state, fresh_proposal, fresh_report):
        return False
    fresh_settings = get_settings(fresh_state)
    target_step = (fresh_proposal.get("plan_progress") or {}).get("target_step")
    exhausted = plan_resume.exhausted_executors(
        fresh_state, fresh_proposal, target_step=target_step, now=datetime.fromisoformat(controller_core.now_iso()))
    pick, _, _ = controller.parts.task_execution.recommend_executor(
        fresh_proposal, "expert", fresh_settings, usage, exhausted=exhausted)
    first = pick.get("first") if pick.get("chosen") == "first" and isinstance(pick.get("first"), dict) else None
    if not first:
        return False
    choices = switch_candidates(fresh_settings, fresh_proposal, controller.parts.usage.model_choices())
    agent_id = agent_id_for_cli(fresh_settings, first["cli"])
    model, effort = first.get("model"), first.get("effort")
    if not agent_id or not validate_switch_choice(choices, agent_id, model, effort):
        return False
    return await _start_relay_switch(controller, root, fresh_proposal, fresh_report, agent_id, model, effort, auto=True)
