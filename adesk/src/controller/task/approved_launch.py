# -*- coding: utf-8 -*-
from __future__ import annotations

from ...conversation import request_states
from ...plan import step_states
from ...texts import server_text
from ...storage.store_settings import get_settings
import asyncio
from copy import deepcopy
from datetime import datetime
import uuid

from ...conversation import session_resume
from ...conversation.basics import (all_messages, all_requests, append_message_item, append_request, append_run,
                                   require_message)
from ...git import host_commit, host_staging
from ...identity import CLI_NAMES, canonical_ai
from ...task.delegation_pick import cli_agents
from ...task.start_guard import StartWaiting
from ...plan import progress as plan_progress
from ...plan.applicant import relay_effort
from ...plan.proposals_state import find_proposal, require_proposal
from ...plan import document as plan_document
from ...project import project_map
from ...project.rooms_state import find_room, require_room
from ...storage import chat_record
from ...storage.state_copy import copy_state
from ...storage.chat_storage import last_task_request
from ...storage.store_settings import is_test_enabled, setting_value, state_settings
from ..conversation import billing_request
from .. import state_edit
from ..core import now_iso
from . import step_return, wait_guard
from .relay import prepare_first_board
from .step_executor import restore_executor


def _other_uncommitted(reports, previous):
    started = datetime.fromisoformat(previous["created_at"])
    latest = {item.get("proposal_id"): item["evidence"] for item in reports
              if item.get("proposal_id") != previous["proposal_id"]
              and datetime.fromisoformat(item["created_at"]) >= started}
    return {path for evidence in latest.values() if not evidence.get("commit")
            for path in evidence.get("changed_files") or []}


def _previous_changes(state, proposal_id, request_id, staged):
    reports = [item for item in all_messages(state) if item.get("evidence")]
    previous = next((item for item in reversed(all_requests(state)) if item.get("kind") == "task"
                     and item.get("proposal_id") == proposal_id and item.get("id") != request_id), None)
    if previous and not any(item.get("request_id") == previous["id"] for item in reports):
        baseline = previous.get("git_baseline")
        if not baseline:
            return set()
        return set(staged) - set(host_staging.initial_staging(baseline)) - _other_uncommitted(reports, previous)
    report = next((item for item in reversed(reports) if item.get("proposal_id") == proposal_id), None)
    evidence = report["evidence"] if report else {}
    return set() if evidence.get("commit") else set(evidence.get("changed_files") or [])


def _report_context(state, proposal, request):
    last_step = True
    if proposal.get("plan_path"):
        following = deepcopy(proposal)
        for key in request.get("wave_steps") or [request["target_step"]]:
            step_states.transition(following["plan_progress"]["steps"][key], step_states.VERIFIED)
        last_step = plan_progress.at_end(following)
    return dict(test_required=is_test_enabled(state),
                autonomous=not request["task_relay"], last_step=last_step,
                project_root=proposal.get("project_root"),
                git_absent=request.get("git_baseline") is None)


def _wave_steps(state, proposal, git_baseline, choice, retry, *, document=None):
    limit = setting_value(state, "delegation_max_running", 5)
    if (retry or proposal.get("wave_enabled") is False or choice == "direct" or git_baseline is None
            or (proposal.get("plan_progress") or {}).get("requested_step")
            or (find_room(state, proposal["room_id"]) or {}).get("hub")
            or type(limit) is not int or limit < 2):
        return []
    if document is None:
        try:
            document = plan_document.load(proposal)
        except (OSError, ValueError):
            return []
    return plan_progress.next_wave(proposal, document, dirty_paths=list(git_baseline.get("changes") or {}),
                                   ignored_paths=[project_map.MAP_NAME])


def _unsupported_task_message(agent, settings=None):
    reason = str((agent or {}).get("reason") or "").strip()
    if reason:
        return server_text(settings, "task_executor_unsupported_detail", detail=reason)
    return server_text(settings, "task_executor_not_supported")


class ApprovedLaunchMixin:
    def wave_card(self, state, proposal, baseline, usage=None, *, document=None, picks=None, exhausted=None):
        preview = dict(proposal, wave_enabled=True)
        plan_progress.requested_start(preview)
        steps = _wave_steps(state, preview, baseline, "first", None, document=document)
        reviews = {r["key"]: r["executor_pick"] for r in proposal.get("plan_step_reviews", [])}
        settings = state_settings(state)
        picked = dict(picks) if picks else {}
        rows = []
        for step in steps:
            key = step["key"]
            difficulty = step["difficulty"]
            pick = reviews.get(key) if usage is None else None
            if pick is None:
                if difficulty not in picked:
                    picked[difficulty] = self.pick_proposal_executor(dict(proposal, difficulty=difficulty),
                                                                     settings, usage or {}, exhausted=exhausted)
                pick = deepcopy(picked[difficulty])
            rows.append(dict(key=key, number=step["number"], title=step["title"], pick=pick))
        return rows

    async def start_next_plan_step(self, proposal_id, approval_id, executor=None, *,
                                   wave_enabled=None, wave_executors=None, wave_selection=None, wave_shown=None,
                                   wave_limit=None):
        if getattr(self.core, 'task_committing', False):
            raise RuntimeError(server_text(None, "task_wait_for_commit"))
        await self.core.flush_owners_async()
        self.core.assert_ready()
        snapshots = None
        while True:
            start = await self._next_step_start(proposal_id, approval_id, executor)
            source = (self.core.root, require_proposal(self.core.state, proposal_id))
            if snapshots is not None and snapshots["source"] == source:
                break
            source = deepcopy(source)
            target = next(iter(wave_selection)) if wave_selection else start[-1]
            snapshots = dict(await asyncio.to_thread(self.start_snapshots, start[1], target), source=source)
        candidate, proposal, agent, actual, _, _ = start
        if wave_enabled is not None:
            proposal.update(wave_enabled=wave_enabled, wave_executors=wave_executors, wave_limit=wave_limit)
        return await self.launch_approved_task(candidate, proposal, agent, snapshots["baseline"], actual["choice"],
                                                actual, continue_session=False, snapshots=snapshots,
                                                wave_selection=wave_selection, wave_shown=wave_shown)

    async def _next_step_start(self, proposal_id, approval_id, executor):
        from ...plan import lifecycle as plan_lifecycle
        candidate = copy_state(self.core.state)
        proposal = find_proposal(candidate, proposal_id)
        finishing = (proposal is not None and executor is not None
                     and self.core.tasks.get(proposal.get("run_id")) is asyncio.current_task())
        if (not proposal or proposal.get("approval_id") != approval_id
                or proposal.get("status") != "completed"
                or proposal.get("plan_lifecycle", {}).get("state") in plan_lifecycle.CLOSED
                or not plan_lifecycle.ended(candidate, proposal)
                or (proposal.get("run_id") in self.core.tasks and not finishing)
                or (self.parts.rooms.room_busy(proposal["room_id"], task_only=True) and not finishing)):
            raise ValueError(server_text(None, "task_wait_current_step"))
        await self.parts.plan_steps.ensure_plan_file(candidate, proposal)
        progress = proposal.get("plan_progress") or {}
        if (progress.get("execution") != "completed"
                or progress.get("steps", {}).get(progress.get("target_step"), {}).get("state") not in step_states.DONE
                or (following := plan_progress.next_step(proposal)) is None):
            raise ValueError(server_text(None, "task_next_step_prerequisites"))
        room = require_room(candidate, proposal["room_id"])
        if room.get("deleted_at") is not None:
            raise ValueError(server_text(None, "task_next_step_deleted_room"))
        if executor is not None:
            actual = executor
        else:
            actual = deepcopy(proposal["executor"])
            actual.update(restore_executor(last_task_request(candidate, proposal), proposal))
        agent = next(cli_agents(state_settings(candidate)["agents"], actual["cli"]))
        if not agent["installed"] or not agent["task_enabled"]:
            raise ValueError(_unsupported_task_message(agent))
        applicant = dict(cli=CLI_NAMES[canonical_ai(proposal["agent_id"])],
                         model=proposal["model"], effort=proposal["effort"])
        return candidate, proposal, agent, actual, applicant, following["key"]

    def _approval_snapshots(self, proposal, target_step=None):
        try:
            fetched = self.read_approval_git(proposal, target_step=target_step)
            baseline = fetched["baseline"]
            return dict(base=fetched["base"], baseline=baseline,
                        paths=self.include_staging(fetched["paths"], baseline))
        except Exception as error:
            return dict(error=error)

    def start_snapshots(self, proposal, target_step, choose=None):
        scope = self.task_scope(proposal, target_step=target_step)
        current = host_commit.snapshot(self.core.root, scope=scope)
        baseline = choose(current) if choose else current
        if baseline is current:
            return dict(scope=scope, baseline=baseline,
                        scoped=None if baseline is None else dict(baseline, changes=dict(baseline["changes"])))
        return self._start_files(baseline, scope)

    def _start_files(self, git_baseline, scope):
        return dict(scope=scope, baseline=git_baseline,
                    scoped=host_commit.scoped_snapshot(self.core.root, git_baseline, scope))

    async def launch_approved_task(self, candidate, proposal, agent, git_baseline, choice, actual,
                                    *, continue_session=True, retry=None, snapshots=None,
                                    others=None, wave_selection=None, wave_shown=None, before_commit=None):
        self.core.assert_ready()
        if getattr(self.core, 'task_committing', False):
            raise StartWaiting(server_text(None, "task_wait_for_commit"))
        self.parts.worktrees.assert_run_allowed(self.core.root)
        proposal_id = proposal["id"]
        root, base = self.core.root, copy_state(self.core.state)
        snapshot = deepcopy(actual)
        run_id = uuid.uuid4().hex
        self.core.task_manager.begin(candidate, proposal_id, proposal["approval_id"], run_id, proposal["agent_id"],
                                 retry=bool(retry), active_run_ids=self.core.tasks)
        wave, selected_step, partial = [], None, None
        if proposal.get("plan_path") and (wave_selection is None or wave_selection):
            wave = _wave_steps(candidate, proposal, git_baseline, choice, retry)
        if wave_selection:
            shown = list(wave_selection) if wave_shown is None else list(wave_shown)
            if [step["key"] for step in wave] != shown:
                raise ValueError(server_text(state_settings(candidate), "task_wave_changed"))
            wave = [step for step in wave if step["key"] in wave_selection]
            if [step["key"] for step in wave] != list(wave_selection):
                raise ValueError(server_text(state_settings(candidate), "task_wave_changed"))
            if len(wave) < len(shown):
                partial = [step["key"] for step in wave]
            if len(wave) == 1:
                selected_step, wave = wave[0]["key"], []
        now = now_iso()
        run = dict(id=run_id, kind="task", room_id=proposal["room_id"], participants=[agent["identity"]],
                   mode="single", max_turns=1, turn=0, root_text=proposal["plan_path"], followup="",
                   error=None, created_at=now, updated_at=now, proposal_id=proposal_id)
        request = dict(id=uuid.uuid4().hex, kind="task", run_id=run_id, room_id=proposal["room_id"],
                       agent_id=agent["identity"], applicant_agent_id=proposal["agent_id"], turn=1,
                       model=snapshot["model"], effort=snapshot["effort"],
                       pid=None, created_at=now, error=None, project_root=self.core.root,
                       proposal_id=proposal_id, approval_id=proposal["approval_id"], git_baseline=git_baseline)
        request_states.transition_run(run, request_states.RUNNING)
        request_states.transition_request(request, request_states.RUNNING)
        request["executor"] = deepcopy(actual)
        await billing_request.prepare_request(self.core, request, state_settings(candidate))
        run["executor"] = deepcopy(actual)
        if others:
            request["other_attempts"] = others
        if retry:
            request.update(deepcopy(retry))
            run.update({k: deepcopy(retry[k]) for k in ("retry_of", "retry_mode", "retry_choice")})
        if request.get("task_answer"):
            human = require_message(candidate, request["task_answer"]["message_id"])
            human["resumed_run_id"] = run_id
            proposal["plan_lifecycle"] = dict(state="active", at=now)
        if proposal.get("step_boundary"):
            proposal["step_boundary"]["state"] = "started"
            proposal["step_boundary"].pop("auto_starting", None)
            for message in all_messages(candidate):
                boundary = message.get("step_boundary")
                if boundary and boundary.get("token") == proposal["step_boundary"]["token"]:
                    boundary["state"] = "started"
                    boundary.pop("auto_starting", None)
        request["task_relay"] = choice in ("first", "second", "custom")
        if retry is None and choice == "direct" and request["agent_id"] == proposal["agent_id"]:
            request["continue_applicant_session"] = True
            plan = session_resume.plan_call(candidate, request, request["model"], request["effort"], {},
                                            slot=self.parts.chat.session_slot(request))
            if plan["mode"] == "resume":
                request["continue_session_id"] = plan["session_id"]
        append_run(candidate, run)
        append_request(candidate, request)
        if proposal.get("plan_path"):
            if wave:
                request.update(wave_steps=[step["key"] for step in wave], wave_delegated=True,
                               pc_id=self.core.store.records.pc_id())
                if wave_selection:
                    request["wave_executors"] = deepcopy(wave_selection)
            plan_progress.start(proposal, request, settings=get_settings(candidate),
                                records=self.core.store.records, target_key=selected_step, selected=partial)
            run["target_step"] = request["target_step"]
            step_return.take(candidate, proposal, request)
            preparation = proposal.get("board_preparation") or {}
            if (preparation.get("approval_id"), preparation.get("state")) != (proposal["approval_id"], "ready"):
                prepare_first_board(self.core.root, proposal)
                proposal["board_preparation"] = dict(approval_id=proposal["approval_id"], state="ready")
        request["report_context"] = _report_context(candidate, proposal, request)
        scope = self.task_scope(proposal, request)
        if snapshots is None or snapshots["scope"] != scope or snapshots["baseline"] is not git_baseline:
            snapshots = await asyncio.to_thread(self._start_files, git_baseline, scope)
        request["git_baseline"] = snapshots["scoped"]
        if request["git_baseline"] is not None:
            staged = await asyncio.to_thread(host_staging.staged_files, self.core.root)
            previous = _previous_changes(candidate, proposal_id, request["id"], staged) if staged else set()
            request["git_baseline"]["staged_files"] = [path for path in staged if path not in previous]
        label = lambda item: f"{item['model']} / {item['effort']}"
        roles = (server_text(None, "task_launch_relay_role", executor=label(dict(proposal, effort=relay_effort(candidate, proposal)))) if request["task_relay"] else "") + server_text(None, "task_launch_implementation_role", executor=label(request))
        instruction = "" if (retry or {}).get("retry_instruction_in_chat") else (retry or {}).get("retry_instruction", "")
        rework = server_text(None, "task_launch_rework_text", instruction=instruction) if instruction.strip() else ""
        message_id, created_at = chat_record.new_stamp()
        append_message_item(candidate, dict(id=message_id, room_id=proposal["room_id"], sender="ADesk",
            request_id=None, text=server_text(None, "task_launch_executor_notice", roles=roles, rework=rework)
            + (server_text(None, "task_launch_wave_steps", steps="·".join(str(step["number"]) for step in wave)) if wave else ""),
            status="completed", created_at=created_at))
        if self.core.root != root:
            raise ValueError(server_text(None, wait_guard.ROOT_CHANGED))

        def launch(latest):
            self.parts.worktrees.assert_run_allowed(self.core.root)
            if before_commit is not None:
                before_commit(latest)
            wait_guard.settle(candidate, base, latest, proposal_id)
            state_edit.replace(latest, candidate)

        await state_edit.edit_async(self.core, launch, rooms=[proposal["room_id"]], project=True)
        call = self._drive_prepared_task(self._drive_task, deepcopy(request))
        self.core.tasks[run_id] = self.core.create_project_task(call, root=request.get("project_root") or self.core.root)
        return {"ok": True, "run_id": run_id}

    async def _drive_prepared_task(self, drive, request):
        with self.core.project_context(request.get("project_root") or self.core.root):
            try:
                if request.get("continue_session_id") or request.get("continue_applicant_session"):
                    await self._drive_continued_task(drive, request)
                else:
                    await drive(request)
            finally:
                self.core.tasks.pop(request["run_id"], None)

    async def _drive_continued_task(self, drive, request):
        started = False
        try:
            async with self.core.chat_call(request["room_id"],
                                           self.core.session_call_key(request["agent_id"], request["model"])):
                if request.get("continue_applicant_session"):
                    plan = session_resume.plan_call(self.core.state, request, request["model"], request["effort"], {},
                                                    slot=self.parts.chat.session_slot(request))
                    if plan["mode"] == "resume":
                        request["continue_session_id"] = plan["session_id"]
                    else:
                        request.pop("continue_session_id", None)
                started = True
                await drive(request)
        except BaseException as error:
            if not started:
                await self._record_unstarted_task(request, error)
            raise
        finally:
            self.core.tasks.pop(request["run_id"], None)

    async def _record_unstarted_task(self, request, error):
        cancelled = isinstance(error, asyncio.CancelledError)
        detail = server_text(None, "task_execution_cancelled") if cancelled else str(error)
        message_id, created_at = chat_record.new_stamp()
        self.core.pending_results[request["id"]] = dict(
            kind="task", text=detail, raw_text="", summary=detail,
            status=request_states.CANCELLED if cancelled else request_states.FAILED,
            evidence=dict(changed_files=[], commit=None, checks=[], unverified=[]), execution_error=detail,
            processing_errors=[], usage={}, process_ended=True, message_id=message_id, created_at=created_at)
        await self.core.flush_owners_async()
