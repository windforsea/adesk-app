
from ...texts import server_text
from ...storage.store_settings import get_settings, ui_language
import asyncio
from copy import deepcopy

from ...conversation.basics import append_message_item, find_message, find_run
from ...identity import find_agent
from ...plan import document as plan_document
from ...plan.proposals_state import all_proposals, find_proposal
from ...project.computer_project import is_computer_project
from ...project.rooms_state import find_room
from ...storage import chat_record
from ...storage.store_settings import state_revision, state_settings
from .. import state_edit
from ..core import now_iso


class PlanReviewPart:
    PART_DEPENDENCIES = ("task_execution", "plan_records")

    def __init__(self, core, parts):
        self.core = core
        self.parts = parts
        self.test_ref_jobs = {}
        self.path_check_jobs = {}
        self.path_check_errors = {}
        self.settle_jobs = set()

    def review_plan(self, proposal_id, action, values=None):
        return self.core.call(self._review_plan(proposal_id, action, values))

    def plan_target(self, state, proposal_id):
        proposal = find_proposal(state, proposal_id)
        if not proposal or proposal.get("status") != "pending":
            raise ValueError(server_text(None, "plan_review_pending_latest"))
        room = find_room(state, proposal["room_id"])
        source = find_message(state, proposal.get("source_message_id"))
        if not room or room.get("deleted_at") or source and source.get("deleted_at"):
            raise ValueError(server_text(None, "plan_review_deleted_source"))
        return proposal

    def refuse_card_selection(self, proposal_id, error):
        def refuse(state):
            proposal = next(p for p in state["proposals"] if p["id"] == proposal_id)
            proposal["updated_at"] = now_iso()
            append_message_item(state, chat_record.notice_message(
                proposal["room_id"], server_text(None, "plan_review_decision_changed", detail=error), "approval_refused",
                request_id=None, approval_refused=dict(proposal_id=proposal_id, reason="selection_mismatch")))

        state_edit.edit(self.core, refuse, rooms=[state_edit.plan_room(self.core, proposal_id)])

    async def _review_plan(self, proposal_id, action, values=None):
        self.core.assert_ready()
        self.plan_target(self.core.state, proposal_id)
        if action != "confirm_and_run":
            raise ValueError(server_text(None, "plan_review_action_invalid"))
        approval_fields = {"executor", "plan_selections", "approval_note", "other_attempts",
                           "wave_enabled", "wave_executors"}
        approval = values if isinstance(values, dict) and approval_fields.intersection(values) else {}
        if set(approval) - approval_fields:
            raise ValueError(server_text(None, "plan_review_fields_invalid"))
        if approval.get("other_attempts") not in (None, "keep", "restore"):
            raise ValueError(server_text(None, "plan_review_other_changes_action_invalid"))
        note = approval.get("approval_note", "")
        if not isinstance(note, str):
            raise ValueError(server_text(None, "plan_review_note_type"))
        selections = approval.get("plan_selections", {})
        if not isinstance(selections, dict):
            raise ValueError(server_text(None, "plan_review_selections_type"))
        return await self.parts.task_execution.approve_proposal_async(proposal_id,
            approval.get("executor") if approval else values, selections=selections, approval_note=note,
            other_choice=approval.get("other_attempts"), wave_enabled=approval.get("wave_enabled"),
            wave_executors=approval.get("wave_executors"))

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
            waiting = {p["id"] for p in all_proposals(state) if p.get("status") == "pending" and p.get("plan_path")}
            created = self.core.task_manager.create(state, payload, error_settings={"ui_language": "ko"})
            rejected = [p["id"] for p in all_proposals(state) if p["id"] in waiting and p["status"] == "rejected"]
            if rejected:
                self.core.loop.call_soon_threadsafe(self.settle_rejected, self.core.root, rejected)
            created.update(model=profile["model"], effort=profile["effort"],
                           verification="not_reported", source_message_id=message["id"], wave_enabled=True)
            created["executor_pick"] = self.parts.task_execution.pick_proposal_executor(created, state_settings(state), executor_usage or {})
            steps = deepcopy(plan_document.load(created)["steps"])
            self.parts.task_execution.review_plan_steps(created, state_settings(state), executor_usage or {}, steps, [""] * len(steps))
            root, proposal_id = self.core.root, created["id"]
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

    def settle_rejected(self, root, proposal_ids):
        if self.core.root == root:
            task = self.core.create_project_task(self._settle_rejected(root, proposal_ids), root=root)
            self.settle_jobs.add(task)
            task.add_done_callback(self.settle_jobs.discard)

    async def _settle_rejected(self, root, proposal_ids):
        for proposal_id in proposal_ids:
            proposal = find_proposal(self.core.state, proposal_id) if self.core.root == root else None
            if proposal is not None and proposal.get("status") == "rejected":
                await self.parts.plan_records.settle_plan_file_off_loop(proposal_id)

    def start_test_ref_review(self, root, proposal_id, steps):
        jobs = self.test_ref_jobs
        key = (root, proposal_id)
        jobs[key] = self.core.create_project_task(self._fill_test_ref_review(root, proposal_id, steps), root=root)

    async def _fill_test_ref_review(self, root, proposal_id, steps):
        from ...plan import referenced_tests as plan_test_refs
        try:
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
