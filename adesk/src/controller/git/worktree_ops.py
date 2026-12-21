from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
import re
import shutil

from ...conversation import request_states
from ...conversation.basics import all_runs
from ...git import github_reviews, review_refs, worktrees
from ...git.host_commit import (GitError, PUSH_TIMEOUT, current_branch, git_checked, is_repo_root,
                               uncommitted_count)
from ...project import project_map
from ...project import worktree_dependencies as dependencies
from ...project.computer_project import is_computer_project
from ...project.rooms_state import hub_room
from ...storage.store import normalize_project_root
from ...storage.store_settings import state_settings
from ...storage.worktree_links import WorktreeLinks, same_path
from ...task.locks_state import has_locks
from ...texts import server_text
from . import worktree_merge

CALL_TIMEOUT = 3 * PUSH_TIMEOUT + 30
_ACTION_ID = re.compile(r"[0-9a-fA-F]{32}")
RECORDS_DIR = "worktrees"


class _RecordsCollisionError(Exception):
    pass


def _slug(text):
    return "".join(char if char.isalnum() or char in "-_." else "-" for char in text)[:60] or "worktree"


class WorktreePart:
    PART_DEPENDENCIES = ("projects",)
    call_timeout = CALL_TIMEOUT

    def __init__(self, core, parts):
        self.core = core
        self.parts = parts
        self.creating = set()
        self.busy_roots = set()

    @property
    def links(self):
        return WorktreeLinks(self.core.store.records)

    def _text(self, key, **values):
        return server_text(state_settings(self.core.state), key, **values)

    def _project_root(self, payload):
        raw = payload.get("project_root") if isinstance(payload, dict) else None
        root = normalize_project_root(raw or self.core.root or "")
        if not raw and not self.core.root:
            raise ValueError(self._text("git_project_required"))
        for link in self.links.all():
            if same_path(link["worktree"], root):
                root = link["project_root"]
                break
        if is_computer_project(root, self.core.store.data_dir) or not is_repo_root(root):
            raise ValueError(self._text("worktree_repo_required"))
        return root

    def _state(self, root):
        slot = self.core.slot(root, create=False)
        if slot is not None and isinstance(slot.state, dict) and slot.state:
            return slot.state
        try:
            return self.core.store.read_project_listing(root)
        except (OSError, ValueError):
            return {}

    def _hub_paths(self, root):
        room = hub_room(self._state(root))
        return [room["hub"]["worktree"]] if room else []

    def _busy(self, root):
        slot = self.core.slot(root, create=False)
        if root in self.busy_roots:
            return True
        if slot is None:
            return False
        state = slot.state if isinstance(slot.state, dict) else {}
        return bool(slot.task_committing or slot.tasks or has_locks(state)
                    or any(run.get("status") in request_states.ACTIVE for run in all_runs(state)))

    def _view(self, link):
        path = Path(link["worktree"])
        return dict(id=link["id"], project_root=link["project_root"], worktree=link["worktree"],
                    branch=link["branch"], target_root=link["target_root"], target_branch=link["target_branch"],
                    created_by=link["created_by"], status=link["status"], source=link["source"],
                    room_id=link["room_id"], missing=not path.is_dir(),
                    dependencies=[item["name"] for item in link["dependencies"]])

    def _link(self, payload):
        link_id = payload.get("link_id") if isinstance(payload, dict) else None
        link = self.links.get(link_id) if isinstance(link_id, str) else None
        if link is None:
            raise ValueError(self._text("worktree_link_missing"))
        return link

    def worktree_options(self, payload):
        return self.core.call(self.options(payload), timeout=CALL_TIMEOUT)

    async def options(self, payload):
        payload = payload if isinstance(payload, dict) else {}
        root = self._project_root(payload)
        kind = payload.get("kind") or "base"
        if kind == "base":
            return dict(ok=True, project_root=root, **await asyncio.to_thread(self._base_options, root))
        if kind == "remote_branches":
            items = await asyncio.to_thread(review_refs.remote_branches, root, payload.get("remote"))
            return dict(ok=True, project_root=root, remote=payload.get("remote"), items=items)
        if kind == "pulls":
            page = payload.get("page") if isinstance(payload.get("page"), int) else 1
            remote = review_refs.check_remote(root, payload.get("remote"))
            try:
                result = await asyncio.to_thread(github_reviews.remote_pulls, root, remote, page=page)
            except github_reviews.GithubError as err:
                return dict(ok=True, project_root=root, remote=remote, items=[], page=page, next_page=None,
                            error=str(err), error_kind=err.kind)
            return dict(ok=True, project_root=root, error=None, **result)
        if kind == "prepare":
            return dict(ok=True, project_root=root, **await asyncio.to_thread(self._prepare, root, payload))
        if kind == "dependencies":
            commit = await asyncio.to_thread(worktrees.resolve_commit, root, payload.get("commit"))
            items = await asyncio.to_thread(dependencies.candidates, root, commit=commit)
            return dict(ok=True, project_root=root, commit=commit, items=items)
        raise ValueError(self._text("worktree_option_invalid"))

    def _base_options(self, root):
        hub_paths = self._hub_paths(root)
        branches = worktrees.local_branches(root)
        items = worktrees.list_worktrees(root, hub_paths)
        links = self.links.for_project(root)
        linked = {normalize_project_root(link["worktree"]): link["id"] for link in links
                  if link["status"] == "linked"}
        for item in items:
            item["link_id"] = linked.get(normalize_project_root(item["path"]))
        names = review_refs.remotes(root)
        return dict(
            current=branches["current"], branches=branches["branches"], worktrees=items,
            remotes=[dict(name=name, github=github_reviews.remote_repo(root, name) is not None) for name in names],
            targets=[dict(path=item["path"], branch=item["branch"]) for item in items
                     if item["branch"] and item["reason"] in (None, "current")],
            links=[self._view(link) for link in links],
            uncommitted=uncommitted_count(root),
        )

    def _prepare(self, root, payload):
        source, commit = self._source(root, payload)
        subject = git_checked(root, "log", "-1", "--format=%s", commit).strip()[:120]
        if source["kind"] == "worktree":
            return dict(source=source, commit=commit, subject=subject, path=None, dependencies=[],
                        branch_problem=None, path_problem=None)
        checks = worktrees.prepare_creation(root, payload.get("branch"), payload.get("path"))
        return dict(source=source, commit=commit, subject=subject, **checks,
                    dependencies=dependencies.candidates(root, commit=commit))

    def _target(self, root, payload):
        target = payload.get("target") if isinstance(payload.get("target"), dict) else {}
        path = target.get("path") or root
        branch = target.get("branch") or current_branch(root)
        hub_paths = self._hub_paths(root)
        for item in worktrees.list_worktrees(root, hub_paths):
            if same_path(item["path"], path) and item["branch"] == branch and item["reason"] in (None, "current"):
                return str(Path(item["path"]).resolve()), branch
        raise ValueError(self._text("worktree_target_invalid", path=str(path), branch=str(branch)))

    def _source(self, root, payload):
        source = payload.get("source") if isinstance(payload.get("source"), dict) else {}
        kind = source.get("kind")
        if kind == "local":
            branch = source.get("branch") or current_branch(root)
            return dict(kind=kind, branch=branch), worktrees.branch_commit(root, branch)
        if kind == "worktree":
            entry = worktrees.linkable_worktree(root, source.get("path"), self._hub_paths(root))
            return dict(kind=kind, path=entry["path"], branch=entry["branch"]), entry["commit"]
        if kind == "remote":
            remote = review_refs.check_remote(root, source.get("remote"))
            ref = (review_refs.branch_ref(root, source["branch"]) if source.get("branch")
                   else review_refs.check_ref(root, source.get("ref")))
            return dict(kind=kind, remote=remote, ref=ref), review_refs.fetch_ref(root, remote, ref)
        if kind == "github":
            remote = review_refs.check_remote(root, source.get("remote"))
            number = source.get("number")
            ref = review_refs.pull_ref(number)
            return dict(kind=kind, remote=remote, ref=ref, number=number), review_refs.fetch_ref(root, remote, ref)
        raise ValueError(self._text("worktree_source_invalid"))

    def worktree_create(self, payload):
        return self.core.call(self.create(payload), timeout=CALL_TIMEOUT)

    async def create(self, payload):
        if not isinstance(payload, dict):
            raise ValueError(self._text("project_payload_object"))
        action_id = payload.get("action_id")
        if not isinstance(action_id, str) or not _ACTION_ID.fullmatch(action_id):
            raise ValueError(self._text("project_action_id_invalid"))
        action_id = action_id.lower()
        existing = next((link for link in self.links.all() if link.get("action_id") == action_id), None)
        if existing is not None:
            return await self._open_room(existing, payload)
        if action_id in self.creating:
            raise RuntimeError(self._text("worktree_create_running"))
        self.creating.add(action_id)
        try:
            return await self._create(payload, action_id)
        finally:
            self.creating.discard(action_id)

    async def _create(self, payload, action_id):
        root = self._project_root(payload)
        source, commit = await asyncio.to_thread(self._source, root, payload)
        expected = payload.get("commit")
        if isinstance(expected, str) and expected and expected != commit:
            return dict(ok=True, status="changed", commit=commit, source=source)
        target_root, target_branch = await asyncio.to_thread(self._target, root, payload)
        notes = []
        if source["kind"] == "worktree":
            if same_path(source["path"], target_root):
                raise ValueError(self._text("worktree_target_same"))
            worktree, branch, created_by = source["path"], source["branch"], "external"
        else:
            branch = payload.get("branch")
            path = payload.get("path") or await asyncio.to_thread(worktrees.suggest_path, root, branch or "worktree")
            if source["kind"] == "local" and source["branch"] == current_branch(root) and uncommitted_count(root):
                notes.append(self._text("worktree_uncommitted_excluded"))
            before = await asyncio.to_thread(self._existing, root, path, branch)
            try:
                created = await asyncio.to_thread(worktrees.create_worktree, root, path, branch, commit)
            except GitError as err:
                after = await asyncio.to_thread(self._existing, root, path, branch)
                raise GitError(str(err) + self._leftovers(before, after)) from None
            worktree, created_by = created["path"], "app"
        recent = self.core.store.records.pc().get("recent_projects", [])
        hide_card = created_by == "app" or not any(same_path(item, worktree) for item in recent)
        linked_deps, skipped = [], []
        wanted = payload.get("dependencies") if isinstance(payload.get("dependencies"), list) else []
        if wanted and created_by == "app":
            linked_deps, skipped = await asyncio.to_thread(dependencies.link, root, worktree,
                                                           [name for name in wanted if isinstance(name, str)])
        try:
            link = self.links.add(dict(
                repo=str(await asyncio.to_thread(worktrees.common_dir, root)), project_root=root,
                worktree=str(worktree), branch=branch, target_root=target_root, target_branch=target_branch,
                room_id=None, created_by=created_by, hide_card=hide_card, status="linked", source=source,
                fetched_commit=commit if source["kind"] in ("remote", "github") else None,
                dependencies=linked_deps, action_id=action_id))
        except ValueError:
            await asyncio.to_thread(dependencies.unlink, linked_deps)
            raise
        result = await self._open_room(link, payload)
        result.update(notes=notes, dependencies=[item["name"] for item in linked_deps], skipped=skipped,
                      commit=commit)
        return result

    @staticmethod
    def _existing(root, path, branch):
        return (worktrees.branch_exists(root, branch) and branch,
                isinstance(path, str) and "\0" not in path and Path(path).exists() and path)

    def _leftovers(self, before, after):
        left = [item for previous, item in zip(before, after) if item and not previous]
        return (" " + self._text("worktree_leftovers", items=", ".join(left))) if left else ""

    async def _open_room(self, link, payload):
        title = payload.get("title") if isinstance(payload.get("title"), str) else ""
        title = " ".join(title.split())[:120] or link["branch"]
        if not Path(link["worktree"]).is_dir():
            raise ValueError(self._text("worktree_folder_missing", path=link["worktree"]))
        opened = await self.parts.projects.open_linked_room(dict(
            project_root=link["worktree"], title=title, action_id=link["action_id"] or link["id"],
            room_id=link["room_id"]))
        if opened["room_id"] != link["room_id"]:
            link = self.links.update(link["id"], dict(room_id=opened["room_id"]))
        return dict(ok=True, status="opened", link=self._view(link), project_root=opened["project_root"],
                    room_id=opened["room_id"])

    def _check_link(self, link):
        registered = {normalize_project_root(item["path"]): item for item in worktrees.registered(link["project_root"])}
        tree = registered.get(normalize_project_root(link["worktree"]))
        target = registered.get(normalize_project_root(link["target_root"]))
        if tree is None or tree["branch"] != link["branch"] or not Path(link["worktree"]).is_dir():
            raise ValueError(self._text("worktree_link_changed", path=link["worktree"], branch=link["branch"]))
        if target is None or target["branch"] != link["target_branch"]:
            raise ValueError(self._text("worktree_link_changed", path=link["target_root"],
                                        branch=link["target_branch"]))
        return tree["head"], target["head"]

    def _merge_plan(self, link, direction):
        if direction not in ("push", "pull"):
            raise ValueError(self._text("worktree_direction_invalid"))
        return worktree_merge.preview(link, direction, *self._check_link(link))

    def worktree_merge(self, payload):
        return self.core.call(self.merge(payload), timeout=CALL_TIMEOUT)

    async def merge(self, payload):
        link = self._link(payload)
        if link["status"] != "linked":
            raise ValueError(self._text("worktree_link_unlinked"))
        plan = await asyncio.to_thread(self._merge_plan, link, payload.get("direction"))
        if payload.get("confirm") is not True:
            return dict(ok=True, status="preview", link=self._view(link), **plan)
        if (payload.get("source_commit") != plan["source"]["commit"]
                or payload.get("target_commit") != plan["target"]["commit"]):
            return dict(ok=True, status="changed", link=self._view(link), **plan)
        roots = sorted({normalize_project_root(link["worktree"]), normalize_project_root(link["target_root"])})
        if any(self._busy(root) for root in roots):
            raise RuntimeError(self._text("worktree_merge_busy"))
        held = []
        try:
            for root in roots:
                self.busy_roots.add(root)
                held.append(root)
            result = await asyncio.to_thread(worktree_merge.execute, plan["source"], plan["target"])
        finally:
            for root in held:
                self.busy_roots.discard(root)
        if result["status"] in ("dirty", "in_progress", "changed"):
            result["message"] = self._text("worktree_merge_" + result["status"], path=plan["target"]["path"])
        return dict(ok=True, link=self._view(link), direction=plan["direction"], source=plan["source"],
                    target=plan["target"], **result)

    def run_blocked(self, root):
        if not root:
            return None
        for link in self.links.for_worktree(root):
            if link["status"] != "linked":
                return self._text("worktree_run_unlinked", path=link["worktree"])
        return None

    def room_context(self, root):
        if not root:
            return None
        link = next((item for item in self.links.for_worktree(root) if item["status"] == "linked"), None)
        if link is None:
            return None
        return dict(link_id=link["id"], project_root=normalize_project_root(link["project_root"]),
                    worktree=normalize_project_root(link["worktree"]),
                    branch=link["branch"], target_root=link["target_root"], target_branch=link["target_branch"])

    def offer_allowed(self, root):
        if not root or is_computer_project(root, self.core.store.data_dir) or self.links.for_worktree(root):
            return False
        return is_repo_root(root)

    def worktree_unlink(self, payload):
        return self.core.call(self.unlink(payload))

    async def unlink(self, payload):
        link = self._link(payload)
        link = self.links.update(link["id"], dict(status="unlinked"))
        return dict(ok=True, link=self._view(link))

    def worktree_relink(self, payload):
        return self.core.call(self.relink(payload), timeout=CALL_TIMEOUT)

    async def relink(self, payload):
        link = self._link(payload)
        await asyncio.to_thread(self._check_link, link)
        link = self.links.update(link["id"], dict(status="linked"))
        return dict(ok=True, link=self._view(link))

    async def panel_status(self, root, *, clean=False):
        if not root:
            return None
        link = next((item for item in self.links.for_worktree(root) if item["status"] == "linked"), None)
        if link is None:
            return None
        roots = {normalize_project_root(link["worktree"]), normalize_project_root(link["target_root"])}
        busy = any(self._busy(item) for item in roots)
        return await asyncio.to_thread(self._panel_status_sync, link, busy, clean)

    def _panel_status_sync(self, link, busy, clean=False):
        try:
            work_head, target_head = self._check_link(link)
            return worktree_merge.panel_status(link, work_head, target_head, busy=busy, work_clean=clean)
        except (ValueError, GitError, OSError):
            return dict(
                link_id=link["id"],
                pull=dict(has_new=False, can_run=False, reason="unavailable"),
                push=dict(has_new=False, can_run=False, reason="unavailable"),
            )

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
        check = worktrees.removal_check(root, link["worktree"], link["branch"], link["target_branch"],
                                        allow_unclean=True, allow_records=True)
        records_source = worktree_merge.safe_records_source(link["worktree"])
        plan = dict(path=link["worktree"], branch=link["branch"], target_branch=link["target_branch"],
                    records=bool(records_source), dependencies=[item["name"] for item in link["dependencies"]],
                    records_destination=None, blockers=[], commit=None, unmerged=False,
                    modified_count=0, untracked_count=0, ignored_count=0, file_count=0, files=[], scope_hash=None)
        if busy:
            plan["blockers"].append("busy")
        if check["status"] != "ready":
            plan["blockers"].append(check["status"])
            return plan
        if records_source is False:
            plan["blockers"].append("protected")
        bad_deps = worktree_merge.unsafe_dependencies(link)
        if bad_deps:
            plan["blockers"].append("dependencies")
            plan["files"] = bad_deps[:20]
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
        return self.core.call(self.cleanup(payload), timeout=CALL_TIMEOUT)

    async def cleanup(self, payload):
        link = self._link(payload)
        if link["created_by"] != "app":
            raise ValueError(self._text("worktree_cleanup_external"))
        worktree = normalize_project_root(link["worktree"])
        busy = self._busy(worktree)
        plan = await asyncio.to_thread(self._cleanup_plan, link, busy=busy)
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
        if self.core.root and same_path(self.core.root, worktree):
            raise RuntimeError(self._text("worktree_cleanup_active"))
        if self._busy(worktree):
            raise RuntimeError(self._text("worktree_merge_busy"))
        self.busy_roots.add(worktree)
        moved_state = dict(moved=None)
        try:
            self.core.discard_slot(worktree)
            try:
                await asyncio.to_thread(self._clear_app_files, link, plan, moved_state)
            except _RecordsCollisionError:
                fresh_plan = await asyncio.to_thread(self._cleanup_plan, link, busy=False)
                status = "blocked" if fresh_plan["blockers"] else "changed"
                return dict(ok=True, status=status, link=self._view(self.links.get(link["id"]) or link), **fresh_plan)
            except Exception as err:
                return await self._cleanup_failed(link, plan, "protected", moved_state["moved"], str(err))
            try:
                result = await asyncio.to_thread(worktrees.remove_worktree, link["project_root"], link["worktree"],
                                                 link["branch"], link["target_branch"], allow_unclean=True)
            except Exception as err:
                return await self._cleanup_failed(link, plan, "unavailable", moved_state["moved"], str(err))
            if result["status"] != "removed":
                return await self._cleanup_failed(link, plan, result["status"], moved_state["moved"])
        finally:
            self.busy_roots.discard(worktree)
        self.links.remove(link["id"])
        pc = self.core.store.records.pc()
        self.core.store.records.save_pc(dict(recent_projects=[
            item for item in pc.get("recent_projects", []) if not same_path(item, worktree)]))
        return dict(ok=True, status="removed", path=link["worktree"], branch=link["branch"],
                    records_destination=moved_state["moved"] or plan["records_destination"])

    async def _cleanup_failed(self, link, plan, blocker, moved, detail=None):
        preserved = None
        if moved:
            restored = await asyncio.to_thread(self._restore_records, link, dict(plan, records_destination=moved))
            if not restored:
                preserved = moved
        response = dict(ok=True, status="blocked", link=self._view(self.links.get(link["id"]) or link),
                        **dict(plan, blockers=[blocker], records_destination=moved or plan["records_destination"]))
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
            shutil.move(str(source), str(destination))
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

    def worktree_reuse(self, payload):
        return self.core.call(self.reuse(payload), timeout=CALL_TIMEOUT)

    async def reuse(self, payload):
        link = self._link(payload)
        if link["created_by"] != "app" or link["status"] != "linked":
            raise ValueError(self._text("worktree_reuse_external"))
        worktree = normalize_project_root(link["worktree"])
        if self._busy(worktree):
            raise RuntimeError(self._text("worktree_merge_busy"))
        root = link["project_root"]
        source, commit = await asyncio.to_thread(self._source, root, payload)
        if source["kind"] == "worktree":
            raise ValueError(self._text("worktree_source_invalid"))
        expected = payload.get("commit")
        if isinstance(expected, str) and expected and expected != commit:
            return dict(ok=True, status="changed", commit=commit, source=source, link=self._view(link))
        self.busy_roots.add(worktree)
        try:
            result = await asyncio.to_thread(worktrees.reuse_worktree, root, link["worktree"], link["branch"],
                                             link["target_branch"], payload.get("branch"), commit)
        finally:
            self.busy_roots.discard(worktree)
        if result["status"] != "reused":
            key = "worktree_reuse_" + ("unmerged" if result["status"] == "unmerged" else "blocked")
            return dict(ok=True, status=result["status"], message=self._text(key, path=link["worktree"]),
                        link=self._view(link))
        dropped = []
        kept = []
        for item in link["dependencies"]:
            if await asyncio.to_thread(dependencies.compare_folders, root, link["worktree"], item["name"]) is None:
                kept.append(item)
            else:
                removed, _ = await asyncio.to_thread(dependencies.unlink, [item])
                dropped.extend(entry["name"] for entry in removed)
                if not removed:
                    kept.append(item)
        link = self.links.update(link["id"], dict(branch=result["branch"], source=source, dependencies=kept,
                                                  fetched_commit=commit if source["kind"] in ("remote", "github")
                                                  else None))
        return dict(ok=True, status="reused", link=self._view(link), previous_branch=result["previous_branch"],
                    dropped_dependencies=dropped)

