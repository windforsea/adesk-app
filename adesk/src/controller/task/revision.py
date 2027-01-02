# -*- coding: utf-8 -*-
from __future__ import annotations

from ...plan import step_states
from ...texts import server_text
from ...storage.store_settings import get_settings
import asyncio
from copy import deepcopy
from datetime import datetime

from ...conversation.basics import append_message_item, close_question, require_request
from ...executor.executor_pick import is_executor_exhausted, step_continue_usage
from ...storage import chat_record
from ...storage.store_settings import state_settings
from ...git import host_commit
from ...identity import find_agent
from ...plan import progress as plan_progress, resume as plan_resume
from ...plan.proposals_state import find_proposal, require_proposal
from .. import core
from .step_executor import restore_executor
from .report import attempt_changes
from .. import state_edit
from . import wait_guard
from . import step_return
from ..plan import sync as plan_sync


def _attempt_files(controller, state, proposal, scope, *, staged=False):
    question = proposal.get("task_question") or {}
    previous = require_request(state, question.get("request_id"))
    return [path for path in attempt_changes(controller.root, state, previous, staged=staged)[0]
            if not host_commit.managed_path(controller.root, path, proposal["plan_path"], scope)]


def _failure(failure, settings):
    hint = server_text(settings, "plan_read_decision_hint") if failure["reason"] == "decision_missing" else ""
    return plan_sync.text(failure, settings) + hint


async def compute(controller, state, proposal, operations):
    options, error = operations or (None, None)
    if error:
        raise ValueError(error)
    _, document, failure = plan_sync.read(proposal, get_settings(state))
    if failure:
        raise ValueError(_failure(failure, get_settings(state)))
    revision = dict(steps=[s["key"] for s in document["steps"]], changes=None, summary=[],
                    operations=deepcopy(options), next_step=None)
    options = options or {}
    progress = deepcopy(proposal["plan_progress"])
    changes = plan_progress.sync_steps(progress, document, plan_sync.reported(state, proposal))
    paths = await asyncio.to_thread(controller.path_review, deepcopy(proposal), document=document)
    if paths["blocked"]:
        raise ValueError(server_text(None, "task_resume_path_mismatch"))
    changed = progress != proposal["plan_progress"]
    if not changed and not options:
        return revision, None
    if changed:
        revision.update(changes=changes, summary=plan_sync.summary(changes, get_settings(state)))
    plan_progress.check_operations(state, proposal, document, progress["steps"], options, "지금 진행", "다시 [재개]하세요")
    if options.get("requested_step"):
        progress["requested_step"] = options["requested_step"]
    step = plan_progress.next_step(dict(proposal, plan_progress=progress), retry=True, document=document)
    revision.update(next_step=step["number"] if step else None)
    return revision, dict(document=document, options=options, scope=controller.task_scope(proposal),
                          paths=paths, next_key=step["key"] if step else None)


def _revise(state, proposal, revision, work):
    if revision["changes"] is not None:
        outcome = plan_sync.apply(state, proposal, plan_sync.reported(state, proposal))
        if outcome["reason"]:
            raise ValueError(_failure(outcome, get_settings(state)))
        if [s["key"] for s in outcome["document"]["steps"]] != revision["steps"]:
            raise ValueError(server_text(get_settings(state), "task_resume_plan_changed"))
    proposal["path_check"] = work["paths"]
    if work["options"].get("requested_step"):
        proposal["plan_progress"]["requested_step"] = work["options"]["requested_step"]
    return proposal["plan_progress"]["steps"]


async def apply(controller, state, proposal, revision, work, answer=""):
    outcome = {}

    def save(latest):
        wait_guard.check_plan(state, latest, proposal["id"])
        if work["next_key"] != proposal["plan_progress"]["target_step"]:
            outcome["before"] = deepcopy(latest)
        current = require_proposal(latest, proposal["id"])
        outcome["next"] = _apply_revision(controller, latest, current, revision, work, answer)
        if "before" in outcome:
            outcome["applied"] = deepcopy(latest)

    await state_edit.edit_async(controller.core, save, rooms=[proposal["room_id"]])
    return outcome


def _apply_revision(controller, state, proposal, revision, work, answer):
    steps = _revise(state, proposal, revision, work)
    progress = proposal["plan_progress"]
    step = plan_progress.next_step(proposal, retry=True, document=work["document"])
    waiting = progress["target_step"]
    if step is None or step["key"] != waiting:
        files = (_attempt_files(controller.core, state, proposal, work["scope"], staged=True)
                 if step is not None else [])
        questions = plan_progress.question_lines(proposal.get("task_question") or {})
        for key in plan_progress.run_steps(progress):
            if key in steps and steps[key]["state"] not in step_states.DONE:
                previous = {"state": steps[key]["state"]}
                if "auto_resume_count" in steps[key]:
                    previous["auto_resume_count"] = steps[key]["auto_resume_count"]
                steps[key] = step_states.transition(previous, step_states.PENDING,
                                                    records=controller.core.store.records, note="", checks=[])
                if step is not None:
                    steps[key]["return_context"] = step_return.context(questions, answer, files)
        progress["target_step"] = (step["key"] if step else waiting if waiting in steps
                                   else work["document"]["steps"][-1]["key"])
    return step["key"] if step else None


async def replacement_executor(controller, state, proposal, prev_executor, *, target_step, require_auto,
                               usage=None, steps=None):
    settings = state_settings(state)
    now = datetime.fromisoformat(core.now_iso())
    exhausted_list = plan_resume.exhausted_executors(state, proposal, target_step=target_step, now=now)
    if exhausted_list or usage is not None:
        from .answer import pick_exhausted_resume, safe_executor_usage
        blocked = usage is not None and step_continue_usage(
            usage, prev_executor, 0, 0, now=now, settings=settings, custom=True)["blocked"]
        if usage is None:
            usage = await safe_executor_usage(controller, settings)
        if blocked or is_executor_exhausted(prev_executor, exhausted_list, usage, now=now, settings=settings):
            actual, agent, _, _ = await pick_exhausted_resume(
                controller, state, proposal, target_step=target_step,
                require_auto=require_auto, usage=usage, now=now, steps=steps,
                blocked=prev_executor if blocked else None)
            return actual, agent
    return None


async def other_executor(controller, state, proposal, *, target_step=None, require_auto=False):
    question = proposal["task_question"]
    previous = require_request(state, question["request_id"])
    prev_executor = deepcopy(previous.get("executor") or proposal["executor"])
    prev_executor.update(restore_executor(previous, proposal))
    replacement = await replacement_executor(controller, state, proposal, prev_executor,
                                              target_step=target_step, require_auto=require_auto)
    if replacement:
        actual, agent = replacement
        return previous, agent, actual
    settings = state_settings(state)
    agent = find_agent(settings["agents"], previous["agent_id"])
    if not agent or not agent["installed"] or not agent["task_enabled"]:
        raise ValueError(server_text(get_settings(state), "task_resume_executor_unsupported"))
    return previous, agent, None


async def rollback(controller, root, before, applied, proposal_id, room_id):
    if controller.core.root != root:
        return
    saved = require_proposal(applied, proposal_id)

    def restore(latest):
        current = find_proposal(latest, proposal_id)
        if current is None or any(current.get(key) != saved.get(key) for key in (
                "approval_id", "run_id", "status", "plan_progress", "task_question")):
            return state_edit.SKIP
        wait_guard.merge(latest, applied, before)

    await state_edit.edit_async(controller.core, restore, rooms=[room_id])


async def start_other(controller, state, proposal, outcome, executor, *, automatic):
    if outcome["next"] is None:
        proposal_id = proposal["id"]

        def finish(latest):
            wait_guard.check_plan(state, latest, proposal_id)
            proposal = require_proposal(latest, proposal_id)
            close_question(latest, proposal["task_question"])
            proposal["status"] = "completed"
            proposal["plan_progress"]["execution"] = "completed"
            proposal.pop("plan_lifecycle", None)
            message_id, created_at = chat_record.new_stamp()
            append_message_item(latest, dict(id=message_id, room_id=proposal["room_id"], sender="ADesk",
                request_id=None, status="completed", created_at=created_at,
                text=server_text(None, "task_resume_no_steps")))

        await state_edit.edit_async(controller.core, finish, rooms=[proposal["room_id"]])
        return {"ok": True, "run_id": None}
    if automatic:
        plan_resume.consume_auto_resume(proposal, settings=get_settings(state))
    close_question(state, proposal["task_question"])
    previous, agent, chosen = executor
    if chosen is not None:
        actual = deepcopy(chosen)
        retry_choice = actual["choice"]
    else:
        actual = deepcopy(previous.get("executor") or proposal["executor"])
        actual.update(restore_executor(previous, proposal))
        actual.setdefault("choice", proposal["executor"]["choice"])
        retry_choice = "previous"
    retry = dict(retry_of=previous["run_id"], retry_mode="revision", retry_choice=retry_choice, retry_step=outcome["next"])
    snapshots = await wait_guard.wait(controller.core, state, proposal["id"],
                                      asyncio.to_thread(controller.start_snapshots, proposal, outcome["next"]))
    result = await controller.launch_approved_task(state, proposal, agent, snapshots["baseline"], actual["choice"],
        actual, continue_session=False, retry=retry, snapshots=snapshots)
    def activate(refreshed):
        saved = require_proposal(refreshed, proposal["id"])
        saved["plan_lifecycle"] = dict(state="active", at=core.now_iso())

    await state_edit.edit_async(controller.core, activate, rooms=[proposal["room_id"]])
    return result
