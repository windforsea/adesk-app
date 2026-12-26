from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
import shutil

from ...git import worktrees
from ...project import project_map
from ...project import worktree_dependencies as dependencies
from ...storage.store import normalize_project_root
from ...storage.worktree_links import same_path
from . import worktree_merge, worktree_records

RECORDS_DIR = "worktrees"


class _RecordsCollisionError(Exception):
    pass


def _slug(text):
    return "".join(char if char.isalnum() or char in "-_." else "-" for char in text)[:60] or "worktree"


def _folder_missing(path):
    return not Path(path).is_dir() and not worktrees.is_link(Path(path))


class WorktreeCleanupMixin:
    def _records_destination(self, root, branch):
        base = worktree_merge.safe_records_base(root, RECORDS_DIR)
        if base is None:
            return None
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        stem = f"{_slug(branch)}-{stamp}"
        for index in range(1, 100):
            candidate = base / (stem if index == 1 else f"{stem}-{index}")
            if not candidate.exists() and not candidate.is_symlink():
                return str(candidate)
        return None

    def _cleanup_plan(self, link, *, busy=False):
        root = link["project_root"]
        if _folder_missing(link["worktree"]):
            return dict(path=link["worktree"], branch=link["branch"], target_branch=link["target_branch"],
                        missing=True, records=False, dependencies=[], records_destination=None,
                        blockers=["busy"] if busy else [], commit=None, scope_hash="missing")
        check = worktrees.removal_check(root, link["worktree"], link["branch"], link["target_branch"],
                                        allow_unclean=True, allow_records=True)
        records_source = worktree_merge.safe_records_source(link["worktree"])
        plan = dict(path=link["worktree"], branch=link["branch"], target_branch=link["target_branch"],
                    records=bool(records_source), dependencies=[item["name"] for item in link["dependencies"]],
                    records_destination=None, blockers=[], commit=None, unmerged=False,
                    modified_count=0, untracked_count=0, ignored_count=0, file_count=0, files=[], scope_hash=None)
        if busy:
            plan["blockers"].append("busy")
        leftover = check["status"] == "mismatch" and worktrees.is_leftover(root, link["worktree"])
        if check["status"] != "ready" and not leftover:
            plan["blockers"].append(check["status"])
            return plan
        if records_source is False:
            plan["blockers"].append("protected")
        bad_deps = worktree_merge.unsafe_dependencies(link)
        if bad_deps:
            plan["blockers"].append("dependencies")
            plan["files"] = bad_deps[:20]
        if leftover:
            plan.update(leftover=True, scope_hash="leftover")
        else:
            plan.update(worktree_merge.cleanup_scope(link, check))
        if plan["records"]:
            destination = self._records_destination(root, link["branch"])
            if destination is None:
                plan["blockers"].append("protected")
            else:
                plan["records_destination"] = destination
        return plan

    @staticmethod
    def _cleanup_matches(payload, plan):
        return (payload.get("path") == plan["path"]
                and payload.get("branch") == plan["branch"]
                and payload.get("commit") == plan["commit"]
                and payload.get("scope_hash") == plan["scope_hash"])

    def _resolve_confirmed_destination(self, link, plan, payload):
        if not plan["records"]:
            return None
        requested = payload.get("records_destination")
        candidate, error = worktree_merge.validate_records_destination(
            link["project_root"], RECORDS_DIR, requested)
        if error == "protected":
            plan["blockers"].append("protected")
            return "blocked"
        if error is not None:
            return "changed"
        plan["records_destination"] = str(candidate)
        return None

    def worktree_cleanup(self, payload):
        return self.core.call(self.cleanup(payload), timeout=self.call_timeout)

    async def cleanup(self, payload):
        link = self._link(payload)
        worktree = normalize_project_root(link["worktree"])
        if _folder_missing(link["worktree"]):
            return await self._forget_missing(link, worktree, payload)
        if link["created_by"] != "app":
            raise ValueError(self._text("worktree_cleanup_external"))
        busy = self._busy(worktree)
        plan = await asyncio.to_thread(self._cleanup_plan, link, busy=busy)
        if not plan["blockers"] and not plan.get("leftover"):
            link = await asyncio.to_thread(self._confirm_ownership, link)
            if link["created_by"] != "app":
                raise ValueError(self._text("worktree_cleanup_external"))
        if payload.get("confirm") is not True or plan["blockers"]:
            return dict(ok=True, status="preview" if not plan["blockers"] else "blocked",
                        link=self._view(link), **plan)
        if not self._cleanup_matches(payload, plan):
            return dict(ok=True, status="changed", link=self._view(link), **plan)
        dest_issue = await asyncio.to_thread(self._resolve_confirmed_destination, link, plan, payload)
        if dest_issue == "blocked":
            return dict(ok=True, status="blocked", link=self._view(link), **plan)
        if dest_issue == "changed":
            return dict(ok=True, status="changed", link=self._view(link), **plan)
        async with self._claim(worktree):
            if self.core.root and same_path(self.core.root, worktree):
                raise RuntimeError(self._text("worktree_cleanup_active"))
            self.core.discard_slot(worktree)
        moved_state = dict(moved=None)
        try:
            try:
                await asyncio.to_thread(self._clear_app_files, link, plan, moved_state)
            except _RecordsCollisionError:
                fresh_plan = await asyncio.to_thread(self._cleanup_plan, link, busy=False)
                status = "blocked" if fresh_plan["blockers"] else "changed"
                return dict(ok=True, status=status, link=self._view(self.links.get(link["id"]) or link), **fresh_plan)
            except Exception as err:
                return await self._cleanup_failed(link, plan, "protected", moved_state, str(err))
            if plan.get("leftover"):
                result = dict(status="partial")
            else:
                try:
                    result = await asyncio.to_thread(worktrees.remove_worktree, link["project_root"],
                                                     link["worktree"], link["branch"], link["target_branch"],
                                                     allow_unclean=True)
                except Exception as err:
                    return await self._cleanup_failed(link, plan, "unavailable", moved_state, str(err))
            if result["status"] not in ("removed", "partial"):
                return await self._cleanup_failed(link, plan, result["status"], moved_state)
        finally:
            self.busy_roots.discard(worktree)
        self._forget_link(link, worktree)
        return dict(ok=True, status=result["status"], path=link["worktree"], branch=link["branch"],
                    records_destination=moved_state["moved"] or plan["records_destination"])

    def _forget_link(self, link, worktree):
        self.links.remove(link["id"])
        pc = self.core.store.records.pc()
        self.core.store.records.save_pc(dict(recent_projects=[
            item for item in pc.get("recent_projects", []) if not same_path(item, worktree)]))

    async def _forget_missing(self, link, worktree, payload):
        plan = await asyncio.to_thread(self._cleanup_plan, link, busy=self._busy(worktree))
        if payload.get("confirm") is not True or plan["blockers"]:
            return dict(ok=True, status="blocked" if plan["blockers"] else "preview", link=self._view(link), **plan)
        if not self._cleanup_matches(payload, plan):
            return dict(ok=True, status="changed", link=self._view(link), **plan)
        async with self._claim(worktree):
            if self.core.root and same_path(self.core.root, worktree):
                raise RuntimeError(self._text("worktree_cleanup_active"))
        try:
            returned = not _folder_missing(link["worktree"])
            if not returned:
                self.core.discard_slot(worktree)
                self._forget_link(link, worktree)
        finally:
            self.busy_roots.discard(worktree)
        if returned:
            if link["created_by"] != "app":
                raise ValueError(self._text("worktree_cleanup_external"))
            fresh = await asyncio.to_thread(self._cleanup_plan, link)
            return dict(ok=True, status="blocked" if fresh["blockers"] else "changed", link=self._view(link), **fresh)
        return dict(ok=True, status="forgotten", path=link["worktree"], branch=link["branch"])

    async def _cleanup_failed(self, link, plan, blocker, moved_state, detail=None):
        moved, preserved = moved_state["moved"], moved_state.get("preserved")
        if moved:
            restored = await asyncio.to_thread(self._restore_records, link, dict(plan, records_destination=moved))
            if not restored:
                preserved = moved
        response = dict(ok=True, status="blocked", link=self._view(self.links.get(link["id"]) or link),
                        **dict(plan, blockers=[blocker],
                               records_destination=moved or preserved or plan["records_destination"]))
        if preserved:
            response["records_preserved"] = preserved
        if detail:
            response["detail"] = detail
        return response

    def _clear_app_files(self, link, plan, moved_state):
        if worktree_merge.unsafe_dependencies(link):
            raise ValueError("dependencies")
        removed, kept = dependencies.unlink(link["dependencies"])
        self.links.update(link["id"], dict(dependencies=kept))
        if worktree_merge.has_remaining_dependency(kept):
            raise RuntimeError("dependencies")
        if plan["records"]:
            source = worktree_merge.safe_records_source(link["worktree"])
            if not source:
                raise ValueError("records")
            destination, error = worktree_merge.validate_records_destination(
                link["project_root"], RECORDS_DIR, plan["records_destination"])
            if error == "collision":
                raise _RecordsCollisionError()
            if error is not None:
                raise ValueError("records")
            destination.parent.mkdir(parents=True, exist_ok=True)
            try:
                shutil.move(str(source), str(destination))
            except Exception:
                if destination.is_dir() and not worktree_records.undo_partial_move(destination, source):
                    moved_state["preserved"] = str(destination)
                raise
            moved_state["moved"] = str(destination)
        if worktree_merge.is_skeleton(link["worktree"]):
            (Path(link["worktree"]) / project_map.MAP_NAME).unlink()
        for folder in (Path(link["worktree"]) / "adk",):
            try:
                folder.rmdir()
            except OSError:
                pass
        return moved_state["moved"]

    @staticmethod
    def _restore_records(link, plan):
        dest = plan.get("records_destination")
        if not dest:
            return True
        source = Path(dest)
        target = Path(link["worktree"]) / "adk" / "chat"
        if source.is_dir() and Path(link["worktree"]).is_dir() and not target.exists():
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(source), str(target))
                return True
            except OSError:
                return False
        return not source.is_dir()
