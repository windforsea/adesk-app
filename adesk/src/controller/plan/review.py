
from ...texts import server_text
from ...storage.store_settings import get_settings, is_test_enabled, ui_language
import asyncio
from copy import deepcopy
from datetime import datetime
import os

from ...conversation.basics import append_message_item, find_run
from ...identity import CLI_NAMES, find_agent
from ...plan import document as plan_document, plan_queue, resume as plan_resume, sources as plan_sources
from ...plan.proposals_state import all_proposals, find_proposal
from ...project.computer_project import is_computer_project
from ...project.room_recipient import card_profile, default_recipient, room_toggle
from ...project.rooms_state import active_room_id, find_room
from ...storage import chat_record
from ...storage.store import normalize_project_root
from ...storage.store_settings import state_revision, state_settings
from .. import state_edit
from ..core import now_iso

_APPROVAL_FIELDS = {"executor", "plan_selections", "approval_note",
                    "wave_enabled", "wave_executors", "wave_step_keys"}


def _valid_profile(model, effort):
    return (isinstance(model, str) and bool(model.strip()) and model != "default"
            and isinstance(effort, str) and bool(effort.strip()) and effort != "default")


def _room_relay_profile(room, settings):
    agents = settings.get("agents", [])
    recipient = room.get("recipient") or default_recipient(settings) or {}
    target = recipient.get("target")
    agent = find_agent(agents, target) if target else None
    if agent and agent.get("installed") and agent.get("task_enabled"):
        card = recipient.get("card")
        if card:
            try:
                profile = card_profile(agent, card)
            except ValueError:
                profile = None
            if profile and _valid_profile(profile.get("model"), profile.get("effort")):
                return agent["identity"], profile["model"], profile["effort"]
        room_profile = (room.get("agent_profiles") or {}).get(target) or {}
        if _valid_profile(room_profile.get("model"), room_profile.get("effort")):
            return agent["identity"], room_profile["model"], room_profile["effort"]
        if _valid_profile(agent.get("model"), agent.get("effort")):
            return agent["identity"], agent["model"], agent["effort"]
    fallback = next((item for item in agents if item.get("installed") and item.get("task_enabled")
                     and _valid_profile(item.get("model"), item.get("effort"))), None)
    if fallback is None:
        raise ValueError(server_text(settings, "task_project_executor_unavailable"))
    return fallback["identity"], fallback["model"], fallback["effort"]


def _undecided_required_decisions(document):
    return any(
        decision.get("required") is True and decision.get("selected") is None and not decision.get("user")
        for decision in document.get("decisions", [])
    )


def _agent_for_cli(settings, cli):
    return next((agent for agent in settings.get("agents", [])
                 if agent.get("installed") and agent.get("task_enabled") and CLI_NAMES.get(agent.get("name")) == cli),
                None)


class PlanReviewPart:
    PART_DEPENDENCIES = ("plan_queue", "task_execution", "plan_records")

    def __init__(self, core, parts):
        self.core = core
        self.parts = parts
        self.test_ref_jobs = {}
        self.path_check_jobs = {}
        self.path_check_errors = {}

    def review_plan(self, proposal_id, action, values=None):
        return self.core.call(self._review_plan(proposal_id, action, values))

    def plan_viewer_action(self, plan_path, action):
        return self.core.call(self._plan_viewer_action(plan_path, action))

    def plan_target(self, state, proposal_id):
        proposal = find_proposal(state, proposal_id)
        if not proposal or proposal.get("status") != "pending":
            raise ValueError(server_text(None, "plan_review_pending_latest"))
        room = find_room(state, proposal["room_id"])
        if not room or room.get("deleted_at"):
            raise ValueError(server_text(None, "plan_review_deleted_source"))
        return proposal

    async def refuse_card_selection(self, proposal_id, error):
        def refuse(state):
            proposal = next(p for p in state["proposals"] if p["id"] == proposal_id)
            proposal["updated_at"] = now_iso()
            append_message_item(state, chat_record.notice_message(
                proposal["room_id"], server_text(None, "plan_review_decision_changed", detail=error), "approval_refused",
                request_id=None, approval_refused=dict(proposal_id=proposal_id, reason="selection_mismatch")))

        await state_edit.edit_async(self.core, refuse, rooms=[state_edit.plan_room(self.core, proposal_id)])

    def _parse_approval_values(self, values, *, allow_empty_executor=False):
        approval = values if isinstance(values, dict) and _APPROVAL_FIELDS.intersection(values) else {}
        if set(approval) - _APPROVAL_FIELDS:
            raise ValueError(server_text(None, "plan_review_fields_invalid"))
        note = approval.get("approval_note", "")
        if not isinstance(note, str):
            raise ValueError(server_text(None, "plan_review_note_type"))
        selections = approval.get("plan_selections", {})
        if not isinstance(selections, dict):
            raise ValueError(server_text(None, "plan_review_selections_type"))
        if approval:
            executor = approval.get("executor")
        elif allow_empty_executor and values in (None, {}):
            executor = None
        else:
            executor = values
        return approval, executor, selections, note

    async def _enqueue_proposal(self, proposal_id, approval_input, *, document, data, allow_empty_target=False):
        title = ((document or {}).get("title") or "").strip()
        outcome = {}
        undo = None

        def apply(candidate):
            nonlocal undo
            proposal = self.plan_target(candidate, proposal_id)
            room = find_room(candidate, proposal["room_id"])
            settings = get_settings(candidate)
            if room and room.get("hub"):
                raise ValueError(server_text(settings, "plan_queue_hub_unsupported"))
            if allow_empty_target and not plan_queue.is_queued(proposal) and not plan_queue.has_wait_target(
                candidate, exclude_id=proposal_id
            ):
                outcome["queued"] = False
                return state_edit.SKIP
            target, position = plan_queue.enqueue(candidate, proposal_id, approval_input)
            saved = target["queue"]["approval_input"]
            saved["plan_selections"], undo = plan_document.reserve_selections(
                target, document, data, saved["plan_selections"]
            )
            display_title = title or target.get("plan_path") or proposal_id
            append_message_item(candidate, chat_record.notice_message(
                target["room_id"],
                server_text(settings, "plan_queue_enqueued", position=position, title=display_title),
                "plan_queue",
            ))
            outcome.update(queued=True, position=position, queue=deepcopy(target["queue"]))

        try:
            await state_edit.edit_async(
                self.core, apply, rooms=[state_edit.plan_room(self.core, proposal_id)], project=True
            )
        except Exception:
            if undo:
                undo()
            raise
        if outcome.get("queued"):
            await self.parts.plan_queue.advance()
        return outcome

    async def _cancel_queue(self, proposal_id):
        cancelled = []

        def apply(candidate):
            _, changed = plan_queue.cancel(candidate, proposal_id)
            if changed:
                cancelled.append(proposal_id)

        await state_edit.edit_async(
            self.core, apply, rooms=[state_edit.plan_room(self.core, proposal_id)], project=True
        )
        if cancelled:
            await self.parts.plan_queue.advance()
        return {"ok": True, "proposal_id": proposal_id}

    async def _review_plan(self, proposal_id, action, values=None):
        self.core.assert_ready()
        proposal = self.plan_target(self.core.state, proposal_id)
        if action == "cancel_queue":
            return await self._cancel_queue(proposal_id)
        if action == "enqueue":
            settings = state_settings(self.core.state)
            room = find_room(self.core.state, proposal["room_id"])
            if room and room.get("hub"):
                raise ValueError(server_text(settings, "plan_queue_hub_unsupported"))
            approval, executor, selections, note = self._parse_approval_values(values, allow_empty_executor=True)
            document, data = plan_document.read(proposal["project_root"], proposal["plan_path"])
            try:
                plan_document.validate_selections(document, selections, settings=settings)
            except plan_document.SelectionMismatch as error:
                await self.refuse_card_selection(proposal_id, error)
                raise
            validated_keys = self.parts.task_execution.validate_approval_input(
                settings,
                executor=executor,
                wave_enabled=approval.get("wave_enabled"),
                wave_executors=approval.get("wave_executors"),
                wave_step_keys=approval.get("wave_step_keys"),
            )
            approval_input = {
                "executor": deepcopy(executor),
                "plan_selections": deepcopy(selections),
                "approval_note": note,
            }
            if approval.get("wave_enabled") is not None:
                approval_input["wave_enabled"] = approval["wave_enabled"]
            if approval.get("wave_executors") is not None:
                approval_input["wave_executors"] = deepcopy(approval["wave_executors"])
            if validated_keys is not None:
                approval_input["wave_step_keys"] = validated_keys
            outcome = await self._enqueue_proposal(proposal_id, approval_input, document=document, data=data)
            return {"ok": True, "proposal_id": proposal_id, **outcome}
        if action != "confirm_and_run":
            raise ValueError(server_text(None, "plan_review_action_invalid"))
        approval, executor, selections, note = self._parse_approval_values(values)
        return await self.parts.task_execution.approve_proposal_async(proposal_id,
            executor, selections=selections, approval_note=note,
            wave_enabled=approval.get("wave_enabled"), wave_executors=approval.get("wave_executors"),
            wave_step_keys=approval.get("wave_step_keys"))

    async def _pick_viewer_relay(self, room, settings, rel, fallback):
        if room_toggle(room, settings, "executor_auto") is not True:
            return fallback
        try:
            usage = await self.parts.task_execution.read_executor_usage(settings)
        except Exception:
            usage = {}
        active = plan_queue.active_plan(self.core.state)
        exhausted = (
            plan_resume.exhausted_executors(self.core.state, active, now=datetime.fromisoformat(now_iso()))
            if active is not None else []
        )
        pick = self.parts.task_execution.pick_proposal_executor(
            dict(agent_id=fallback[0], model=fallback[1], effort=fallback[2],
                 difficulty="expert", project_root=self.core.root, plan_path=rel),
            settings, usage, exhausted=exhausted,
        )
        first = pick.get("first") if pick.get("chosen") == "first" and isinstance(pick.get("first"), dict) else None
        if not first:
            return fallback
        agent = _agent_for_cli(settings, first.get("cli"))
        if agent is None or not _valid_profile(first.get("model"), first.get("effort")):
            return fallback
        return agent["identity"], first["model"], first["effort"]

    async def _plan_viewer_action(self, plan_path, action):
        self.core.assert_ready()
        settings = get_settings(self.core.state)
        if action not in ("start", "enqueue"):
            raise ValueError(server_text(settings, "plan_review_action_invalid"))
        if is_computer_project(self.core.root, self.core.store.data_dir):
            raise ValueError(server_text(settings, "plan_proposal_chat_only"))
        room_id = active_room_id(self.core.state)
        room = find_room(self.core.state, room_id)
        if not room or room.get("deleted_at"):
            raise ValueError(server_text(settings, "plan_room_unavailable"))
        if room.get("hub"):
            raise ValueError(server_text(settings, "plan_queue_hub_unsupported"))
        path = plan_sources.validate_plan_path(self.core.root, plan_path, settings=settings)
        rel = path.relative_to(path.parents[2]).as_posix()
        document, data = plan_document.read(self.core.root, rel)
        root = normalize_project_root(self.core.root)
        norm_rel = os.path.normcase(rel)
        existing = None
        for item in all_proposals(self.core.state):
            if (not item.get("plan_path") or os.path.normcase(item["plan_path"]) != norm_rel
                    or normalize_project_root(item.get("project_root", "")) != root):
                continue
            if plan_queue.is_open_plan(item) or (item.get("plan_lifecycle") or {}).get("state") == "completed":
                raise ValueError(server_text(settings, "plan_queue_already_active"))
            if item.get("status") == "pending":
                existing = item
        if existing is not None:
            proposal_id, created_new = existing["id"], False
            if action == "enqueue" and plan_queue.is_queued(existing):
                return {"ok": True, "proposal_id": proposal_id, "created": False,
                        "queued": True, "reused": True, "queue": deepcopy(existing["queue"])}
        else:
            current_settings = state_settings(self.core.state)
            fallback = _room_relay_profile(room, current_settings)
            agent_id, model, effort = await self._pick_viewer_relay(room, current_settings, rel, fallback)
            created = await self.parts.task_execution.create_proposal_async(
                dict(room_id=room_id, agent_id=agent_id, project_root=self.core.root, plan_path=rel),
                relay_profile=dict(model=model, effort=effort),
            )
            proposal_id, created_new = created["proposal_id"], True
        if action == "start":
            return {"ok": True, "proposal_id": proposal_id, "created": created_new, "queued": False}
        fresh_room = find_room(self.core.state, room_id) or room
        auto = room_toggle(fresh_room, state_settings(self.core.state), "executor_auto") is True
        needs_decision = _undecided_required_decisions(document)
        if needs_decision or not plan_queue.has_wait_target(self.core.state, exclude_id=proposal_id):
            return {"ok": True, "proposal_id": proposal_id, "created": created_new,
                    "queued": False, "needs_decision": needs_decision}
        approval_input = {
            "executor": "first" if auto else "direct",
            "plan_selections": {},
            "approval_note": (existing or {}).get("approval_note") or "",
        }
        outcome = await self._enqueue_proposal(
            proposal_id, approval_input, document=document, data=data, allow_empty_target=True
        )
        result = {"ok": True, "proposal_id": proposal_id, "created": created_new, **outcome}
        if not outcome.get("queued"):
            result["needs_decision"] = False
        return result

    def apply_message_effects(self, state, message, executor_usage=None):
        relative = message.get("submitted_plan")
        if not relative or message.get("processing_errors"):
            return
        run = find_run(state, message.get("run_id"))
        if not run or run["kind"] != "mention":
            return
        if any(p.get("source_message_id") == message["id"] for p in all_proposals(state)):
            return
        settings = get_settings(state)
        try:
            if is_computer_project(self.core.root, self.core.store.data_dir):
                raise ValueError(server_text({"ui_language": "ko"}, "plan_proposal_chat_only"))
            agent = find_agent(state_settings(state)["agents"], message["sender"])
            profile = run.get("agent_profiles", {}).get(message["sender"], agent or {})
            if any(not isinstance(profile.get(k), str) or not profile[k].strip() or profile[k] == "default"
                   for k in ("model", "effort")):
                raise ValueError(server_text({"ui_language": "ko"}, "plan_proposal_model_effort_required"))
            payload = dict(room_id=message["room_id"], agent_id=message["sender"], project_root=self.core.root,
                           plan_path=relative)
            if message.get("resubmit_options"):
                payload["resubmit_options"] = deepcopy(message["resubmit_options"])
            created = self.core.task_manager.create(state, payload, error_settings={"ui_language": "ko"})
            created.update(model=profile["model"], effort=profile["effort"],
                           verification="not_reported", source_message_id=message["id"], wave_enabled=True)
            created["executor_pick"] = self.parts.task_execution.pick_proposal_executor(created, state_settings(state), executor_usage or {})
            steps = deepcopy(plan_document.load(created)["steps"])
            self.parts.task_execution.review_plan_steps(created, state_settings(state), executor_usage or {}, steps, [""] * len(steps))
            root, proposal_id = self.core.root, created["id"]
            if is_test_enabled(state):
                self.core.loop.call_soon_threadsafe(self.start_test_ref_review, root, proposal_id, steps)
        except (OSError, ValueError, TypeError, KeyError) as err:
            message.setdefault("processing_errors", []).append(str(err))
            message_id, created_at = chat_record.new_stamp()
            detail = str(err)
            if ui_language(settings) != "ko":
                detail = server_text(settings, "plan_proposal_review_format_hint")
                message["processing_error_display"] = [detail]
            append_message_item(state, dict(id=message_id, room_id=message["room_id"], sender="ADesk",
                request_id=None, text=server_text(settings, "plan_proposal_rejected", path=relative, detail=detail),
                status="completed", created_at=created_at))

    def start_test_ref_review(self, root, proposal_id, steps):
        jobs = self.test_ref_jobs
        key = (root, proposal_id)
        jobs[key] = self.core.create_project_task(self._fill_test_ref_review(root, proposal_id, steps), root=root)

    async def _fill_test_ref_review(self, root, proposal_id, steps):
        from ...plan import referenced_tests as plan_test_refs
        try:
            async with self.core.project_save_lock(root):
                pass
            warnings = await asyncio.to_thread(plan_test_refs.step_warnings, root, steps)
            proposal = find_proposal(self.core.state, proposal_id)
            if proposal is None or proposal.get("status") != "pending":
                return
            reviews = proposal.get("plan_step_reviews", [])
            if ([r["key"] for r in reviews] != [s["key"] for s in steps]
                    or plan_document.load(proposal)["steps"] != steps):
                return
            for review, warning in zip(reviews, warnings):
                if warning and warning not in review["warnings"]:
                    review["warnings"].append(warning)
            self.core.publish()
        except Exception as err:
            self.core.store.records.error("test_ref_review", f"테스트 참조 검색 실패: {err}", project_root=root)
        finally:
            self.test_ref_jobs.pop((root, proposal_id), None)

    def cancel_review_jobs(self):
        jobs = [
            task for pending in (self.path_check_jobs, self.test_ref_jobs)
            for task in pending.values() if task is not None
        ]
        for task in jobs:
            task.cancel()
        return jobs

    def path_check_error(self, root, proposal_id):
        return self.path_check_errors.get((root, proposal_id))

    def schedule_path_check(self, proposal_id):
        loop = getattr(self.core, 'loop', None)
        jobs = self.path_check_jobs
        key = (self.core.root, proposal_id)
        if loop is None or loop.is_closed() or getattr(self.core, 'closed', False) or key in jobs:
            return
        jobs[key] = None
        loop.call_soon_threadsafe(self._start_path_check, key)

    def _start_path_check(self, key):
        self.path_check_jobs[key] = asyncio.create_task(self._fill_path_check(*key))

    def _unchecked_pending(self, proposal_id):
        proposal = find_proposal(self.core.state, proposal_id)
        if proposal is None or proposal.get("status") != "pending" or "path_check" in proposal:
            return None
        return proposal

    async def _fill_path_check(self, root, proposal_id):
        try:
            current = self._unchecked_pending(proposal_id) if self.core.is_active_slot(root) else None
            while True:
                if current is None:
                    return
                source = deepcopy(current)
                try:
                    review, error = await asyncio.to_thread(
                        self.parts.task_execution.review_approval_paths, source), None
                except (OSError, ValueError) as exc:
                    review, error = None, str(exc)
                current = self._unchecked_pending(proposal_id) if self.core.is_active_slot(root) else None
                if current == source:
                    break
            if error is None:
                wave = self.parts.task_execution.wave_card(self.core.state, current, review["baseline"])
                current.update(path_check=review["path_check"], wave_candidates=wave)
                self.path_check_errors.pop((root, proposal_id), None)
            else:
                self.path_check_errors[(root, proposal_id)] = (state_revision(self.core.state), error)
            self.core.publish()
        finally:
            self.path_check_jobs.pop((root, proposal_id), None)
