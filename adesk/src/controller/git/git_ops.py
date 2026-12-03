# -*- coding: utf-8 -*-
from __future__ import annotations

import asyncio
import uuid
from copy import deepcopy
from pathlib import Path

from ...texts import server_text

from ...conversation.basics import require_message
from ...task import assertion_changes
from ... import finish_trace
from ...git import host_commit
from ...plan import lifecycle as plan_lifecycle
from ...plan.proposals_state import require_proposal
from ...storage.store_settings import is_test_enabled, state_settings
from ...task.locks_state import has_locks
from .. import state_edit

PUSH_CALL_TIMEOUT = host_commit.PUSH_TIMEOUT + 10


class GitPart:
    PART_DEPENDENCIES = ("task_execution",)

    def __init__(self, core, parts):
        self.core = core
        self.parts = parts
        self.git_roots = {}
        self.git_initializing = set()

    def commit_plan_cleanup(self, proposal):
        if not self.is_git() or not proposal.get("plan_path"):
            return None
        paths = [proposal["plan_path"]]
        try:
            snapshot = host_commit.snapshot(self.core.root)
            if snapshot is None:
                return None
            changed = [path for path in paths if path in snapshot["changes"] and not (Path(self.core.root) / path).exists()]
            if not changed:
                return None
            host_commit.commit_paths(self.core.root, changed, server_text(None, "git_plan_cleanup_title", stem=Path(proposal['plan_path']).stem))
        except (host_commit.GitError, OSError, ValueError) as exc:
            return str(exc)
        return None

    async def commit_finished_task(self, request, message_id):
        with self.core.project_context(request.get("project_root") or self.core.root):
            self.core.task_committing = True
            try:
                await self._save_task_commit(request, message_id)
            finally:
                self.core.task_committing = False

    async def _save_task_commit(self, request, message_id):
        proposal = require_proposal(self.core.state, request["proposal_id"])
        report = require_message(self.core.state, message_id)
        evidence = deepcopy(report.get("evidence") or {})
        evidence.pop("commit_error", None)
        finish_trace.mark(request["id"], "host_commit:start")
        try:
            evidence.update(await self.run_host_commit(request, proposal, report))
        except (ValueError, host_commit.GitError) as exc:
            evidence.update(commit=None, committed_files=[], commit_error=str(exc))
        finish_trace.mark(request["id"], "host_commit:end")
        candidate = deepcopy(self.core.state)
        proposal = require_proposal(candidate, request["proposal_id"])
        report = require_message(candidate, message_id)
        proposal["evidence"] = deepcopy(evidence)
        report["evidence"] = evidence
        if report.get("plan_result"):
            report["plan_result"]["controls"] = plan_lifecycle.control_actions(proposal, report)
        state_edit.put(self.core, candidate, rooms=[proposal["room_id"]])

    async def run_host_commit(self, request, proposal, report):
        from ...git import host_staging
        test_enabled = is_test_enabled(self.core.state)
        empty_assertions = dict(assertion_changes=[], assertion_changes_truncated=0, assertion_check_error=None)
        scope = self.parts.task_execution.task_scope(proposal, request)
        baseline = await asyncio.to_thread(host_commit.scoped_snapshot, self.core.root, request.get("git_baseline"), scope)
        if baseline is None:
            return dict(commit=None, committed_files=[], git_warnings=[],
                        completion_judgment=(report.get("evidence") or {}).get("completion_judgment"),
                        **(assertion_changes.collect(self.core.root, baseline, []) if test_enabled else empty_assertions))
        after = await asyncio.to_thread(self.parts.task_execution.task_snapshot, proposal, request)
        if after is None:
            raise ValueError(server_text(None, "git_post_task_status"))
        paths = await asyncio.to_thread(host_staging.staged_files, self.core.root)
        warnings = []
        if after.get("branch") != baseline.get("branch"):
            warnings.append(server_text(None, "git_branch_changed", previous=baseline.get('branch'), current=after.get('branch')))
        changed = paths
        if after.get("branch") == baseline.get("branch") and after["head"] != baseline["head"]:
            warnings.append(await asyncio.to_thread(host_commit.head_change_warning, self.core.root, baseline["head"], after["head"]))
        collected = report.get("evidence") or {}
        user_accepted = report.get("user_accepted") is True
        if not test_enabled:
            assertions = empty_assertions
        elif not user_accepted and "assertion_changes" in collected:
            assertions = {key: deepcopy(collected[key]) for key in (
                "assertion_changes", "assertion_changes_truncated", "assertion_check_error")}
        else:
            assertions = await asyncio.to_thread(assertion_changes.collect, self.core.root, baseline, changed)
        own_plan = ({proposal["plan_path"]}
                    if proposal.get("plan_path") else set())
        kept = await asyncio.to_thread(host_staging.own_lines_kept, self.core.root, paths, baseline)
        assertions["preexisting_changes"] = [dict(path=path) for path in paths
                                             if path in baseline["changes"] and path not in own_plan | kept]
        if assertions["preexisting_changes"]:
            warnings.append(server_text(None, "plan_lifecycle_preexisting",
                                        paths=", ".join(item["path"] for item in assertions["preexisting_changes"])))
        if user_accepted:
            assertions["completion_judgment_skipped"] = dict(reason="user_accepted", report_message_id=report["id"])
        elif test_enabled and "assertion_changes" not in collected:
            evidence = dict(changed_files=changed, checks=[], unverified=[], commit=None)
            judgment = await self.parts.task_execution.judge_task_completion(request, proposal,
                dict(summary=report.get("summary", server_text(None, "git_precommit_review")), id=report.get("id") or uuid.uuid4().hex),
                evidence, assertions=assertions)
            assertions["completion_judgment"] = judgment
            for key in ("completion_judgment_skipped", "preexisting_checks"):
                if key in evidence:
                    assertions[key] = deepcopy(evidence[key])
            if judgment is not None and judgment["accepted"] is not True:
                return dict(commit=None, committed_files=[], git_warnings=warnings,
                    commit_error=judgment.get("error") or server_text(None, "git_precommit_rejected"), **assertions)
        if not paths:
            return dict(commit=None, committed_files=[], git_warnings=warnings, **assertions)
        try:
            from ..task.execution import app_commit_message, valid_commit_message
            if not valid_commit_message(report.get("commit_message")):
                message = app_commit_message(proposal, request.get("target_step"), settings=state_settings(self.core.state))
            else:
                message = host_commit.validate_message(report.get("commit_message"))
            commit =await asyncio.to_thread(host_commit.commit, self.core.root, message)
        except (ValueError, host_commit.GitError) as err:
            return dict(commit=None, committed_files=[], git_warnings=warnings, commit_error=str(err), **assertions)
        return dict(commit=commit, committed_files=paths, git_warnings=warnings, **assertions)

    def get_push_status(self, fetch=False):
        return self.core.call(self._get_push_status(fetch is True), timeout=PUSH_CALL_TIMEOUT)

    async def _get_push_status(self, fetch=False):
        if not self.core.root:
            return {"ok": True, "status": None, "locked": False, "fetch_failed": False}
        status = await asyncio.to_thread(host_commit.push_status, self.core.root)
        fetch_failed = False
        if fetch and status is not None:
            try:
                await asyncio.to_thread(host_commit.fetch, self.core.root, status["remote"])
                status = await asyncio.to_thread(host_commit.push_status, self.core.root)
            except host_commit.GitError:
                fetch_failed = True
        return {"ok": True, "status": status, "locked": has_locks(self.core.state), "fetch_failed": fetch_failed}

    def push_project(self):
        return self.core.call(self._push_project(), timeout=PUSH_CALL_TIMEOUT)

    async def _push_project(self):
        if not self.core.root:
            raise ValueError(server_text(None, "git_project_required"))
        if has_locks(self.core.state):
            raise RuntimeError(server_text(None, "git_push_task_active"))
        before = await asyncio.to_thread(host_commit.push_status, self.core.root)
        if before and before["behind"] > 0:
            raise RuntimeError(server_text(None, "git_remote_ahead", behind=before['behind']))
        output = await asyncio.to_thread(host_commit.push, self.core.root)
        status = await asyncio.to_thread(host_commit.push_status, self.core.root)
        return {"ok": True, "output": output, "status": status, "locked": False, "fetch_failed": False}

    def pull_project(self):
        return self.core.call(self._pull_project(), timeout=PUSH_CALL_TIMEOUT + host_commit.GIT_TIMEOUT)

    async def _pull_project(self):
        root = self.core.root
        if not root:
            raise ValueError(server_text(None, "git_project_required"))
        if has_locks(self.core.state):
            raise RuntimeError(server_text(None, "git_pull_task_active"))
        before = await asyncio.to_thread(host_commit.push_status, root)
        if before is None or before["new_branch"]:
            raise host_commit.GitError(server_text(None, "git_pull_target_missing"))
        await asyncio.to_thread(host_commit.fetch, root, before["remote"])
        status = await asyncio.to_thread(host_commit.push_status, root)
        if root != self.core.root:
            raise RuntimeError(server_text(None, "git_pull_project_changed"))
        if has_locks(self.core.state):
            raise RuntimeError(server_text(None, "git_pull_task_active"))
        if (status is None or status["new_branch"] or
                (status["branch"], status["upstream"]) != (before["branch"], before["upstream"])):
            raise host_commit.GitError(server_text(None, "git_pull_target_changed"))
        output = await asyncio.to_thread(host_commit.pull, root)
        status = await asyncio.to_thread(host_commit.push_status, root)
        return {"ok": True, "output": output, "status": status, "locked": has_locks(self.core.state), "fetch_failed": False}

    def is_git(self):
        if self.core.root is None:
            return False
        key = str(self.core.root)
        if self.git_roots.get(key):
            return True
        if host_commit.is_repo_root(self.core.root):
            self.git_roots[key] = True
            return True
        return False
