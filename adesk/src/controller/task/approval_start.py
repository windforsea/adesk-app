# -*- coding: utf-8 -*-
from __future__ import annotations

from ...texts import server_text
import asyncio
from copy import deepcopy
from datetime import datetime
from pathlib import Path

from ...conversation.basics import all_requests, find_request
from ...git import host_commit
from ...identity import CLI_NAMES, canonical_ai, find_agent
from ...plan import progress as plan_progress
from ...plan.proposals_state import all_proposals, require_proposal
from ...project import project_map
from ...project.computer_project import is_computer_project
from ...project.rooms_state import find_room
from ...storage.store_settings import state_settings
from ...task import delegation_pick as task_delegation_pick, path_case
from ...usage.models import match_window
from .. import core, state_edit
from . import other_attempts, step_return, wait_guard
from .approved_launch import _unsupported_task_message
from .step_executor import executor_reason, selected_wave, wave_candidates_changed, wave_keys

WINDOW_MINS = (("five_hour", 300), ("weekly", 10080))
_ACTIVE_COLLECTION_STATUSES = ("fresh", "stale")


def _is_weekly_only_rings(collection_status, five_hour_ring, weekly_ring):
    if collection_status not in _ACTIVE_COLLECTION_STATUSES:
        return False
    outer_absent = (five_hour_ring is None
                    or (five_hour_ring.get("has_data") is False
                        and five_hour_ring.get("status") in _ACTIVE_COLLECTION_STATUSES))
    inner_valid = (isinstance(weekly_ring, dict)
                   and weekly_ring.get("has_data") is not False
                   and weekly_ring.get("status") in _ACTIVE_COLLECTION_STATUSES
                   and weekly_ring.get("remaining_percent") is not None)
    return outer_absent and inner_valid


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
            collection_status = provider.get("collection_status")
            usage[cli]["collection_status"] = collection_status
            if _is_weekly_only_rings(collection_status, matched["five_hour"], matched["weekly"]):
                usage[cli]["required_windows"] = ["weekly"]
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

    def pick_proposal_executor(self, proposal, settings, usage):
        from ...plan import document as plan_document
        if not proposal.get("difficulty"):
            proposal = _with_difficulty(proposal, plan_document.load(proposal))
        return task_delegation_pick.pick_for_settings(proposal, settings, usage, self.core.store.data_dir,
                                                now=datetime.fromisoformat(core.now_iso()))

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

    async def create_proposal_async(self, payload):
        await self.core.flush_owners_async()
        self.core.assert_ready()
        if is_computer_project(self.core.root, self.core.store.data_dir):
            raise ValueError(server_text(None, "plan_proposal_chat_only"))
        root, base = self.core.root, deepcopy(self.core.state)
        room = find_room(self.core.state, payload.get("room_id"))
        if room is None:
            raise ValueError(server_text(None, "task_proposal_room_missing"))
        if room.get("deleted_at") is not None:
            raise ValueError(server_text(None, "task_proposal_deleted_room"))
        candidate = deepcopy(base)
        payload = deepcopy(payload)
        selected_agent = find_agent(state_settings(candidate)["agents"], payload.get("agent_id"))
        if selected_agent is not None and payload.get("source_message_id") is None:
            payload["agent_id"] = selected_agent["identity"]
        proposal = self.core.task_manager.create(candidate, payload)
        agent = find_agent(state_settings(candidate)["agents"], proposal["agent_id"])
        if not agent or not agent["installed"] or not agent["task_enabled"]:
            raise ValueError(server_text(None, "task_proposal_executor_unavailable"))
        review = await asyncio.to_thread(self.review_approval_paths, deepcopy(proposal))
        proposal.update(model=agent["model"], effort=agent["effort"], verification="not_reported",
                        path_check=review["path_check"], wave_enabled=True)
        usage = await self.read_executor_usage(state_settings(candidate))
        from ...plan import document as plan_document, referenced_tests as plan_test_refs
        document = plan_document.load(proposal)
        proposal["executor_pick"] = self.pick_proposal_executor(_with_difficulty(proposal, document),
                                                                state_settings(candidate), usage)
        steps = deepcopy(document["steps"])
        test_warnings = await asyncio.to_thread(plan_test_refs.step_warnings, self.core.root, steps)
        picked = self.review_plan_steps(proposal, state_settings(candidate), usage, steps, test_warnings)
        proposal["wave_candidates"] = self.wave_card(candidate, proposal, review["baseline"], usage, picks=picked)
        others = await asyncio.to_thread(other_attempts.pending, self, candidate, proposal)
        if others:
            proposal["other_attempts"] = others
        if self.core.root != root:
            raise ValueError(server_text(None, wait_guard.ROOT_CHANGED))
        plan_path = proposal.get("plan_path")
        before = {p["id"]: p for p in all_proposals(base)}
        rejected = [p["id"] for p in all_proposals(candidate)
                    if p["status"] == "rejected" and before.get(p["id"], {}).get("status") == "pending"]

        def submit(latest):
            wait_guard.catch_up(candidate, base, latest,
                                lambda p: (bool(plan_path) and p.get("plan_path") == plan_path) or p["id"] in rejected,
                                server_text(None, "task_proposal_review_changed"))
            state_edit.replace(latest, candidate)

        changed = [p["room_id"] for p in all_proposals(candidate) if p != before.get(p["id"])]
        await state_edit.edit_async(self.core, submit, rooms=[proposal["room_id"], *changed], project=True)
        for proposal_id in rejected:
            if before[proposal_id].get("plan_path"):
                await self.parts.plan_records.settle_plan_file_off_loop(proposal_id)
        return {"ok": True, "proposal_id": proposal["id"]}

    def path_review(self, proposal, *, document=None):
        planned = (host_commit.planned_files(proposal) if document is None else
                   list(dict.fromkeys(path for step in document["steps"] for path in step.get("files", []))))
        review = path_case.review(self.core.root, planned)
        paths = list(dict.fromkeys([*planned, *(item["path"] for item in review.get("items", []))]))
        review["labels"] = project_map.feature_labels(self.core.root, paths)
        return review

    def review_approval_paths(self, proposal):
        paths = self.path_review(proposal)
        try:
            baseline = self.task_snapshot(proposal)
        except (host_commit.GitError, OSError, ValueError):
            baseline = None
        return dict(path_check=paths, baseline=baseline)

    async def approve_proposal_async(self, proposal_id, executor=None, *, selections=None, approval_note="",
                                wave_enabled=None, wave_executors=None, wave_step_keys=None):
        wave_step_keys = wave_keys(wave_step_keys, None)
        discovered = await self.parts.usage.discover_agents()
        await self.core.flush_owners_async()
        self.core.assert_ready()
        prepared = None
        while True:
            if self.core.root in self.parts.git.git_initializing:
                raise RuntimeError(server_text(None, "task_approval_git_initializing"))
            source = (self.core.root, self.parts.plan_review.plan_target(self.core.state, proposal_id))
            if prepared is not None and prepared["source"] == source:
                break
            source = deepcopy(source)
            prepared = dict(await asyncio.to_thread(self._approval_snapshots, deepcopy(source[1]),
                                                    wave_step_keys[0] if wave_step_keys else None), source=source)
        base = deepcopy(self.core.state)
        candidate = deepcopy(base)
        candidate_settings = state_settings(candidate)
        candidate_settings["agents"] = self.parts.usage.agents(
            candidate_settings["worker"], candidate_settings["agents"], discovered)
        proposal = require_proposal(candidate, proposal_id)
        if self.parts.rooms.room_busy(proposal["room_id"]):
            raise RuntimeError(server_text(None, "task_approval_room_busy"))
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
        latest_document = None if proposal.get("difficulty") else plan_document.load(proposal)
        pick = self.pick_proposal_executor(_with_difficulty(proposal, latest_document) if latest_document else proposal,
                                           candidate_settings, usage)
        previous = proposal.get("executor_pick") or {}
        choice = executor if executor is not None else (pick["chosen"] or "direct")
        picks = {pick["difficulty"]: pick} if pick.get("difficulty") else None
        card = dict(proposal, wave_candidates=self.wave_card(candidate, proposal, git_baseline, usage,
                                                             document=latest_document, picks=picks))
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
        enabled, choices, wave = selected_wave(card, choice, wave_enabled, wave_executors, candidate_settings,
                                               wave_step_keys)
        proposal.update(executor_pick=pick, wave_enabled=enabled, wave_executors=choices,
                        wave_candidates=card["wave_candidates"],
                        wave_limit=len(wave) if wave_step_keys is not None else None)
        applicant = dict(cli=CLI_NAMES[canonical_ai(proposal["agent_id"])],
                         model=proposal["model"], effort=proposal["effort"])
        if wave:
            selected = next(iter(wave.values()))
            choice = selected["choice"]
        elif isinstance(choice, dict):
            selected = deepcopy(choice)
            installed = task_delegation_pick.enabled_clis(candidate_settings)
            if (set(selected) != {"cli", "model", "effort"}
                    or not isinstance(selected.get("cli"), str) or selected["cli"] not in installed
                    or any(not isinstance(selected.get(k), str) or not selected[k].strip()
                           for k in ("model", "effort"))):
                raise ValueError(server_text(None, "task_approval_custom_invalid"))
            choice = "custom"
        elif choice in ("first", "second"):
            selected = pick[choice]
            if selected is None:
                raise ValueError(server_text(None, "task_executor_rank_empty"))
        elif choice == "direct":
            selected = None
        else:
            raise ValueError(server_text(None, "task_executor_choice_invalid"))
        reason = selected["reason"] if wave else executor_reason(None, choice)
        actual = selected or applicant
        proposal["executor"] = dict(choice=choice, reason=reason, source=(selected or {}).get("source", pick["source"]),
                                    **{k: actual[k] for k in ("cli", "model", "effort")})
        agent = next(task_delegation_pick.cli_agents(candidate_settings["agents"], actual["cli"]))
        shown = {k: v for k, v in proposal.get("path_check", paths).items() if k != "labels"}
        if {k: v for k, v in paths.items() if k != "labels"} != shown:
            def update_paths(latest):
                require_proposal(latest, proposal_id)["path_check"] = deepcopy(paths)

            await state_edit.edit_async(self.core, update_paths, rooms=[proposal["room_id"]])
            raise ValueError(server_text(None, "task_approval_path_changed"))
        if paths["blocked"]:
            raise ValueError(server_text(None, "task_approval_path_mismatch"))
        others = await asyncio.to_thread(other_attempts.pending, self, candidate, proposal)
        if self.core.root != source[0]:
            raise ValueError(server_text(None, wait_guard.ROOT_CHANGED))
        wait_guard.catch_up(candidate, base, self.core.state, lambda p: p["id"] == proposal_id,
                            server_text(None, "task_approval_state_changed"))
        protected = await other_attempts.checked_items(self.core, proposal, others)
        proposal["approval_note"] = approval_note
        if getattr(self.core, 'task_committing', False):
            raise RuntimeError(server_text(None, "task_wait_for_commit"))
        changes = await wait_guard.wait(self.core, candidate, proposal_id, self._resubmit_changes(candidate, proposal))
        self.core.task_manager.approve(candidate, proposal_id, selections)
        proposal["approved_at"] = core.now_iso()
        plan_progress.requested_start(proposal)
        step_return.resubmit_attempt(proposal, changes)
        return await self.launch_approved_task(candidate, proposal, agent, git_baseline, choice, proposal["executor"],
                                                others=protected, wave_selection=wave,
                                                wave_shown=[row["key"] for row in card["wave_candidates"]])

    async def _resubmit_changes(self, candidate, proposal):
        source = _previous_approval(candidate, proposal)
        if source is None:
            return None
        question = source.get("task_question") or {}
        previous = (find_request(candidate, question.get("request_id"))
                    if question.get("state") == "waiting" else None)
        return dict(source_proposal_id=source["id"],
                    question=dict(step=question.get("target_step"), questions=question.get("questions") or []) if previous else None)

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
        return {"ok": True}
