from __future__ import annotations

from ...plan import step_states
from ...texts import server_text
import asyncio
import uuid
from copy import deepcopy

from ...conversation.basics import all_messages, all_requests, append_message_item, require_message
from ...executor.executor_pick import DEFAULT_THRESHOLDS, step_continue_usage, window_percent
from ...git import host_commit
from ...identity import CLI_NAMES, canonical_ai
from ...plan import document as plan_document, lifecycle as plan_lifecycle, progress as plan_progress, resume as plan_resume
from ...plan.proposals_state import all_proposals, find_proposal, require_proposal
from ...project.room_recipient import room_toggle
from ...project.rooms_state import require_room
from ...storage import chat_record
from ...storage.chat_storage import last_task_request
from ...storage.store_settings import SETTINGS_DEFAULTS, state_settings
from .. import state_edit
from ..core import now_iso
from ..plan.sync import changed as plan_changed
from .step_executor import StepAlreadyStarted, restore_executor


def _step_conditions(state, proposal_id):
    proposal = require_proposal(state, proposal_id)
    room = require_room(state, proposal["room_id"])
    display = {"ui_theme", "ui_theme_day_start", "ui_theme_day_end", "pet_enabled",
               "pet_choice", "text_scale", "web_urls", "web_names", "usage_warn_percent",
               "usage_danger_percent", "report_sections_open", "agent_card_order"}
    return deepcopy(dict(proposal=proposal,
        settings={k: v for k, v in state_settings(state).items() if k not in display},
        toggles={k: room_toggle(room, state_settings(state), k)
                 for k in ("executor_auto", "task_session_auto_reset")},
        requests=[r for r in all_requests(state) if r.get("run_id") == proposal.get("run_id")],
        reports=[m for m in all_messages(state) if m.get("run_id") == proposal.get("run_id")
                 and m.get("plan_result")], locks=state["locks"]))


def _done_number(proposal, document):
    numbers = {s["key"]: s["number"] for s in document["steps"]}
    return "·".join(numbers.get(key, key) for key in plan_progress.run_steps(proposal["plan_progress"]))


def _boundary_cards(state):
    cards = {}
    for message in reversed(all_messages(state)):
        token = (message.get("step_boundary") or {}).get("token")
        if token:
            cards.setdefault(token, []).append(message)
    return cards


class StepBoundaryMixin:
    def _waiting_card(self, proposal, cards=None):
        boundary = proposal.get("step_boundary") or {}
        if (proposal["id"] in self.parts.plan_records.plan_report_actions
                or proposal.get("status") != "completed" or self.core.storage_error or self.core.pending_results
                or proposal.get("plan_lifecycle", {}).get("state") in plan_lifecycle.CLOSED
                or boundary.get("state") != "waiting" or boundary.get("blocked_reason")
                or boundary.get("auto_starting")
                or not boundary.get("token") or boundary.get("run_id") != proposal.get("run_id")
                or boundary.get("approval_id") != proposal.get("approval_id")):
            return None
        messages = reversed(all_messages(self.core.state)) if cards is None else cards.get(boundary["token"], ())
        for message in messages:
            card = message.get("step_boundary") or {}
            if (card.get("blocked_reason") or card.get("auto_starting")
                    or any(card.get(k) != boundary[k] for k in ("state", "token", "run_id", "approval_id"))):
                continue
            try:
                current, report = plan_lifecycle.target(self.core.state, message["id"], boundary["approval_id"], card=True)
            except ValueError:
                continue
            if current["id"] == proposal["id"] and not (report.get("evidence") or {}).get("commit_error"):
                return message["id"]
        return None

    async def refresh_waiting_step_boundaries(self, snapshot):
        from .approval_start import executor_usage_from
        usage = executor_usage_from(snapshot)
        if not any(window_percent(group, key) is not None for provider in usage.values()
                   for group in (provider, *provider.get("groups", {}).values()) for key in ("five_hour", "weekly")):
            return
        root = self.core.root
        indexed_messages = None
        for proposal in all_proposals(self.core.state):
            if self.core.root != root:
                return
            if not proposal.get("step_boundary") or proposal != find_proposal(self.core.state, proposal["id"]):
                continue
            messages = all_messages(self.core.state)
            if messages is not indexed_messages:
                indexed_messages = messages
                cards = _boundary_cards(self.core.state)
            message_id = self._waiting_card(proposal, cards)
            if not message_id:
                continue
            target = plan_progress.next_step(proposal)
            old = proposal["step_boundary"]
            if not target or target["key"] != old.get("target_step"):
                continue
            conditions = _step_conditions(self.core.state, proposal["id"])
            baseline = await self._step_baseline(proposal, target)
            current = find_proposal(self.core.state, proposal["id"])
            if (self.core.root != root or not current or self._waiting_card(current) != message_id
                    or _step_conditions(self.core.state, proposal["id"]) != conditions):
                continue
            settings = state_settings(self.core.state)
            document = plan_document.load(current)
            fresh = self._build_boundary(current, target, settings, baseline, usage, None, document)
            if dict(fresh, token=old["token"]) != old:
                await self.save_step_boundary(current["id"], fresh, message_id)

    async def _step_baseline(self, proposal, target):
        try:
            return await asyncio.to_thread(self.task_snapshot, proposal, target_step=target["key"])
        except (host_commit.GitError, OSError, ValueError):
            return None

    async def step_boundary_decision(self, proposal, *, held=False, usage_out=None):
        from .approval_start import executor_usage_from
        from ..plan.sync import sync
        root = self.core.root
        failure = await sync(self, proposal["id"])
        proposal = require_proposal(self.core.state, proposal["id"])
        conditions = _step_conditions(self.core.state, proposal["id"])
        settings = deepcopy(state_settings(self.core.state))
        if failure:
            number = "·".join(plan_progress.run_steps(proposal["plan_progress"]))
            return dict(token=uuid.uuid4().hex, state="waiting", run_id=proposal["run_id"],
                approval_id=proposal["approval_id"], target_step="", target_number="",
                target_title="", target_work="", auto=False, pick={}, checks={}, reason=failure,
                blocked_reason=failure, usage_warning=None,
                text=server_text(settings, "task_step_waiting", step=number, reason=failure))
        target = plan_progress.next_step(proposal)
        if target is None:
            return None
        blocked_reason = None
        try:
            snapshot, _ = await self.parts.usage.read_action_usage(settings["agents"])
            usage = executor_usage_from(snapshot)
        except Exception:
            usage = {}
        baseline = await self._step_baseline(proposal, target)
        if self.core.root != root:
            raise ValueError(server_text(settings, "task_usage_project_changed"))
        if (_step_conditions(self.core.state, proposal["id"]) != conditions
                or self.core.storage_error or self.core.pending_results):
            current_proposal = find_proposal(self.core.state, proposal["id"]) or {}
            if (current_proposal.get("run_id") != proposal["run_id"]
                    and target["key"] in plan_progress.run_steps(current_proposal.get("plan_progress"))):
                raise StepAlreadyStarted(server_text(settings, "task_step_already_started", step=target["number"]))
            if (current_proposal.get("run_id") != proposal["run_id"]
                    or current_proposal.get("approval_id") != proposal["approval_id"]
                    or current_proposal.get("status") != "completed"):
                raise ValueError(server_text(settings, "task_usage_plan_changed"))
            blocked_reason, usage = server_text(settings, "task_usage_state_changed"), {}
        document = plan_document.load(proposal)
        if usage_out is not None:
            usage_out.update(usage)
        boundary = self._build_boundary(proposal, target, settings, baseline, usage, blocked_reason, document)
        if held:
            current = require_proposal(self.core.state, proposal["id"])
            boundary["done_number"] = _done_number(current, document)
        return boundary

    def _build_boundary(self, proposal, target, settings, baseline, usage, blocked_reason, document):
        pick = self.pick_proposal_executor(dict(proposal, difficulty=target["difficulty"]), settings, usage)
        applicant = dict(cli=CLI_NAMES[canonical_ai(proposal["agent_id"])],
                         model=proposal["model"], effort=proposal["effort"])
        selected = pick.get(pick["chosen"]) if pick["chosen"] in ("first", "second") else applicant
        selected = {k: selected[k] for k in ("cli", "model", "effort")}
        previous = restore_executor(last_task_request(self.core.state, proposal), proposal)
        checks = {}
        for key, actual in (("recommended", selected), ("previous", previous)):
            checks[key] = step_continue_usage(usage, actual, settings.get("step_continue_five_hour", SETTINGS_DEFAULTS["step_continue_five_hour"]),
                                             settings.get("executor_thresholds", DEFAULT_THRESHOLDS)["weekly"], settings=settings)
            if blocked_reason:
                checks[key].update(allowed=False, reason=blocked_reason)
        room = require_room(self.core.state, proposal["room_id"])
        auto = room_toggle(room, settings, "executor_auto")
        reason = checks["recommended"]["reason"]
        if not auto:
            reason = server_text(settings, "task_step_auto_off") + reason
        warning = None
        if not blocked_reason and checks["recommended"]["blocked"]:
            warning = server_text(settings, "task_step_usage_warning") + checks["recommended"]["reason"]
        number = _done_number(proposal, document)
        if auto and not blocked_reason:
            text = server_text(settings, "task_step_auto_next", step=number) + (f" — {warning}" if warning else "")
        else:
            text = server_text(settings, "task_step_waiting", step=number, reason=reason)
        boundary = dict(token=uuid.uuid4().hex, state="waiting", run_id=proposal["run_id"],
                        approval_id=proposal["approval_id"], target_step=target["key"], auto=auto, pick=pick,
                        recommended=selected, previous=previous, direct=applicant,
                        target_number=target["number"], target_title=target["title"], target_work="",
                        checks=checks, reason=reason,
                        blocked_reason=blocked_reason, usage_warning=warning, text=text)
        wave = self.wave_card(self.core.state, proposal, baseline, usage, document=document)
        boundary.update(wave_enabled=proposal.get("wave_enabled", True), wave_candidates=wave)
        if wave and boundary["wave_enabled"] and pick["chosen"] != "direct":
            limit = proposal.get("wave_limit") if auto else None
            boundary["wave_numbers"] = [step["number"] for step in wave][:limit or None]
        return boundary

    async def save_step_boundary(self, proposal_id, boundary, message_id=None):
        conditions = _step_conditions(self.core.state, proposal_id)

        def save(candidate):
            if _step_conditions(candidate, proposal_id) != conditions:
                raise ValueError(server_text(state_settings(candidate), "task_usage_state_changed"))
            proposal = require_proposal(candidate, proposal_id)
            proposal["step_boundary"] = deepcopy(boundary)
            report = next(m for m in reversed(all_messages(candidate)) if m.get("plan_result")
                          and m.get("proposal_id") == proposal_id and m.get("run_id") == boundary["run_id"])
            if boundary["state"] != "held":
                host = require_message(candidate, message_id) if message_id else report
                host["step_boundary"] = deepcopy(boundary)
            report["plan_result"]["controls"] = plan_lifecycle.control_actions(proposal, report)
            if boundary["state"] == "held" and boundary["text"] not in report.get("summary", ""):
                for field in ("summary", "text"):
                    report[field] = (report.get(field) or "") + "\n" + boundary["text"]
        await state_edit.edit_async(self.core, save, rooms=[state_edit.plan_room(self.core, proposal_id)])

    async def refresh_report_controls(self, proposal_id):
        def refresh(candidate):
            proposal = require_proposal(candidate, proposal_id)
            report = plan_resume.latest_report(candidate, proposal) or None
            if report is None:
                return state_edit.SKIP
            proposal.pop("step_boundary", None)
            report["plan_result"]["controls"] = plan_lifecycle.control_actions(proposal, report)

        await state_edit.edit_async(self.core, refresh, rooms=[state_edit.plan_room(self.core, proposal_id)])

    async def show_step_boundary(self, proposal, message_id=None, *, held=False):
        current = require_proposal(self.core.state, proposal["id"])
        if (current.get("plan_lifecycle") or {}).get("state") in plan_lifecycle.CLOSED:
            return
        try:
            usage = {}
            boundary = await self.step_boundary_decision(proposal, held=held, usage_out=usage)
        except StepAlreadyStarted as started:
            await self.notify_step_started(proposal["id"], started)
            return
        if boundary is None:
            from ..plan.completion import close_revised_plan
            await close_revised_plan(self.parts.plan_records, proposal["id"])
            return
        proposal = require_proposal(self.core.state, proposal["id"])
        if held:
            number = boundary.get("done_number")
            if number is None:
                number = _done_number(proposal, plan_document.load(proposal))
            boundary.update(state="held", done_number=number,
                            text=server_text(None, "task_step_relay_next", step=number))
        auto_starting = not held and boundary["auto"] and not boundary.get("blocked_reason")
        if auto_starting:
            boundary["auto_starting"] = True
        await self.save_step_boundary(proposal["id"], boundary, message_id)
        if auto_starting:
            root = self.core.root
            try:
                await self.continue_step_boundary(proposal["id"], boundary, "recommended", auto=True, usage=usage)
            except BaseException:
                await self._clear_auto_starting(proposal["id"], boundary["token"], root)
                raise

    async def _clear_auto_starting(self, proposal_id, token, root):
        try:
            if self.core.root != root:
                return

            def clear(candidate):
                if self.core.root != root:
                    return state_edit.SKIP
                proposal = find_proposal(candidate, proposal_id)
                if not proposal:
                    return state_edit.SKIP
                boundary = proposal.get("step_boundary") or {}
                if boundary.get("token") != token or boundary.get("state") != "waiting":
                    return state_edit.SKIP
                changed = boundary.pop("auto_starting", None) is not None
                for message in all_messages(candidate):
                    card = message.get("step_boundary")
                    if (isinstance(card, dict) and card.get("token") == token
                            and card.get("state") == boundary["state"]
                            and card.pop("auto_starting", None) is not None):
                        changed = True
                return None if changed else state_edit.SKIP

            await state_edit.edit_async(self.core, clear, rooms=[state_edit.plan_room(self.core, proposal_id)])
        except Exception:
            pass

    async def notify_step_started(self, proposal_id, started):
        def notify(candidate):
            append_message_item(candidate, chat_record.notice_message(
                require_proposal(candidate, proposal_id)["room_id"], str(started), "step_already_started",
                request_id=None))

        await state_edit.edit_async(self.core, notify, rooms=[state_edit.plan_room(self.core, proposal_id)])

    async def end_relay_plan(self, proposal_id):
        root, state = self.core.root, self.core.state
        found = self._relay_plan_end(state, proposal_id)
        if found is None:
            return False
        audit = await self.optional_map_audit(plan_lifecycle.close_audit(state, root, *found))
        if self.core.root != root:
            return False
        ended = []
        await state_edit.edit_async(self.core, lambda candidate: self._end_relay_plan_in(candidate, proposal_id, ended, audit),
                        rooms=[state_edit.plan_room(self.core, proposal_id)])
        return bool(ended)

    @staticmethod
    def _relay_plan_end(state, proposal_id):
        proposal = require_proposal(state, proposal_id)
        if (proposal.get("plan_lifecycle", {}).get("state") in plan_lifecycle.CLOSED
                or not plan_lifecycle.ended(state, proposal)):
            return None
        report = next((m for m in reversed(all_messages(state))
                       if m.get("proposal_id") == proposal_id and m.get("plan_result")), None)
        if report is None or (report.get("evidence") or {}).get("commit_error"):
            return None
        return proposal, report

    def _end_relay_plan_in(self, candidate, proposal_id, ended, audit):
        found = self._relay_plan_end(candidate, proposal_id)
        if found is None:
            return state_edit.SKIP
        proposal, report = found
        from ...task.start_guard import _close_question
        if proposal.get("task_question"):
            _close_question(candidate, proposal)
        proposal["status"] = "completed"
        proposal["plan_progress"]["execution"] = "completed"
        proposal.pop("step_boundary", None)
        if (report.get("status") == "completed" and report.get("process_ended") is True
                and all(proposal["plan_progress"]["steps"][k]["state"] == step_states.VERIFIED
                        for k in report["plan_result"]["steps"])):
            plan_lifecycle.accept(candidate, proposal, report, now_iso())
        plan_lifecycle.close(candidate, proposal, report, now_iso(), audit)
        report["plan_result"]["controls"] = []
        ended.append(proposal_id)

    async def handle_step_boundary(self, request, *, relay=False):
        with self.core.project_context(request.get("project_root") or self.core.root):
            proposal = find_proposal(self.core.state, request["proposal_id"])
            if (not proposal or proposal.get("run_id") != request["run_id"]
                    or proposal.get("plan_lifecycle", {}).get("state") in plan_lifecycle.CLOSED
                    or proposal.get("status") != "completed" or self.core.storage_error or self.core.state["locks"]
                    or request["id"] in self.core.pending_results
                    or plan_progress.at_end(proposal) and not plan_changed(self.core.state, proposal)
                    or proposal["plan_progress"]["steps"][request["target_step"]]["state"] not in step_states.DONE):
                return
            report = next((m for m in reversed(all_messages(self.core.state)) if m.get("request_id") == request["id"]
                           and m.get("plan_result")), None)
            held = bool(request.get("task_relay") and report and report.get("verification") != "user_accepted"
                        and (report.get("relay_error") or report.get("relay_next") != "next_step"))
            if (not report or (report.get("evidence") or {}).get("commit_error") or held and not relay
                    or report.get("relay_pending")):
                return
            host = None
            if relay and not held and request.get("task_relay") and report.get("relay_request_id"):
                from ...message_rules import parse_markers
                host = next((m["id"] for m in all_messages(self.core.state) if m.get("purpose") == "task_relay"
                             and m.get("task_report_id") == report["id"] and not m.get("deleted_at")
                             and parse_markers(m.get("raw_text", m.get("text", "")))["body"]), None)
            await self.show_step_boundary(proposal, host, held=held)

    async def show_chat_step_boundary(self, message, *, proposal_id=None):
        from ...conversation.desk_guide import waiting_step
        waiting = waiting_step(self.core.state, message["room_id"])
        if proposal_id is not None:
            found = find_proposal(self.core.state, proposal_id)
            waiting = (found, None) if found is not None else None
        if waiting is None or self.core.storage_error or self.core.state["locks"]:
            return
        proposal = waiting[0]
        report = plan_resume.latest_report(self.core.state, proposal) or None
        if not report or (report.get("evidence") or {}).get("commit_error"):
            return
        if report.get("relay_final_hold") and not await self.accept_held_relay(proposal, report):
            return
        proposal = require_proposal(self.core.state, proposal["id"])
        await self.show_step_boundary(proposal, message["id"])

    async def continue_step_boundary(self, proposal_id, boundary, choice, *, wave_enabled=None, wave_executors=None,
                                     wave_step_keys=None, auto=False, usage=None):
        from .step_executor import selected_executor, selected_wave
        settings = state_settings(self.core.state)
        model_choices = self.parts.usage.model_choices()
        enabled, choices, wave = selected_wave(boundary, choice, wave_enabled, wave_executors, settings, wave_step_keys,
                                               model_choices=model_choices, usage=usage)
        limit = (require_proposal(self.core.state, proposal_id).get("wave_limit") if auto
                 else len(wave) if wave_step_keys is not None else None)
        if auto and limit and len(wave) > limit:
            wave = dict(list(wave.items())[:limit])
            choices = {key: choices[key] for key in wave}
        actual = next(iter(wave.values())) if wave else selected_executor(
            boundary, choice, settings, model_choices=model_choices, usage=usage)
        return await self.start_next_plan_step(proposal_id, boundary["approval_id"], actual,
            wave_enabled=enabled, wave_executors=choices, wave_selection=wave,
            wave_shown=[row["key"] for row in boundary.get("wave_candidates", [])], wave_limit=limit)
