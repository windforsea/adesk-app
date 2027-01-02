from __future__ import annotations

import asyncio
from copy import deepcopy
from datetime import datetime
import uuid
import weakref

from ...cli_runner import claude_api_billing
from ...conversation import request_states
from ...conversation.basics import all_messages, append_message_item, find_run
from ...executor.executor_pick import (
    INVALID_WINDOW_STATUSES,
    candidate_usage,
    is_executor_exhausted,
    window_percent,
)
from ...identity import CLI_NAMES, canonical_ai
from ...plan import document as plan_document, lifecycle as plan_lifecycle, plan_queue, queue_check, resume as plan_resume
from ...plan.applicant import relay_effort
from ...plan.proposals_state import find_proposal
from ...project.room_recipient import room_toggle
from ...project.rooms_state import find_room
from ...storage import chat_record
from ...storage.store import normalize_project_root
from ...storage.store_settings import get_settings, has_settings
from ...task.start_guard import StartBlocked, StartWaiting, start_blocker
from ...texts import server_text
from .. import state_edit
from ..core import now_iso
from .relay_switch import agent_id_for_cli, switch_candidates, validate_switch_choice


def _last_report_has_commit_error(state, proposal_id):
    report = plan_resume.last_plan_report(state, proposal_id)
    return bool(report is not None and (report.get("evidence") or {}).get("commit_error"))


def _applicant_executor(proposal):
    try:
        cli = CLI_NAMES.get(canonical_ai(proposal.get("agent_id")))
    except ValueError:
        cli = None
    if not cli:
        return None
    return dict(cli=cli, model=proposal.get("model"), effort=proposal.get("effort"))


def _find_exhaustion_entry(proposal, exhausted, usage, now, settings):
    applicant = _applicant_executor(proposal)
    if applicant is None:
        return None
    if is_executor_exhausted(applicant, exhausted, usage=usage, now=now, settings=settings):
        for entry in exhausted or ():
            if is_executor_exhausted(applicant, (entry,), usage=usage, now=now, settings=settings):
                return deepcopy(entry)
        return dict(kind="exhausted", resets_at=None)
    if not usage or claude_api_billing.ignores_subscription(settings, applicant):
        return None
    remaining = candidate_usage(usage, applicant)
    for key in remaining.get("required_windows", ("five_hour", "weekly")):
        window = remaining.get(key + "_window") or {}
        if window.get("status") in INVALID_WINDOW_STATUSES or window.get("has_data") is False:
            continue
        percent = window_percent(remaining, key)
        if percent == 0:
            return dict(kind="exhausted", resets_at=window.get("resets_at"))
    return None


def _latest_run_answer(state, run_id):
    for message in reversed(all_messages(state)):
        if (message.get("run_id") == run_id
                and not message.get("progress")
                and not message.get("system_notice")):
            return message
    return None


def _field_labels(settings, fields):
    return ", ".join(server_text(settings, f"plan_queue_field_{name}") for name in fields)


class PlanQueuePart:
    PART_DEPENDENCIES = ("chat", "git", "rooms", "task_execution", "usage")

    def __init__(self, core, parts):
        self.core = core
        self.parts = parts
        self._locks = weakref.WeakKeyDictionary()
        self._check_states = {}

    def _lock_for(self, root_key):
        loop = asyncio.get_running_loop()
        by_root = self._locks.setdefault(loop, {})
        return by_root.setdefault(root_key, asyncio.Lock())

    def _state_key(self, root_key, proposal_id):
        return (root_key, proposal_id)

    def _transient_block(self, state, room_id, root):
        if root in self.parts.git.git_initializing:
            return True
        if getattr(self.core, "task_committing", False):
            return True
        if self.parts.rooms.room_busy(room_id):
            return True
        return start_blocker(state, self.core.tasks) is not None

    async def _hold_if_status(self, proposal_id, room_id, reason, *, expected_statuses=("waiting",), token=None):
        held = False
        root_key = normalize_project_root(self.core.root)
        key = self._state_key(root_key, proposal_id)

        def apply(candidate):
            nonlocal held
            target = find_proposal(candidate, proposal_id)
            if target is None or not plan_queue.is_queued(target):
                return state_edit.SKIP
            if target["queue"].get("status") not in expected_statuses:
                return state_edit.SKIP
            if token is not None:
                ctx = self._check_states.get(key)
                if ctx is None or ctx.get("token") != token:
                    return state_edit.SKIP
            plan_queue.hold(candidate, proposal_id, reason, now=now_iso())
            held = True

        await state_edit.edit_async(self.core, apply, rooms=[room_id], project=True)
        if held or token is None:
            self._check_states.pop(key, None)
        return held

    async def _return_to_waiting(self, proposal_id, room_id, key, token):
        restored = False

        def apply(candidate):
            nonlocal restored
            target = find_proposal(candidate, proposal_id)
            ctx = self._check_states.get(key)
            if (not plan_queue.is_queued(target) or target["queue"].get("status") != "checking"
                    or ctx is None or ctx.get("token") != token):
                return state_edit.SKIP
            plan_queue.return_to_waiting(candidate, proposal_id, now=now_iso())
            restored = True

        await state_edit.edit_async(self.core, apply, rooms=[room_id], project=True)
        if not restored:
            return "discarded"
        ctx = self._check_states.get(key)
        if ctx is not None and ctx.get("token") == token:
            self._check_states.pop(key)
        return "waiting"

    async def _read_usage(self, settings):
        try:
            return await self.parts.task_execution.read_executor_usage(settings)
        except Exception:
            return {}

    def _pick_switch_candidate(self, state, proposal, combined_exhausted, usage, now):
        settings = get_settings(state)
        room = find_room(state, proposal.get("room_id")) or {}
        if room_toggle(room, settings, "executor_auto") is not True:
            return None
        pick, _, _ = self.parts.task_execution.recommend_executor(
            proposal, "expert", settings, usage, exhausted=combined_exhausted,
        )
        first = pick.get("first") if pick.get("chosen") == "first" and isinstance(pick.get("first"), dict) else None
        if not first:
            return None
        if is_executor_exhausted(first, combined_exhausted, usage=usage, now=now, settings=settings):
            return None
        choices = switch_candidates(settings, proposal, self.parts.usage.model_choices())
        agent_id = agent_id_for_cli(settings, first["cli"])
        model, effort = first.get("model"), first.get("effort")
        if not agent_id or (agent_id, model) == (proposal.get("agent_id"), proposal.get("model")):
            return None
        if not validate_switch_choice(choices, agent_id, model, effort):
            return None
        return agent_id, model, effort

    def _apply_switch(self, candidate, proposal, exhausted_entry, switch_target):
        agent_id, model, effort = switch_target
        settings = get_settings(candidate)
        if exhausted_entry:
            plan_queue.record_exhausted(proposal, proposal.get("agent_id"), proposal.get("model"), exhausted_entry)
        old = f"{canonical_ai(proposal['agent_id'])} · {proposal['model']}"
        proposal.update(agent_id=agent_id, model=model, effort=effort, updated_at=now_iso())
        append_message_item(candidate, chat_record.notice_message(
            proposal["room_id"],
            server_text(settings, "task_relay_switched", old=old, new=f"{canonical_ai(agent_id)} · {model}"),
            "relay_switch",
        ))

    def _apply_after_session_reset(self, candidate, after):
        if not isinstance(after, dict):
            return
        after_room = find_room(candidate, after.get("room_id"))
        if after_room is None:
            return
        if room_toggle(after_room, get_settings(candidate), "task_session_auto_reset") is not True:
            return
        slot = self.parts.chat.session_slot(after)
        self.parts.chat.reset_sessions(candidate, after["room_id"], [slot], automatic=True)

    async def _enqueue_check_call(self, target_root, proposal_id, ctx, *, new_session=False):
        with self.core.project_context(target_root):
            slot = self.core.slot(target_root, create=False)
            if slot is None:
                return
            state = self.core.state
            proposal = find_proposal(state, proposal_id)
            if (proposal is None or not plan_queue.is_queued(proposal)
                    or proposal["queue"].get("status") != "checking"):
                self._check_states.pop(self._state_key(normalize_project_root(target_root), proposal_id), None)
                return
            after = plan_queue.resolve_after_proposal(state, ctx["after_id"])
            prompt = queue_check.build_check_prompt(
                state, proposal, after, interrupted_previous=ctx["interrupted_before"],
            )
            run_extra = {
                "queue_check_proposal_id": proposal_id,
                "queue_check_token": ctx["token"],
            }
            if new_session:
                run_extra["queue_check_new_session"] = True
            await self.parts.chat.enqueue_chat_followup(
                slot,
                room_id=proposal["room_id"],
                agent_id=proposal["agent_id"],
                model=proposal.get("model"),
                effort=relay_effort(state, proposal),
                text=prompt,
                run_extra=run_extra,
            )

    @staticmethod
    def cleanup_done(after):
        record = after.get("plan_file")
        if not isinstance(record, dict):
            return True
        return record.get("status") in ("cleaned", "retained") and not record.get("cleanup_commit_error")

    def _ready_head(self, state, target_root):
        head = plan_queue.head_proposal(state)
        if head is None:
            return None, None, "idle"
        if head["queue"].get("status") != "waiting":
            return None, None, "waiting"
        after, hold_key = plan_queue.after_terminal_reason(state, head)
        if hold_key is not None:
            return head, after, ("hold", server_text(get_settings(state), hold_key))
        if (after.get("plan_lifecycle") or {}).get("state") != "completed":
            return None, None, "waiting"
        room = find_room(state, after["room_id"]) or {}
        if any(item.get("priority_proposal_id") == after["id"] or item.get("proposal_id") == after["id"]
               for item in room.get("scheduled_calls", ())):
            return None, None, "waiting"
        if not self.cleanup_done(after):
            return None, None, "waiting"
        if self.parts.task_execution.user_accept_relay_running(after["id"], root=target_root):
            return None, None, "waiting"
        if _last_report_has_commit_error(state, after["id"]):
            return None, None, "waiting"
        if self._transient_block(state, head["room_id"], self.core.root):
            return None, None, "waiting"
        return head, after, "ready"

    async def advance(self, root=None):
        target_root = self.core.root if root is None else root
        if not target_root or getattr(self.core, "closed", False):
            return "idle"
        root_key = normalize_project_root(target_root)
        enqueue_info = None
        async with self._lock_for(root_key):
            with self.core.project_context(target_root):
                if self.core.storage_error or getattr(self.core, "closed", False):
                    return "waiting"
                async with self.core.project_save_lock(target_root):
                    state = self.core.state
                    if not isinstance(state, dict) or not has_settings(state):
                        return "idle"
                    head, after, status = self._ready_head(state, target_root)
                    if status == "idle":
                        return "idle"
                    if status == "waiting":
                        return "waiting"
                    if isinstance(status, tuple) and status[0] == "hold":
                        await self._hold_if_status(head["id"], head["room_id"], status[1])
                        return "held"
                    head_id = head["id"]
                    head_room = head["room_id"]
                    head_copy = deepcopy(head)
                    after_id = after["id"]
                    settings_copy = deepcopy(get_settings(state))
                try:
                    baseline = queue_check.snapshot_plan(head_copy)
                except (OSError, ValueError) as err:
                    await self._hold_if_status(head_id, head_room, str(err) or type(err).__name__)
                    return "held"
                usage = await self._read_usage(settings_copy)
                if getattr(self.core, "closed", False):
                    return "waiting"
                async with self.core.project_save_lock(target_root):
                    state = self.core.state
                    if not isinstance(state, dict) or not has_settings(state):
                        return "idle"
                    head, after, status = self._ready_head(state, target_root)
                    if status == "idle":
                        return "idle"
                    if status == "waiting":
                        return "waiting"
                    if isinstance(status, tuple) and status[0] == "hold":
                        await self._hold_if_status(head["id"], head["room_id"], status[1])
                        return "held"
                    if head["id"] != head_id:
                        return "waiting"
                    current_now = datetime.fromisoformat(now_iso())
                    settings = get_settings(state)
                    after_exhausted = plan_resume.exhausted_executors(state, after, now=current_now)
                    combined = plan_queue.merge_exhausted(after_exhausted, plan_queue.exhausted_entries(head))
                    exhausted_entry = _find_exhaustion_entry(head, combined, usage, current_now, settings)
                    switch_target = None
                    if exhausted_entry is not None:
                        combined = plan_queue.merge_exhausted(combined, (exhausted_entry,))
                        switch_target = self._pick_switch_candidate(state, head, combined, usage, current_now)
                        if switch_target is None:
                            reason = server_text(
                                settings, "plan_queue_hold_check_exhausted",
                                agent=canonical_ai(head["agent_id"]),
                            )
                            rooms = list(dict.fromkeys([after["room_id"], head_room]))

                            def hold_exhausted(candidate):
                                target = find_proposal(candidate, head_id)
                                if target is None or not plan_queue.is_queued(target):
                                    return state_edit.SKIP
                                if target["queue"].get("status") != "waiting":
                                    return state_edit.SKIP
                                after_current = plan_queue.resolve_after_proposal(candidate, after_id)
                                self._apply_after_session_reset(candidate, after_current)
                                plan_queue.record_exhausted(target, target.get("agent_id"), target.get("model"), exhausted_entry)
                                plan_queue.hold(candidate, head_id, reason, now=now_iso())

                            await state_edit.edit_async(self.core, hold_exhausted, rooms=rooms, project=True)
                            return "held"
                    token = uuid.uuid4().hex
                    started = False
                    rooms = list(dict.fromkeys([after["room_id"], head_room]))

                    def begin(candidate):
                        nonlocal started
                        target = find_proposal(candidate, head_id)
                        if target is None or not plan_queue.is_queued(target):
                            return state_edit.SKIP
                        if target["queue"].get("status") != "waiting":
                            return state_edit.SKIP
                        after_current = plan_queue.resolve_after_proposal(candidate, after_id)
                        self._apply_after_session_reset(candidate, after_current)
                        plan_queue.begin_check(candidate, head_id, now=now_iso())
                        if switch_target is not None:
                            self._apply_switch(candidate, target, exhausted_entry, switch_target)
                        started = True

                    await state_edit.edit_async(self.core, begin, rooms=rooms, project=True)
                    if not started:
                        return "waiting"
                    ctx = {
                        "token": token,
                        "baseline": baseline,
                        "after_id": after_id,
                        "retries": 0,
                        "interrupted_before": False,
                    }
                    self._check_states[self._state_key(root_key, head_id)] = ctx
                    enqueue_info = (target_root, head_id, head_room, ctx, switch_target is not None)
        if enqueue_info is not None:
            t_root, pid, room_id, ctx, new_session = enqueue_info
            try:
                await self._enqueue_check_call(t_root, pid, ctx, new_session=new_session)
                return "checking"
            except Exception as err:
                with self.core.project_context(t_root):
                    detail = str(err) or type(err).__name__
                    reason = server_text(get_settings(self.core.state), "plan_queue_hold_check_failed", detail=detail)
                    await self._hold_if_status(pid, room_id, reason, expected_statuses=("checking",), token=ctx["token"])
                return "held"
        return "waiting"

    async def finish_check(self, run_id, *, root=None):
        target_root = self.core.root if root is None else root
        if not target_root or getattr(self.core, "closed", False):
            return "idle"
        root_key = normalize_project_root(target_root)
        action = None
        async with self._lock_for(root_key):
            with self.core.project_context(target_root):
                if self.core.storage_error or getattr(self.core, "closed", False):
                    return "waiting"
                async with self.core.project_save_lock(target_root):
                    state = self.core.state
                    if not isinstance(state, dict) or not has_settings(state):
                        return "idle"
                    run = find_run(state, run_id)
                    if not run:
                        return "discarded"
                    proposal_id = run.get("queue_check_proposal_id")
                    token = run.get("queue_check_token")
                    if not proposal_id:
                        return "discarded"
                    key = self._state_key(root_key, proposal_id)
                    ctx = self._check_states.get(key)
                    proposal = find_proposal(state, proposal_id)
                    if (proposal is None or not plan_queue.is_queued(proposal)
                            or proposal["queue"].get("status") != "checking"
                            or ctx is None or ctx.get("token") != token):
                        if ctx is not None and ctx.get("token") == token:
                            self._check_states.pop(key, None)
                        return "discarded"
                    settings = get_settings(state)
                    room_id = proposal["room_id"]
                    if run.get("stopped_by_user") or run.get("status") == request_states.CANCELLED:
                        reason = server_text(settings, "plan_queue_hold_check_stopped")
                        await self._hold_if_status(proposal_id, room_id, reason, expected_statuses=("checking",), token=token)
                        return "held"
                    message = _latest_run_answer(state, run_id)
                    exhaustion = message.get("exhaustion") if isinstance(message, dict) else None
                    failed = (run.get("status") != request_states.COMPLETED
                              or message is None
                              or message.get("status") != "completed")
                    if exhaustion and failed:
                        action = ("switch", proposal_id, room_id, deepcopy(exhaustion), deepcopy(settings), ctx)
                    else:
                        result = None if failed else queue_check.extract_check_result(message)
                        if result is None:
                            if ctx["retries"] < 1:
                                ctx["retries"] += 1
                                ctx["token"] = uuid.uuid4().hex
                                action = ("retry", proposal_id, room_id, ctx)
                            else:
                                detail = (
                                    run.get("error")
                                    or (message.get("text") if isinstance(message, dict) and failed else None)
                                    or server_text(settings, "plan_queue_check_no_marker")
                                )
                                reason = server_text(settings, "plan_queue_hold_check_failed", detail=detail)
                                await self._hold_if_status(proposal_id, room_id, reason, expected_statuses=("checking",), token=token)
                                return "held"
                        elif result["action"] == "reapproval":
                            if result["detail"]:
                                reason = server_text(settings, "plan_queue_hold_check_reapproval", detail=result["detail"])
                            else:
                                reason = server_text(settings, "plan_queue_hold_check_reapproval_empty")
                            await self._hold_if_status(proposal_id, room_id, reason, expected_statuses=("checking",), token=token)
                            return "held"
                        else:
                            changed, fmt_error = queue_check.verify_checked_plan(proposal, ctx["baseline"])
                            if fmt_error:
                                reason = server_text(settings, "plan_queue_hold_check_format", detail=fmt_error)
                                await self._hold_if_status(proposal_id, room_id, reason, expected_statuses=("checking",), token=token)
                                return "held"
                            if changed:
                                reason = server_text(
                                    settings,
                                    "plan_queue_hold_check_protected_changed",
                                    fields=_field_labels(settings, changed),
                                )
                                await self._hold_if_status(proposal_id, room_id, reason, expected_statuses=("checking",), token=token)
                                return "held"
                            after = plan_queue.resolve_after_proposal(state, proposal["queue"]["after_proposal_id"])
                            if after is None or after["id"] != ctx["after_id"]:
                                return await self._return_to_waiting(proposal_id, room_id, key, token)
                            after_exhausted = (
                                plan_resume.exhausted_executors(state, after, now=datetime.fromisoformat(now_iso()))
                                if after is not None else []
                            )
                            combined = plan_queue.merge_exhausted(after_exhausted, plan_queue.exhausted_entries(proposal))
                            approval_input = deepcopy(proposal["queue"].get("approval_input") or {})
                            action = ("start", proposal_id, room_id, approval_input, combined, token)
                if action is not None and action[0] == "switch":
                    _, proposal_id, room_id, exhaustion, settings_copy, ctx = action
                    usage = await self._read_usage(settings_copy)
                    async with self.core.project_save_lock(target_root):
                        state = self.core.state
                        key = self._state_key(root_key, proposal_id)
                        proposal = find_proposal(state, proposal_id)
                        if (proposal is None or not plan_queue.is_queued(proposal)
                                or proposal["queue"].get("status") != "checking"
                                or self._check_states.get(key) is not ctx):
                            return "discarded"
                        settings = get_settings(state)
                        current_now = datetime.fromisoformat(now_iso())
                        after = plan_queue.resolve_after_proposal(state, ctx["after_id"])
                        after_exhausted = (
                            plan_resume.exhausted_executors(state, after, now=current_now)
                            if after is not None else []
                        )
                        current_exhausted = plan_lifecycle.exhaustion_entry(
                            CLI_NAMES.get(canonical_ai(proposal["agent_id"])), proposal.get("model"), exhaustion,
                        )
                        combined = plan_queue.merge_exhausted(
                            plan_queue.merge_exhausted(after_exhausted, plan_queue.exhausted_entries(proposal)),
                            (current_exhausted,),
                        )
                        switch_target = self._pick_switch_candidate(state, proposal, combined, usage, current_now)
                        if switch_target is None:
                            reason = server_text(
                                settings, "plan_queue_hold_check_exhausted",
                                agent=canonical_ai(proposal["agent_id"]),
                            )
                            old_token = ctx["token"]

                            def hold_exhausted(candidate):
                                target = find_proposal(candidate, proposal_id)
                                if target is None or not plan_queue.is_queued(target):
                                    return state_edit.SKIP
                                if target["queue"].get("status") != "checking":
                                    return state_edit.SKIP
                                plan_queue.record_exhausted(target, target.get("agent_id"), target.get("model"), exhaustion)
                                plan_queue.hold(candidate, proposal_id, reason, now=now_iso())

                            await state_edit.edit_async(self.core, hold_exhausted, rooms=[room_id], project=True)
                            if (self._check_states.get(key) or {}).get("token") == old_token:
                                self._check_states.pop(key, None)
                            return "held"
                        switched = False

                        def do_switch(candidate):
                            nonlocal switched
                            target = find_proposal(candidate, proposal_id)
                            if target is None or not plan_queue.is_queued(target):
                                return state_edit.SKIP
                            if target["queue"].get("status") != "checking":
                                return state_edit.SKIP
                            self._apply_switch(candidate, target, exhaustion, switch_target)
                            switched = True

                        await state_edit.edit_async(self.core, do_switch, rooms=[room_id], project=True)
                        if not switched:
                            return "discarded"
                        ctx["retries"] = 0
                        ctx["interrupted_before"] = True
                        ctx["token"] = uuid.uuid4().hex
                        action = ("enqueue_switch", proposal_id, room_id, ctx)
                elif action is not None and action[0] == "start":
                    _, proposal_id, room_id, approval_input, combined, token = action
                    try:
                        await self.parts.task_execution.approve_proposal_async(
                            proposal_id,
                            approval_input.get("executor"),
                            selections=plan_document.queued_fallbacks(proposal, approval_input.get("plan_selections")),
                            approval_note=approval_input.get("approval_note") or "",
                            wave_enabled=approval_input.get("wave_enabled"),
                            wave_executors=approval_input.get("wave_executors"),
                            wave_step_keys=approval_input.get("wave_step_keys"),
                            auto_start=True,
                            exhausted=combined,
                            expected_queue_status="checking",
                        )
                        self._check_states.pop(self._state_key(root_key, proposal_id), None)
                        return "started"
                    except (StartWaiting, StartBlocked):
                        return await self._return_to_waiting(proposal_id, room_id, key, token)
                    except Exception as err:
                        reason = str(err) or type(err).__name__
                        await self._hold_if_status(
                            proposal_id, room_id, reason, expected_statuses=("checking",), token=token,
                        )
                        return "held"
        if action is not None and action[0] in ("retry", "enqueue_switch"):
            _, proposal_id, room_id, ctx = action
            new_session = action[0] == "enqueue_switch"
            try:
                await self._enqueue_check_call(target_root, proposal_id, ctx, new_session=new_session)
                return "switching" if new_session else "retrying"
            except Exception as err:
                with self.core.project_context(target_root):
                    detail = str(err) or type(err).__name__
                    reason = server_text(get_settings(self.core.state), "plan_queue_hold_check_failed", detail=detail)
                    await self._hold_if_status(
                        proposal_id, room_id, reason, expected_statuses=("checking",), token=ctx["token"],
                    )
                return "held"
        return "waiting"
