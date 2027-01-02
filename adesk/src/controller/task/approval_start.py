# -*- coding: utf-8 -*-
from __future__ import annotations

from ...texts import server_text
import asyncio
from copy import deepcopy
from datetime import datetime
from pathlib import Path

from ...conversation.basics import all_requests, find_request
from ...executor.executor_pick import UNKNOWN_RATIO_WEEKLY_FLOOR, is_executor_exhausted, step_continue_usage
from ...git import host_commit
from ...identity import CLI_NAMES, CLI_PROVIDERS, canonical_ai, find_agent
from ...plan import plan_queue, progress as plan_progress
from ...plan.proposals_state import all_proposals, find_proposal, require_proposal
from ...project import project_map
from ...project.computer_project import is_computer_project
from ...project.room_recipient import room_toggle
from ...project.rooms_state import find_room
from ...storage.state_copy import copy_state
from ...storage.store_settings import SETTINGS_DEFAULTS, is_test_enabled, state_settings
from ...task import delegation_pick as task_delegation_pick, path_case
from ...task.start_guard import StartWaiting
from ...usage.models import match_window
from ...usage.snapshots import BOTH_WINDOWS, provider_required_windows
from .. import core, state_edit
from . import other_attempts, step_return, wait_guard
from .approved_launch import _unsupported_task_message
from .step_executor import selected_executor, selected_wave, wave_candidates_changed, wave_keys

WINDOW_MINS = (("five_hour", 300), ("weekly", 10080))


def executor_usage_from(snapshot):
    usage = {}
    for provider in snapshot.get("providers", []):
        cli = CLI_NAMES.get(provider.get("provider"))
        if cli:
            rings = [ring for ring in (provider.get("rings") or {}).values() if isinstance(ring, dict)]
            matched = {key: match_window(rings, duration, lambda ring: ring.get("duration_mins"))[0]
                       for key, duration in WINDOW_MINS}
            usage[cli] = {key: (ring or {}).get("remaining_percent") for key, ring in matched.items()}
            for key, ring in matched.items():
                if ring and ring.get("has_data") is not False:
                    usage[cli][key + "_window"] = deepcopy(ring)
            usage[cli]["collection_status"] = provider.get("collection_status")
            required = list(provider.get("required_windows") or provider_required_windows(provider))
            if required != list(BOTH_WINDOWS):
                usage[cli]["required_windows"] = required
            from ...usage.parse_helpers import provider_usage_groups
            groups = deepcopy(provider.get("usage_groups") or
                              provider_usage_groups(provider.get("provider"), provider.get("windows") or []))
            if groups:
                usage[cli]["groups"] = groups
    return usage


def _with_difficulty(proposal, document):
    if proposal.get("difficulty"):
        return proposal
    first = next(step for step in document["steps"] if not step["depends_on"])
    return dict(proposal, difficulty=first["difficulty"])


def _previous_approval(state, proposal):
    plan_path = proposal.get("plan_path")
    if not plan_path:
        return None
    root = Path(proposal["project_root"]).resolve()
    target = (root / plan_path).resolve()
    previous = [p for p in all_proposals(state) if p["id"] != proposal["id"]
                and p.get("approval_id") and p.get("plan_path")
                and Path(p["project_root"]).resolve() == root
                and (root / p["plan_path"]).resolve() == target]
    if not previous:
        return None
    earliest = {}
    needed = {(p["id"], p["approval_id"]) for p in previous if not p.get("approved_at")}
    if needed:
        for r in all_requests(state):
            if r.get("kind") != "task":
                continue
            key = (r.get("proposal_id"), r.get("approval_id"))
            if key in needed:
                created = r["created_at"]
                if key not in earliest or created < earliest[key]:
                    earliest[key] = created

    def approved_at(p):
        return (p.get("approved_at")
                or earliest.get((p["id"], p["approval_id"]), p.get("updated_at", p.get("created_at", ""))))

    return max(previous, key=approved_at, default=None)


class TasksFlowMixin:
    async def read_executor_usage(self, settings):
        snapshot, _ = await self.parts.usage.usage_manager.get_usage_snapshot(settings["agents"], refresh=False)
        return executor_usage_from(snapshot)

    def pick_proposal_executor(self, proposal, settings, usage, *, exhausted=None):
        from ...plan import document as plan_document
        if not proposal.get("difficulty"):
            proposal = _with_difficulty(proposal, plan_document.load(proposal))
        return task_delegation_pick.pick_for_settings(proposal, settings, usage, self.core.store.data_dir,
                                                now=datetime.fromisoformat(core.now_iso()),
                                                exhausted=exhausted)

    def recommend_executor(self, proposal, difficulty, settings, usage, *, exhausted=None):
        extra = {"exhausted": exhausted} if exhausted is not None else {}
        pick = self.pick_proposal_executor(dict(proposal, difficulty=difficulty), settings, usage, **extra)
        applicant = dict(cli=CLI_NAMES[canonical_ai(proposal["agent_id"])],
                         model=proposal["model"], effort=proposal["effort"])
        selected = pick["first"] if pick["chosen"] == "first" else applicant
        return pick, applicant, {k: selected[k] for k in ("cli", "model", "effort")}

    def executor_usage_check(self, usage, executor, settings, *, custom=False):
        five_hour = settings.get("step_continue_five_hour", SETTINGS_DEFAULTS["step_continue_five_hour"])
        return step_continue_usage(usage, executor, five_hour, UNKNOWN_RATIO_WEEKLY_FLOOR,
                                   settings=settings, custom=custom)

    def review_plan_steps(self, proposal, settings, usage, steps, test_warnings):
        existing = proposal.get("executor_pick") or {}
        picked = {}
        if existing.get("difficulty"):
            picked[existing["difficulty"]] = existing
        reviews = []
        for step, warning in zip(steps, test_warnings):
            difficulty = step["difficulty"]
            if difficulty not in picked:
                picked[difficulty] = (deepcopy(existing) if existing.get("difficulty") == difficulty else
                                      self.pick_proposal_executor(dict(proposal, difficulty=difficulty), settings, usage))
            review = dict(key=step["key"], number=step["number"], warnings=[],
                          executor_pick=deepcopy(picked[difficulty]))
            if warning:
                review["warnings"].append(warning)
            reviews.append(review)
        proposal["plan_step_reviews"] = reviews
        return picked

    def validate_approval_input(self, settings, executor=None, wave_enabled=None, wave_executors=None,
                                wave_step_keys=None):
        model_choices = self.parts.usage.model_choices()
        if executor is not None:
            if isinstance(executor, dict):
                if set(executor) != {"cli", "model", "effort"}:
                    raise ValueError(server_text(settings, "task_executor_custom_keys"))
                task_delegation_pick.validated_task_agent(settings, executor, model_choices)
            elif executor not in ("first", "second", "direct"):
                raise ValueError(server_text(settings, "task_executor_choice_invalid"))
        if wave_enabled is not None and type(wave_enabled) is not bool:
            raise ValueError(server_text(settings, "task_wave_choice_invalid"))
        if wave_executors is not None:
            if not isinstance(wave_executors, dict):
                raise ValueError(server_text(settings, "task_wave_choice_invalid"))
            for key, item in wave_executors.items():
                if not isinstance(key, str) or not key:
                    raise ValueError(server_text(settings, "task_wave_choice_invalid"))
                if isinstance(item, dict):
                    if set(item) != {"cli", "model", "effort"}:
                        raise ValueError(server_text(settings, "task_executor_custom_keys"))
                    task_delegation_pick.validated_task_agent(settings, item, model_choices)
                elif item not in ("first", "second"):
                    raise ValueError(server_text(settings, "task_wave_choice_invalid"))
        validated_keys = wave_keys(wave_step_keys, settings)
        if validated_keys is not None and wave_enabled is False:
            raise ValueError(server_text(settings, "task_wave_choice_invalid"))
        if validated_keys is not None and wave_executors is not None and set(wave_executors) - set(validated_keys):
            raise ValueError(server_text(settings, "task_wave_choice_invalid"))
        return validated_keys

    async def create_proposal_async(self, payload, *, relay_profile=None):
        await self.core.flush_owners_async()
        self.core.assert_ready()
        if is_computer_project(self.core.root, self.core.store.data_dir):
            raise ValueError(server_text(None, "plan_proposal_chat_only"))
        root, base = self.core.root, copy_state(self.core.state)
        room = find_room(self.core.state, payload.get("room_id"))
        if room is None:
            raise ValueError(server_text(None, "task_proposal_room_missing"))
        if room.get("deleted_at") is not None:
            raise ValueError(server_text(None, "task_proposal_deleted_room"))
        candidate = copy_state(base)
        payload = deepcopy(payload)
        selected_agent = find_agent(state_settings(candidate)["agents"], payload.get("agent_id"))
        if selected_agent is not None and payload.get("source_message_id") is None:
            payload["agent_id"] = selected_agent["identity"]
        proposal = self.core.task_manager.create(candidate, payload)
        agent = find_agent(state_settings(candidate)["agents"], proposal["agent_id"])
        if not agent or not agent["installed"] or not agent["task_enabled"]:
            raise ValueError(server_text(None, "task_proposal_executor_unavailable"))
        from ...plan import document as plan_document, referenced_tests as plan_test_refs
        document = plan_document.load(proposal)
        review = await asyncio.to_thread(self.review_approval_paths, deepcopy(proposal), document=document)
        model = relay_profile["model"] if relay_profile else agent["model"]
        effort = relay_profile["effort"] if relay_profile else agent["effort"]
        proposal.update(model=model, effort=effort, verification="not_reported",
                        path_check=review["path_check"], wave_enabled=True)
        usage = await self.read_executor_usage(state_settings(candidate))
        proposal["executor_pick"] = self.pick_proposal_executor(_with_difficulty(proposal, document),
                                                                state_settings(candidate), usage)
        steps = deepcopy(document["steps"])
        test_warnings = (await asyncio.to_thread(plan_test_refs.step_warnings, self.core.root, steps)
                         if is_test_enabled(candidate) else [""] * len(steps))
        picked = self.review_plan_steps(proposal, state_settings(candidate), usage, steps, test_warnings)
        proposal["wave_candidates"] = self.wave_card(candidate, proposal, review["baseline"], usage,
                                                     document=document, picks=picked)
        others = await asyncio.to_thread(other_attempts.pending, self, candidate, proposal)
        if others:
            proposal["other_attempts"] = others
        if self.core.root != root:
            raise ValueError(server_text(None, wait_guard.ROOT_CHANGED))
        plan_path = proposal.get("plan_path")
        before = {p["id"]: p for p in all_proposals(base)}

        def submit(latest):
            wait_guard.catch_up(candidate, base, latest,
                                lambda p: bool(plan_path) and p.get("plan_path") == plan_path,
                                server_text(None, "task_proposal_review_changed"))
            state_edit.replace(latest, candidate)

        changed = [p["room_id"] for p in all_proposals(candidate) if p != before.get(p["id"])]
        await state_edit.edit_async(self.core, submit, rooms=[proposal["room_id"], *changed], project=True)
        return {"ok": True, "proposal_id": proposal["id"]}

    def path_review(self, proposal, *, document=None, **review_kwargs):
        planned = (host_commit.planned_files(proposal) if document is None else
                   list(dict.fromkeys(path for step in document["steps"] for path in step.get("files", []))))
        review = path_case.review(self.core.root, planned, **review_kwargs)
        paths = list(dict.fromkeys([*planned, *(item["path"] for item in review.get("items", []))]))
        review["labels"] = project_map.feature_labels(self.core.root, paths)
        return review

    def include_staging(self, paths, baseline):
        from ...git import host_staging
        staged = host_staging.initial_staging(baseline)
        if staged:
            paths["staged_files"] = staged
        return paths

    def read_approval_git(self, proposal, *, document=None, target_step=None, catch_snapshot_errors=False):
        root = Path(self.core.root).resolve()
        has_dot_git = (root / ".git").exists()
        if has_dot_git:
            def read_base():
                try:
                    return host_commit.snapshot(root, hash_files=False), None
                except Exception as error:
                    return None, error

            (base, base_error), listed = host_commit.run_parallel(
                read_base,
                lambda: path_case.list_git_files(root),
            )
        else:
            try:
                base, base_error = host_commit.snapshot(root, hash_files=False), None
            except Exception as error:
                base, base_error = None, error
            listed = None
        if base_error is not None and (
                not catch_snapshot_errors
                or not isinstance(base_error, (host_commit.GitError, OSError, ValueError))):
            raise base_error
        use_listed = has_dot_git and base is not None and base_error is None
        paths = (self.path_review(proposal, document=document, git_files=listed)
                 if use_listed else self.path_review(proposal, document=document))
        if base_error is not None or base is None:
            return dict(base=None, baseline=None, paths=paths)
        try:
            scope = self.task_scope(proposal, target_step=target_step)
            baseline = host_commit.fill_hashes(root, host_commit.scoped_snapshot(root, base, scope))
        except (host_commit.GitError, OSError, ValueError):
            if not catch_snapshot_errors:
                raise
            return dict(base=None, baseline=None, paths=paths)
        return dict(base=base, baseline=baseline, paths=paths)

    def review_approval_paths(self, proposal, *, document=None):
        fetched = self.read_approval_git(proposal, document=document, catch_snapshot_errors=True)
        baseline = fetched["baseline"]
        return dict(path_check=self.include_staging(fetched["paths"], baseline), baseline=baseline)

    async def approve_proposal_async(self, proposal_id, executor=None, *, selections=None, approval_note="",
                                wave_enabled=None, wave_executors=None, wave_step_keys=None,
                                auto_start=False, exhausted=None, expected_queue_status="waiting"):
        wave_step_keys = wave_keys(wave_step_keys, None)
        discovered = await self.parts.usage.discover_agents()
        await self.core.flush_owners_async()
        self.core.assert_ready()
        prepared = None
        while True:
            if self.core.root in self.parts.git.git_initializing:
                raise RuntimeError(server_text(None, "task_approval_git_initializing"))
            source = (self.core.root, self.parts.plan_review.plan_target(self.core.state, proposal_id))
            if auto_start and (not plan_queue.is_queued(source[1]) or source[1]["queue"].get("status") != expected_queue_status):
                raise ValueError(server_text(None, "plan_queue_cancelled_before_start"))
            if prepared is not None and prepared["source"] == source:
                break
            source = deepcopy(source)
            prepared = dict(await asyncio.to_thread(self._approval_snapshots, deepcopy(source[1]),
                                                    wave_step_keys[0] if wave_step_keys else None), source=source)
        base = copy_state(self.core.state)
        candidate = copy_state(base)
        candidate_settings = state_settings(candidate)
        candidate_settings["agents"] = self.parts.usage.agents(
            candidate_settings["worker"], candidate_settings["agents"], discovered)
        proposal = require_proposal(candidate, proposal_id)
        if auto_start and (not plan_queue.is_queued(proposal) or proposal["queue"].get("status") != expected_queue_status):
            raise ValueError(server_text(candidate_settings, "plan_queue_cancelled_before_start"))
        if self.parts.rooms.room_busy(proposal["room_id"]):
            raise StartWaiting(server_text(None, "task_approval_room_busy"))
        self.core.task_manager._assert_start_available(candidate, self.core.tasks)
        from ...plan import document as plan_document
        document = plan_document.load(proposal)
        try:
            plan_document.validate_selections(document, selections or {}, settings=candidate_settings)
        except plan_document.SelectionMismatch as error:
            await self.parts.plan_review.refuse_card_selection(proposal_id, error)
            raise
        agent = find_agent(candidate_settings["agents"], proposal["agent_id"])
        if not agent or not agent["installed"] or not agent["task_enabled"]:
            raise ValueError(_unsupported_task_message(agent, candidate_settings))
        if any(not isinstance(proposal.get(k), str) or not proposal[k].strip() or proposal[k] == "default"
               for k in ("model", "effort")):
            raise ValueError(server_text(None, "task_approval_model_effort_missing"))
        if "error" in prepared:
            raise prepared["error"]
        git_baseline, paths = prepared["baseline"], prepared["paths"]
        usage = await self.read_executor_usage(candidate_settings)
        current_now = datetime.fromisoformat(core.now_iso())
        pick_kwargs = {"exhausted": exhausted} if auto_start else {}
        pick = self.pick_proposal_executor(_with_difficulty(proposal, document), candidate_settings, usage, **pick_kwargs)
        previous = proposal.get("executor_pick") or {}
        room = find_room(candidate, proposal["room_id"]) or {}
        room_auto = auto_start and room_toggle(room, candidate_settings, "executor_auto") is True
        if auto_start and room_auto:
            choice = "first"
            if pick.get("chosen") != "first" or not isinstance(pick.get("first"), dict):
                raise ValueError(pick.get("reason") or server_text(candidate_settings, "executor_no_recommendation"))
        else:
            choice = executor if executor is not None else (pick["chosen"] or "direct")
        picks = {pick["difficulty"]: pick} if pick.get("difficulty") else None
        card = dict(proposal, wave_candidates=self.wave_card(candidate, proposal, git_baseline, usage,
                                                             document=document, picks=picks, **pick_kwargs))
        call_wave_enabled, call_wave_executors, call_wave_keys = wave_enabled, wave_executors, wave_step_keys
        if auto_start and room_auto:
            if wave_enabled is False:
                call_wave_enabled, call_wave_executors, call_wave_keys = False, None, None
            else:
                if wave_enabled is True:
                    card["wave_enabled"] = True
                call_wave_enabled, call_wave_executors, call_wave_keys = None, None, None
        elif auto_start:
            explicit_wave = wave_enabled is True or (wave_enabled is not False and (
                wave_executors is not None or wave_step_keys is not None))
            if explicit_wave and (wave_executors is not None or wave_step_keys is not None):
                if wave_candidates_changed(proposal, card, wave_executors if isinstance(wave_executors, dict) else {}):
                    raise ValueError(server_text(candidate_settings, "task_wave_changed"))
            elif wave_enabled is True and wave_executors is None and wave_step_keys is None:
                card["wave_enabled"] = True
                call_wave_enabled = None
        else:
            explicit_wave = wave_enabled is True or (wave_enabled is not False and (
                wave_executors is not None or wave_step_keys is not None))
            wave_changed = explicit_wave and wave_candidates_changed(
                proposal, card, wave_executors if isinstance(wave_executors, dict) else {})
            if wave_changed or (not (explicit_wave and card["wave_candidates"])
                                and any(pick[key] != previous.get(key) for key in ("first", "second", "chosen"))):
                def update_pick(latest):
                    require_proposal(latest, proposal_id).update(
                        executor_pick=deepcopy(pick), wave_candidates=deepcopy(card["wave_candidates"])
                    )

                await state_edit.edit_async(self.core, update_pick, rooms=[proposal["room_id"]])
                raise ValueError(server_text(None, "task_wave_changed" if wave_changed else "task_approval_executor_changed"))
        model_choices = self.parts.usage.model_choices()
        enabled, choices, wave = selected_wave(card, choice, call_wave_enabled, call_wave_executors, candidate_settings,
                                               call_wave_keys, model_choices=model_choices, usage=usage)
        proposal.update(executor_pick=pick, wave_enabled=enabled, wave_executors=choices,
                        wave_candidates=card["wave_candidates"],
                        wave_limit=len(wave) if call_wave_keys is not None else None)
        applicant = dict(cli=CLI_NAMES[canonical_ai(proposal["agent_id"])],
                         model=proposal["model"], effort=proposal["effort"])
        actual = next(iter(wave.values())) if wave else selected_executor(
            dict(pick=pick, direct=applicant), choice, candidate_settings, model_choices=model_choices, usage=usage)
        if auto_start:
            for target in (wave.values() if wave else (actual,)):
                if is_executor_exhausted(target, exhausted, usage=usage, now=current_now, settings=candidate_settings):
                    raise ValueError(server_text(
                        candidate_settings, "plan_queue_hold_executor_exhausted",
                        agent=CLI_PROVIDERS.get(target["cli"], target["cli"]),
                    ))
                if usage:
                    check = step_continue_usage(usage, target, 0, 0, now=current_now,
                                                settings=candidate_settings, custom=True)
                    if check["blocked"]:
                        raise ValueError(check["reason"])
        choice = actual["choice"]
        proposal["executor"] = actual
        agent = task_delegation_pick.find_task_agent(candidate_settings["agents"], actual["cli"])
        if not auto_start:
            shown = {k: v for k, v in proposal.get("path_check", paths).items() if k != "labels"}
            if {k: v for k, v in paths.items() if k != "labels"} != shown:
                def update_paths(latest):
                    require_proposal(latest, proposal_id)["path_check"] = deepcopy(paths)

                await state_edit.edit_async(self.core, update_paths, rooms=[proposal["room_id"]])
                raise ValueError(server_text(None, "task_approval_path_changed"))
        else:
            proposal["path_check"] = deepcopy(paths)
        if paths["blocked"]:
            raise ValueError(server_text(None, "task_approval_path_mismatch"))
        others = await asyncio.to_thread(other_attempts.pending, self, candidate, proposal,
                                         base=prepared.get("base"))
        if self.core.root != source[0]:
            raise ValueError(server_text(None, wait_guard.ROOT_CHANGED))
        wait_guard.catch_up(candidate, base, self.core.state, lambda p: p["id"] == proposal_id,
                            server_text(None, "task_approval_state_changed"))
        protected = await other_attempts.checked_items(self.core, proposal, others)
        proposal["approval_note"] = approval_note
        if getattr(self.core, 'task_committing', False):
            raise StartWaiting(server_text(None, "task_wait_for_commit"))
        changes = await wait_guard.wait(self.core, candidate, proposal_id, self._resubmit_changes(candidate, proposal))
        self.core.task_manager.approve(candidate, proposal_id, selections)
        proposal["approved_at"] = core.now_iso()
        plan_progress.requested_start(proposal)
        step_return.resubmit_attempt(proposal, changes)

        def check_queue_waiting(latest):
            latest_proposal = find_proposal(latest, proposal_id)
            if not plan_queue.is_queued(latest_proposal) or latest_proposal["queue"].get("status") != expected_queue_status:
                raise ValueError(server_text(None, "plan_queue_cancelled_before_start"))

        return await self.launch_approved_task(candidate, proposal, agent, git_baseline, choice, proposal["executor"],
                                                others=protected, wave_selection=wave,
                                                wave_shown=[row["key"] for row in card["wave_candidates"]],
                                                before_commit=check_queue_waiting if auto_start else None)

    async def _resubmit_changes(self, candidate, proposal):
        source = _previous_approval(candidate, proposal)
        if source is None:
            return None
        question = source.get("task_question") or {}
        previous = (find_request(candidate, question.get("request_id"))
                    if question.get("state") == "waiting" else None)
        return dict(source_proposal_id=source["id"],
                    question=dict(step=question.get("target_step"),
                                  questions=plan_progress.question_lines(question)) if previous else None)

    def reject_proposal(self, proposal_id):
        return self.core.call(self._reject_proposal(proposal_id))

    async def _reject_proposal(self, proposal_id):
        self.core.assert_ready()
        room_id = require_proposal(self.core.state, proposal_id)["room_id"]

        def reject(candidate):
            self.core.task_manager.reject(candidate, proposal_id)

        await state_edit.edit_async(self.core, reject, rooms=[room_id])
        proposal = require_proposal(self.core.state, proposal_id)
        if proposal.get("plan_path"):
            await self.parts.plan_records.settle_plan_file_off_loop(proposal_id)
        else:
            await self.parts.plan_queue.advance()
        return {"ok": True}
