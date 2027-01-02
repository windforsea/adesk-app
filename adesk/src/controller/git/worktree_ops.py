from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import hashlib
from pathlib import Path
import re

from ...conversation import request_states
from ...conversation.basics import all_runs
from ...git import github_reviews, review_refs, worktrees
from ...git.host_commit import (GitError, PUSH_TIMEOUT, current_branch, git_checked, is_repo_root,
                               uncommitted_count)
from ...project import worktree_dependencies as dependencies
from ...project.computer_project import is_computer_project
from ...project.rooms_state import hub_room
from ...storage.store import normalize_project_root
from ...storage.store_settings import state_settings
from ...storage.worktree_links import WorktreeLinks, same_path
from ...task import delegation_states
from ...task.locks_state import has_locks
from ...texts import server_text
from . import worktree_choice, worktree_merge
from .worktree_cleanup import WorktreeCleanupMixin

CALL_TIMEOUT = 3 * PUSH_TIMEOUT + 30
_ACTION_ID = re.compile(r"[0-9a-fA-F]{32}")


class WorktreePart(WorktreeCleanupMixin):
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

    def _notify_changed(self, project_root):
        self.core.notify_project_chats_changed(project_root)
        self.core.events.put({"type": "GIT_STATUS_CHANGED"})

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
        return bool(slot.task_committing or slot.tasks or slot.chat_followups or has_locks(state)
                    or any(delegation_states.is_entry_pending(entry) or delegation_states.is_entry_running(entry)
                           for entry in slot.chat_delegations.values())
                    or any(run.get("status") in request_states.ACTIVE for run in all_runs(state)))

    @asynccontextmanager
    async def _claim(self, root):
        async with self.core.project_write_lock(root):
            if self._busy(root):
                raise RuntimeError(self._text("worktree_merge_busy"))
            self.busy_roots.add(root)
            try:
                yield
            except BaseException:
                self.busy_roots.discard(root)
                raise

    def _confirm_ownership(self, link):
        if link["created_by"] != "app" or not Path(link["worktree"]).is_dir():
            return link
        if link["tree_token"]:
            if worktrees.read_tree_token(link["worktree"]) == link["tree_token"]:
                return link
        elif link["status"] == "linked":
            return link
        return self.links.update(link["id"], dict(created_by="external", dependencies=[]))

    def _view(self, link):
        path = Path(link["worktree"])
        return dict(id=link["id"], project_root=link["project_root"], worktree=link["worktree"],
                    branch=link["branch"], target_root=link["target_root"], target_branch=link["target_branch"],
                    created_by=link["created_by"], status=link["status"], source=link["source"],
                    room_id=link["room_id"], missing=not path.is_dir(),
                    dependencies=[item["name"] for item in link["dependencies"]])

    def _link(self, payload):
        if not isinstance(payload, dict):
            raise ValueError(self._text("worktree_link_missing"))
        link_id = payload.get("link_id")
        link = self.links.get(link_id) if isinstance(link_id, str) else None
        if link is None:
            raise ValueError(self._text("worktree_link_missing"))
        return link

    def worktree_options(self, payload):
        return self.core.call(self.options(payload), timeout=CALL_TIMEOUT)

    async def options(self, payload):
        payload = payload if isinstance(payload, dict) else {}
        root = await asyncio.to_thread(self._project_root, payload)
        kind = payload.get("kind") or "base"
        if kind == "base":
            return dict(ok=True, project_root=root, **await asyncio.to_thread(self._base_options, root))
        if kind == "remote_branches":
            items = await asyncio.to_thread(review_refs.remote_branches, root, payload.get("remote"))
            return dict(ok=True, project_root=root, remote=payload.get("remote"), items=items)
        if kind == "pulls":
            page = payload.get("page") if isinstance(payload.get("page"), int) else 1
            remote = await asyncio.to_thread(review_refs.check_remote, root, payload.get("remote"))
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
        entries = worktrees.registered(root)
        branches = worktrees.local_branches(root, entries)
        items = worktrees.list_worktrees(root, hub_paths, entries)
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
        checks = self._prepare_names(root, payload)
        return dict(source=source, commit=commit, subject=subject, **checks,
                    dependencies=dependencies.candidates(root, commit=commit))

    def _prepare_names(self, root, payload):
        branch, path = payload.get("branch"), payload.get("path")
        action_id = payload.get("action_id")
        if not action_id and isinstance(payload.get("request_id"), str):
            action_id = self.request_action_id(payload["request_id"])
        if isinstance(action_id, str):
            action_id = action_id.lower()
        made = next((link for link in self.links.for_project(root)
                     if action_id and (link["action_id"] or "").lower() == action_id), None)
        if made is not None and not path and branch == made["branch"]:
            path = made["worktree"]
        checks = worktrees.prepare_creation(root, branch, path)
        if made is not None:
            if branch == made["branch"]:
                checks["branch_problem"] = None
            if checks["path"] and same_path(checks["path"], made["worktree"]):
                checks["path_problem"] = None
        return checks

    @staticmethod
    def valid_action_id(value):
        return isinstance(value, str) and bool(_ACTION_ID.fullmatch(value))

    @staticmethod
    def request_action_id(request_id):
        return hashlib.sha256(request_id.encode("utf-8")).hexdigest()[:32]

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
        root = await asyncio.to_thread(self._project_root, payload)
        existing = next((link for link in self.links.all() if (link.get("action_id") or "").lower() == action_id), None)
        if existing is not None:
            if not same_path(existing["project_root"], root):
                raise ValueError(self._text("project_action_id_invalid"))
            if (payload.get("open_existing") is True
                    or await asyncio.to_thread(worktree_choice.same_choice, existing, payload)):
                return await self._open_room(existing, payload)
            return dict(ok=True, status="exists", link=self._view(existing), path=existing["worktree"],
                        branch=existing["branch"])
        if action_id in self.creating:
            raise RuntimeError(self._text("worktree_create_running"))
        self.creating.add(action_id)
        try:
            return await self._create(payload, action_id, root)
        finally:
            self.creating.discard(action_id)

    async def _create(self, payload, action_id, root):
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
            tree_token = await asyncio.to_thread(self._existing_token, worktree)
        else:
            branch = payload.get("branch")
            path = payload.get("path") or await asyncio.to_thread(worktrees.suggest_path, root, branch or "worktree")
            if (source["kind"] == "local"
                    and await asyncio.to_thread(current_branch, root) == source["branch"]
                    and await asyncio.to_thread(uncommitted_count, root)):
                notes.append(self._text("worktree_uncommitted_excluded"))
            before = await asyncio.to_thread(self._existing, root, path, branch)
            try:
                created = await asyncio.to_thread(worktrees.create_worktree, root, path, branch, commit)
            except GitError as err:
                after = await asyncio.to_thread(self._existing, root, path, branch)
                raise GitError(str(err) + self._leftovers(before, after)) from None
            worktree, created_by = created["path"], "app"
            tree_token = await asyncio.to_thread(worktrees.write_tree_token, worktree)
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
                room_id=None, created_by=created_by, hide_card=hide_card, status="linked",
                source=source if source["kind"] == "worktree" else dict(source, commit=commit),
                fetched_commit=commit if source["kind"] in ("remote", "github") else None,
                dependencies=linked_deps, action_id=action_id, tree_token=tree_token))
        except ValueError:
            await asyncio.to_thread(dependencies.unlink, linked_deps)
            raise
        result = await self._open_room(link, payload)
        result.update(notes=notes, dependencies=[item["name"] for item in linked_deps], skipped=skipped,
                      commit=commit)
        return result

    @staticmethod
    def _existing_token(path):
        try:
            return worktrees.read_tree_token(path)
        except (GitError, OSError):
            return None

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
        self.core.notify_project_chats_changed(link["project_root"])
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
        held = []
        try:
            for root in roots:
                async with self._claim(root):
                    held.append(root)
            result = await asyncio.to_thread(worktree_merge.execute, plan["source"], plan["target"])
        finally:
            for root in held:
                self.busy_roots.discard(root)
        self.core.events.put({"type": "GIT_STATUS_CHANGED"})
        if result["status"] in ("dirty", "in_progress", "changed"):
            result["message"] = self._text("worktree_merge_" + result["status"], path=plan["target"]["path"])
        return dict(ok=True, link=self._view(link), direction=plan["direction"], source=plan["source"],
                    target=plan["target"], **result)

    def run_blocked(self, root, *, busy=True):
        if not root:
            return None
        if busy and normalize_project_root(root) in self.busy_roots:
            return self._text("worktree_run_busy")
        links = self.links.for_worktree(root)
        if links and all(link["status"] != "linked" for link in links):
            return self._text("worktree_run_unlinked", path=links[-1]["worktree"])
        return None

    def assert_run_allowed(self, root):
        blocked = self.run_blocked(root)
        if blocked:
            raise ValueError(blocked)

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

    def call_fields(self, root, *, room=None, computer=False, include_offer=True):
        context = self.room_context(root)
        fields = {"worktree": context} if context else {}
        if include_offer:
            hub = bool((room or {}).get("hub"))
            fields["worktree_offer"] = bool(
                context is None and not computer and not hub and self.offer_allowed(root)
            )
        return fields

    def worktree_unlink(self, payload):
        return self.core.call(self.unlink(payload))

    async def unlink(self, payload):
        link = self._link(payload)
        worktree = normalize_project_root(link["worktree"])
        async with self.core.project_write_lock(worktree):
            if self._busy(worktree):
                raise RuntimeError(self._text("worktree_unlink_busy"))
            link = self.links.update(link["id"], dict(status="unlinked"))
        self._notify_changed(link["project_root"])
        return dict(ok=True, link=self._view(link))

    def worktree_relink(self, payload):
        return self.core.call(self.relink(payload), timeout=CALL_TIMEOUT)

    async def relink(self, payload):
        link = self._link(payload)
        await asyncio.to_thread(self._check_link, link)
        link = await asyncio.to_thread(self._confirm_ownership, link)
        link = self.links.update(link["id"], dict(status="linked"))
        self._notify_changed(link["project_root"])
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
                pull=dict(can_run=False, reason="unavailable"),
                push=dict(can_run=False, reason="unavailable"),
            )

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
        async with self._claim(worktree):
            pass
        try:
            link = await asyncio.to_thread(self._confirm_ownership, link)
            if link["created_by"] != "app":
                raise ValueError(self._text("worktree_reuse_external"))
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
        self._notify_changed(link["project_root"])
        return dict(ok=True, status="reused", link=self._view(link), previous_branch=result["previous_branch"],
                    dropped_dependencies=dropped)

