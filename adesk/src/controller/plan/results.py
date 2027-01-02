from ...plan import step_states
from ...project.rooms_state import find_room
from copy import deepcopy
from ...texts import server_text
import asyncio

from ...conversation.basics import all_messages, all_requests, all_runs, find_message, require_message
from ...plan.proposals_state import find_proposal, require_proposal
from ...git import host_commit
from ...storage.state_copy import copy_state
from ...plan import board_files as plan_board_files, files as plan_files, lifecycle as plan_lifecycle, progress as plan_progress, sources as plan_sources
from ..core import now_iso
from .completion import user_accept_pending
from .relay_switch import auto_switch_relay, review_relay_switch
from .sync import changed as plan_changed
from ..task import wait_guard
from ..task.step_executor import review_next_step
from .. import state_edit
from ...storage.chat_storage import request_for_message


def _has_execution(state, proposal):
    if proposal.get("run_id"):
        return True
    progress = proposal.get("plan_progress") or {}
    if progress and progress.get("execution") != "not_started":
        return True
    if any(r.get("proposal_id") == proposal["id"] for r in all_requests(state)):
        return True
    if any(r.get("proposal_id") == proposal["id"] for r in all_runs(state)):
        return True
    return False


def _reported_changed_paths(state, proposal):
    paths = set()
    for message in all_messages(state):
        if message.get("proposal_id") == proposal["id"]:
            paths.update((message.get("evidence") or {}).get("changed_files") or [])
    paths.discard(proposal["plan_path"])
    return paths


def _report_steps(request):
    return list(request.get("wave_steps") or [request["target_step"]])


def _all_passed(proposal):
    steps = (proposal.get("plan_progress") or {}).get("steps") or {}
    return bool(steps) and all(s["state"] in step_states.PASSED for s in steps.values())


class PlanResultsMixin:
    async def close_accepted_plan(self, message_id, *, end_plan=False, retry_cleanup=False, advance_queue=True):
        if self.core.storage_error:
            return False
        result = require_message(self.core.state, message_id).get("plan_result") or {}
        if not result:
            return False
        if end_plan:
            return await self.parts.task_execution.end_relay_plan(result["proposal_id"])
        root = self.core.root
        found = self._closable(self.core.state, message_id)
        if found is None:
            return False
        check = plan_lifecycle.close_audit(self.core.state, root, *found)
        audit = await check if retry_cleanup else await self.parts.task_execution.optional_map_audit(check)
        def close(candidate):
            found = self._closable(candidate, message_id) if self.core.root == root else None
            if found is None:
                return state_edit.SKIP
            proposal, report = found
            plan_lifecycle.close(candidate, proposal, report, now_iso(), audit)
            report["plan_result"]["controls"] = []

        closed = await state_edit.edit_async(self.core, close, rooms=[found[0]["room_id"]]) is not None
        if closed and advance_queue:
            saved = find_proposal(self.core.state, found[0]["id"])
            if saved is not None and not saved.get("plan_file"):
                await self.parts.plan_queue.advance()
        return closed

    @staticmethod
    def _closable(candidate, message_id):
        result = (find_message(candidate, message_id) or {}).get("plan_result") or {}
        if not result:
            return None
        proposal, report = plan_lifecycle.target(candidate, message_id, plan_lifecycle.result_approval(result))
        progress = proposal.get("plan_progress") or {}
        if (proposal.get("plan_lifecycle", {}).get("state") in plan_lifecycle.CLOSED
                or result.get("review") != "accepted" or report.get("process_ended") is not True
                or report.get("status") != "completed" or proposal.get("status") != "completed"
                or progress.get("execution") != "completed" or not plan_progress.at_end(proposal)
                or plan_changed(candidate, proposal)
                or not _all_passed(proposal)
                or not plan_lifecycle.ended(candidate, proposal)
                or not isinstance((report.get("evidence") or {}).get("committed_files"), list)
                or (report.get("evidence") or {}).get("commit_error")
                or [action for action in plan_lifecycle.control_actions(proposal, report)
                    if action != plan_lifecycle.RELAY_SWITCH] != ["accept"]):
            return None
        keys = list((request_for_message(candidate, report) or {}).get("wave_steps") or [progress.get("target_step")])
        if (result.get("steps") != keys
                or any(progress["steps"][key].get("review_message_id") != message_id for key in keys)):
            return None
        return proposal, report

    def accept_target(self, candidate, root, proposal_id, message_id):
        if self.core.root != root:
            return None
        proposal = find_proposal(candidate, proposal_id)
        report = find_message(candidate, message_id)
        if proposal is None or report is None:
            return None
        request = request_for_message(candidate, report)
        step = ((proposal.get("plan_progress") or {}).get("steps") or {}).get((request or {}).get("target_step"))
        if (request is None or step is None
                or (report.get("plan_result") or {}).get("review") == "accepted"
                and not (report.get("evidence") or {}).get("commit_error")
                or (proposal.get("plan_lifecycle") or {}).get("state") in plan_lifecycle.CLOSED):
            return None
        return proposal, report, request

    async def _accept_uncommitted_report(self, candidate, proposal, report, request, commit_message, summary, *, defer_queue=False):
        root = self.core.root
        ids = (proposal["id"], report["id"])
        audit = await asyncio.to_thread(plan_lifecycle.mapping_audit, candidate, root, proposal)
        committed = await self.parts.git.run_host_commit(request, proposal,
            dict(commit_message=commit_message, user_accepted=True, id=report["id"],
                 evidence={"git_warnings": (report.get("evidence") or {}).get("git_warnings", [])}))
        result = {}

        def accept(candidate):
            target = self.accept_target(candidate, root, *ids)
            if target is None:
                return state_edit.SKIP
            proposal, report, request = target
            evidence = report["evidence"] = report.get("evidence") or {}
            report["map_audit"] = audit
            evidence.pop("commit_error", None)
            evidence.update(committed)
            if evidence.get("commit_error"):
                result["error"] = evidence["commit_error"]
                return
            result["request"] = request
            plan_lifecycle.close_rejected_wait(candidate, proposal)
            self._accept_step_report(proposal, report, request, summary, commit_message=commit_message)
            if plan_progress.at_end(proposal) and _all_passed(proposal):
                plan_lifecycle.close(candidate, proposal, report, now_iso(), None)

        await state_edit.edit_async(self.core, accept, rooms=[proposal["room_id"]])
        if "error" in result:
            raise ValueError(result["error"])
        if "request" in result:
            if defer_queue:
                await self.settle_plan_file_off_loop(proposal["id"], advance_queue=False)
            else:
                await self.settle_plan_file_off_loop(proposal["id"])
            await self.parts.task_execution.handle_step_boundary(result["request"])
        return dict(ok=True)

    async def auto_switch_relay_async(self, proposal_id, message_id, approval_id):
        busy = self.plan_report_actions
        if proposal_id in busy:
            return False
        busy.add(proposal_id)
        try:
            return await auto_switch_relay(self, proposal_id, message_id, approval_id)
        finally:
            busy.discard(proposal_id)

    def review_task_report(self, message_id, approval_id, action, values=None):
        return self.core.call(self.review_task_report_async(message_id, approval_id, action, values))

    async def review_task_report_async(self, message_id, approval_id, action, values=None, *, by_user=True):
        self._assert_board_ready()
        await self.core.flush_owners_async()
        if action == "next_step":
            return await review_next_step(self.parts.task_execution, message_id, approval_id, values)
        if action == "accept":
            proposal_id = plan_lifecycle.target(self.core.state, message_id, approval_id)[0]["id"]
            locks = self.__dict__.setdefault("_plan_accept_locks", {})
            async with locks.setdefault(proposal_id, asyncio.Lock()):
                candidate = copy_state(self.core.state)
                proposal, report = plan_lifecycle.target(candidate, message_id, approval_id)
                return await self._run_report_action(candidate, proposal, report, action, values, by_user)
        candidate = copy_state(self.core.state)
        proposal, report = plan_lifecycle.target(candidate, message_id, approval_id)
        if action in ("preview_retry", "retry", "rework", "preview_relay_switch", plan_lifecycle.RELAY_SWITCH):
            return await self._run_report_action(candidate, proposal, report, action, values, by_user)
        raise ValueError(server_text(None, "plan_result_action_invalid"))

    async def _run_report_action(self, candidate, proposal, report, action, values, by_user):
        busy = self.plan_report_actions
        if proposal["id"] in busy:
            raise ValueError(server_text(None, "plan_result_busy"))
        busy.add(proposal["id"])
        try:
            if action in ("preview_relay_switch", plan_lifecycle.RELAY_SWITCH):
                return await review_relay_switch(self, candidate, proposal, report, action, values)
            plan_lifecycle.close_rejected_wait(candidate, proposal)
            if action == "accept":
                return await self.accept_report(candidate, proposal, report, by_user=by_user)
            return await self.parts.plan_steps.retry_report(candidate, proposal, report, action, values)
        finally:
            busy.discard(proposal["id"])

    async def accept_report(self, candidate, proposal, report, *, by_user=True):
        if not plan_lifecycle.ended(candidate, proposal):
            raise ValueError(server_text(None, "plan_result_current_finished_only"))
        lifecycle = proposal.get("plan_lifecycle") or {}
        if lifecycle.get("state") == "completed":
            if (lifecycle.get("accepted_message_id") != report["id"] or report.get("process_ended") is not True
                    or (report.get("plan_result") or {}).get("review") != "accepted"):
                raise ValueError(server_text(None, "plan_result_recheck_evidence"))
            record = proposal.get("plan_file") or {}
            if record.get("status") not in ("cleaned", "retained") or record.get("cleanup_commit_error"):
                await self.settle_plan_file_off_loop(proposal["id"])
            return {"ok": True}
        if self._accepted_report(proposal, report):
            return {"ok": True}
        if plan_lifecycle.run_unfinished(proposal, report):
            raise ValueError(server_text(None, "plan_result_run_not_finished"))
        controls = plan_lifecycle.control_actions(proposal, report)
        if "accept" not in controls or report.get("process_ended") is not True:
            raise ValueError(server_text(None, "plan_result_current_finished_only"))
        request = request_for_message(candidate, report)
        pending = None
        if by_user:
            pending = user_accept_pending(proposal, report, request, bool({"rework", "retry"} & set(controls))
                                          or report.get("relay_final_hold") is True)
        result = await self._accept_checked_report(candidate, proposal, report, request, defer_queue=bool(pending))
        closed = require_proposal(self.core.state, proposal["id"])
        if pending and (closed.get("plan_lifecycle") or {}).get("state") == "completed":
            self.parts.task_execution.start_user_accept_relay(pending)
        elif (closed.get("plan_lifecycle") or {}).get("state") == "completed":
            await self.parts.plan_queue.advance()
        return result

    @staticmethod
    def _accepted_report(proposal, report):
        result = report.get("plan_result") or {}
        steps = (proposal.get("plan_progress") or {}).get("steps") or {}
        return result.get("review") == "accepted" and (report.get("verification") == "user_accepted" or any(
            steps.get(key, {}).get("state") == step_states.USER_ACCEPTED and steps[key].get("review_message_id") == report["id"]
            for key in result.get("steps") or []))

    def _accept_steps(self, proposal, report, keys):
        for key in keys:
            step = proposal["plan_progress"]["steps"][key]
            stamp = dict(review_message_id=report["id"], reviewed_at=now_iso())
            if len(keys) > 1 and step["state"] in step_states.PASSED:
                step.update(stamp)
            else:
                step_states.transition(step, step_states.USER_ACCEPTED, records=self.core.store.records,
                                       note=report.get("summary", ""), **stamp)

    async def _accept_checked_report(self, candidate, proposal, report, request, *, defer_queue=False):
        evidence = report.get("evidence") or {}
        if not evidence.get("commit") and request.get("git_baseline") is not None:
            try:
                commit_message = host_commit.validate_message(report.get("commit_message"))
            except ValueError:
                commit_message = server_text(None, "plan_user_accept_commit")
            return await self._accept_uncommitted_report(candidate, proposal, report, request, commit_message,
                server_text(None, "plan_user_accept_label") + report.get("summary", ""), defer_queue=defer_queue)
        keys = _report_steps(request)
        following = deepcopy(proposal)
        self._accept_steps(following, report, keys)
        if not plan_progress.at_end(following) or not _all_passed(following):
            return await self._accept_step_without_commit(candidate, proposal, report, request)
        audit = await wait_guard.wait(self.core, candidate, proposal["id"],
                                      plan_lifecycle.close_audit(candidate, self.core.root, proposal, report))
        def close(candidate, proposal, report):
            if report["plan_result"]["review"] != "accepted":
                report["plan_result"].update(review="accepted", reviewed_at=now_iso())
            steps = proposal["plan_progress"]["steps"]
            unpassed = any(steps[key]["state"] not in step_states.PASSED for key in keys)
            if len(keys) > 1 or unpassed:
                report["plan_result"]["steps"] = keys
                if unpassed:
                    report["verification"] = "user_accepted"
                    proposal["verification"] = "user_accepted"
                self._accept_steps(proposal, report, keys)
            plan_lifecycle.close(candidate, proposal, report, now_iso(), audit)

        await self._save_acceptance(proposal, report, close)
        if defer_queue:
            await self.settle_plan_file_off_loop(proposal["id"], advance_queue=False)
        else:
            await self.settle_plan_file_off_loop(proposal["id"])
        return {"ok": True}

    def _accept_step_report(self, proposal, report, request, summary, *, commit_message=None):
        keys = _report_steps(request)
        if commit_message is None:
            self._accept_steps(proposal, report, keys)
        else:
            report["commit_message"] = commit_message
        report.update(status="completed", verification="user_accepted", summary=summary, text=summary)
        report["plan_result"].update(review="accepted", reviewed_at=now_iso(), steps=keys, controls=[])
        if commit_message is not None:
            self._accept_steps(proposal, report, keys)
        proposal["plan_progress"].update(execution="completed", report_error=None)
        proposal.update(status="completed", evidence=deepcopy(report["evidence"]), verification="user_accepted")

    async def _accept_step_without_commit(self, candidate, proposal, report, request):
        def accept(candidate, proposal, report):
            evidence = report["evidence"] = report.get("evidence") or {}
            summary = server_text(None, "plan_user_accept_label") + ("" if evidence.get("commit") else server_text(None, "plan_user_accept_no_baseline")) + report.get("summary", "")
            self._accept_step_report(proposal, report, request, summary)

        await self._save_acceptance(proposal, report, accept)
        await self.settle_plan_file_off_loop(proposal["id"])
        await self.parts.task_execution.handle_step_boundary(request)
        return dict(ok=True)

    async def _save_acceptance(self, proposal, report, change):
        def save(state):
            current, message = plan_lifecycle.target(state, report["id"], proposal["approval_id"])
            plan_lifecycle.close_rejected_wait(state, current)
            if (current.get("plan_progress") != proposal.get("plan_progress")
                    or current.get("plan_lifecycle") != proposal.get("plan_lifecycle")
                    or not plan_lifecycle.ended(state, current)):
                raise ValueError(server_text(None, "plan_result_current_finished_only"))
            change(state, current, message)

        await state_edit.edit_async(self.core, save, rooms=[proposal["room_id"]])

    def manage_plan(self, proposal_id, approval_id, action):
        return self.core.call(self._manage_plan(proposal_id, approval_id, action))

    async def _manage_plan(self, proposal_id, approval_id, action):
        self._assert_board_ready()
        await self.core.flush_owners_async()
        candidate = copy_state(self.core.state)
        proposal = find_proposal(candidate, proposal_id)
        if not proposal or not proposal.get("plan_path") or proposal.get("approval_id") != approval_id:
            raise ValueError(server_text(None, "plan_result_approval_recheck"))
        if action == "preview_discard":
            changes, change_error = None, None
            try:
                root = self.core.root
                git = await asyncio.to_thread(host_commit.project_git_status, root)
                if git["error"]:
                    raise host_commit.GitError(git["error"])
                if git["tracked"]:
                    own = _reported_changed_paths(candidate, proposal)
                    found = await asyncio.to_thread(host_commit.status_changes, root, sorted(own))
                    if found is None:
                        raise host_commit.GitError(server_text(None, "plan_result_git_changed"))
                    changes = [dict(path=path, status=status) for path, status in sorted(found.items())
                               if path in own]
            except host_commit.GitError as error:
                change_error = str(error)
            title = plan_sources.extract_proposal_title(proposal)
            return dict(ok=True, title=title,
                approval_id=approval_id, file=proposal["plan_path"],
                issues=plan_lifecycle.unresolved(candidate, proposal), ended=plan_lifecycle.ended(candidate, proposal),
                uncommitted_changes=changes, uncommitted_error=change_error)
        if action == "retry_cleanup":
            if proposal.get("plan_lifecycle", {}).get("state") not in plan_lifecycle.CLOSED and proposal["status"] != "rejected":
                report = next((m for m in reversed(all_messages(candidate))
                               if (m.get("plan_result") or {}).get("proposal_id") == proposal_id), None)
                if report is None or not await self.close_accepted_plan(report["id"], retry_cleanup=True):
                    raise ValueError(server_text(None, "plan_result_cleanup_closed_only"))
            await self.settle_plan_file_off_loop(proposal_id)
            record = require_proposal(self.core.state, proposal_id).get("plan_file") or {}
            if record.get("status") == "cleanup_error":
                raise ValueError(record["error"])
            return {"ok": True}
        if action != "discard":
            raise ValueError(server_text(None, "plan_result_close_identity_recheck"))

        def discard(candidate):
            proposal = find_proposal(candidate, proposal_id)
            if not proposal or proposal.get("approval_id") != approval_id:
                raise ValueError(server_text(None, "plan_result_approval_recheck"))
            if not plan_lifecycle.ended(candidate, proposal):
                raise ValueError(server_text(None, "plan_result_close_run_active"))
            if proposal.get("plan_lifecycle", {}).get("state") == "completed":
                raise ValueError(server_text(None, "plan_result_already_completed"))
            proposal["plan_lifecycle"] = dict(state="discarded", at=now_iso())
            proposal["status"] = "cancelled"
            plan_lifecycle.expire_held(candidate, proposal)
            question = proposal.get("task_question")
            if isinstance(question, dict) and question.get("state") == "waiting":
                question["state"] = "discarded"
                message = find_message(candidate, question.get("message_id"))
                if message is not None and isinstance(message.get("task_question"), dict):
                    message["task_question"]["state"] = "discarded"

        await state_edit.edit_async(self.core, discard, rooms=[proposal["room_id"]])
        await self.parts.chat.cancel_plan_schedules(proposal["room_id"], proposal_id)
        await self.settle_plan_file_off_loop(proposal_id)
        return {"ok": True}

    async def settle_plan_file_off_loop(self, proposal_id, *, advance_queue=True):
        rooms = [state_edit.plan_room(self.core, proposal_id)]
        job = {}
        await state_edit.edit_async(self.core, lambda state: self._plan_cleanup_job(state, proposal_id, job), rooms=rooms,
                                    needed=lambda state: self._may_clean_plan(state, proposal_id))
        if job:
            result = await asyncio.to_thread(self._run_plan_cleanup, job)
            await state_edit.edit_async(self.core, lambda state: self._save_plan_cleanup(state, job, *result), rooms=rooms)
        proposal = find_proposal(self.core.state, proposal_id) or {}
        lifecycle = proposal.get("plan_lifecycle") or {}
        if lifecycle.get("state") == "completed" and self.parts.plan_queue.cleanup_done(proposal):
            report = find_message(self.core.state, lifecycle.get("accepted_message_id")) or {}
            room = find_room(self.core.state, proposal["room_id"]) or {}
            pending = report.get("relay_pending_schedules") and report.get("verification") != "user_accepted"
            if pending or any(item.get("proposal_id") == proposal_id for item in room.get("scheduled_calls", ())):
                await self.parts.chat.trigger_plan_complete_schedules(
                    proposal["room_id"], proposal_id, report_id=report["id"] if pending else None)
        if advance_queue:
            await self.parts.plan_queue.advance()

    def _run_plan_cleanup(self, job):
        root, proposal = job["root"], job["proposal"]
        if job.get("board_only"):
            try:
                if plan_files.path_for(root, proposal).exists():
                    return dict(proposal["plan_file"], status="released", error=None), None
                plan_board_files.remove(root, proposal["plan_path"])
                return dict(proposal["plan_file"], status="cleaned", error=None), None
            except (OSError, ValueError) as exc:
                return dict(proposal["plan_file"], status="cleanup_error", error=str(exc)), None
        try:
            record = plan_files.cleanup(root, proposal, retain=job["retain"])
            if record.get("status") in ("cleaned", "retained"):
                plan_board_files.remove(root, proposal["plan_path"])
        except (OSError, ValueError) as exc:
            record = dict(proposal["plan_file"], status="cleanup_error", error=str(exc))
        if record.get("status") not in ("cleaned", "retained"):
            return record, None
        return record, self.parts.git.commit_plan_cleanup(dict(proposal, plan_file=record))

    def _save_plan_cleanup(self, candidate, job, record, error):
        from .completion import retention_notice
        if self.core.root != job["root"]:
            return state_edit.SKIP
        proposal = find_proposal(candidate, job["id"])
        if proposal is None or not proposal.get("plan_file"):
            return state_edit.SKIP
        proposal["plan_file"] = dict(proposal["plan_file"], **record)
        if error:
            proposal["plan_file"]["cleanup_commit_error"] = error
        if record["status"] == "retained":
            retention_notice(candidate, proposal, job["unfinished"])
        if proposal == find_proposal(self.core.state, job["id"]):
            return state_edit.SKIP

    def _may_clean_plan(self, state, proposal_id):
        proposal = find_proposal(state, proposal_id)
        if proposal is None:
            return True
        return bool(proposal.get("plan_file")) and (
            (proposal.get("plan_lifecycle") or {}).get("state") in plan_lifecycle.CLOSED
            or proposal.get("status") in ("rejected", "cancelled"))

    def _plan_cleanup_job(self, state, proposal_id, job):
        proposal = require_proposal(state, proposal_id)
        is_release = (
            proposal.get("status") == "rejected"
            or (proposal.get("plan_lifecycle") or {}).get("state") == "discarded"
            or (
                proposal.get("status") == "cancelled"
                and not _has_execution(state, proposal)
            )
        )
        closed = (
            proposal.get("plan_lifecycle", {}).get("state") in plan_lifecycle.CLOSED
            or is_release
        )
        if not closed:
            return state_edit.SKIP
        if not plan_lifecycle.ended(state, proposal):
            return state_edit.SKIP
        if not proposal.get("plan_file"):
            return state_edit.SKIP
        record = proposal["plan_file"]
        if record.get("status") == "released":
            return state_edit.SKIP
        if is_release:
            if ((proposal.get("plan_lifecycle") or {}).get("state") == "discarded"
                    and record.get("status") == "cleanup_error"):
                job.update(root=self.core.root, id=proposal_id, board_only=True,
                           proposal=deepcopy(proposal))
                return state_edit.SKIP
            proposal["plan_file"] = dict(record, status="released", error=None)
            return
        unfinished, shared, retain = plan_lifecycle.plan_file_keep(state, proposal)
        if record.get("status") == "retained" and not retain:
            return state_edit.SKIP
        changed = record.get("status") not in ("cleanup_pending", "cleaned") and not (retain and record.get("status") == "retained")
        if changed:
            proposal["plan_file"] = dict(record, status="cleanup_pending", error=server_text(None, "plan_result_cleanup_pending"))
        cleanup_proposal = dict(proposal, retain_plan_file=True) if unfinished or shared else proposal
        job.update(root=self.core.root, id=proposal_id, retain=retain, unfinished=unfinished,
                    proposal=deepcopy(cleanup_proposal))
        if not changed:
            return state_edit.SKIP
