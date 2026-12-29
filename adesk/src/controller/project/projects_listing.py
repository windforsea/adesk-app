# -*- coding: utf-8 -*-
from __future__ import annotations

from ...conversation import request_states
from ...texts import server_text
import asyncio
from pathlib import Path
from contextlib import nullcontext
from ...storage.state_copy import copy_state

from ...conversation.basics import all_requests, all_runs
from ...git import host_commit
from ...plan.proposals_state import all_proposals
from ...project.computer_project import computer_project_root, is_computer_project
from ...project.project_lock import project_access
from ...storage.store import StoreError, normalize_project_root
from ...storage.store_settings import PROJECT_DEFAULTS, setting_value, state_settings
from ...storage.worktree_links import WorktreeLinks
from ...task.locks_state import has_locks
from ...project.room_recipient import room_toggle
from .. import state_edit
from ..shell.attention_targets import room_decisions
from .room_reap import owner_cleanup_unsettled


def _running_room_ids(state, active_tasks=()):
    return {
        run.get("room_id")
        for run in all_runs(state)
        if run.get("status") in request_states.ACTIVE or run.get("id") in active_tasks
    }


def _merge_worktree_rooms(projects, links, active_root):
    by_root = {item["project_root"]: item for item in projects}
    hidden = set()
    display_root = active_root
    for link in links:
        worktree = normalize_project_root(link["worktree"])
        owner = by_root.get(normalize_project_root(link["project_root"]))
        if owner is None:
            continue
        missing = not Path(link["worktree"]).is_dir()
        badge = dict(link_id=link["id"], branch=link["branch"], path=link["worktree"], worktree_root=worktree,
                     status=link["status"],
                     missing=missing, created_by=link["created_by"], target_branch=link["target_branch"])
        owner.setdefault("worktree_links", []).append(badge)
        item = by_root.get(worktree)
        if link["hide_card"]:
            hidden.add(worktree)
            if worktree == active_root:
                display_root = owner["project_root"]
        if item is None:
            continue
        for room in item.get("rooms", []):
            if link["hide_card"] or room["id"] == link["room_id"]:
                owner["rooms"].append(dict(room, project_root=worktree, worktree=badge))
    return [item for item in projects if item["project_root"] not in hidden], hidden, display_root


def _read_closed_listings(store, targets):
    results = {}
    for norm_root, computer in targets:
        try:
            if computer:
                Path(norm_root).mkdir(parents=True, exist_ok=True)
            if not Path(norm_root).is_dir():
                results[norm_root] = (None, ValueError(server_text(None, "project_path_missing")), False)
                continue
            path = store.state_path(norm_root)
            state = ({"settings": {}, "rooms": [], "runs": [], "requests": [], "proposals": []}
                     if computer and not path.is_file() else store.read_project_listing(norm_root))
            results[norm_root] = (state, None, True)
        except (StoreError, OSError, ValueError, TypeError, KeyError) as exc:
            results[norm_root] = (None, exc, Path(norm_root).is_dir())
    return results


class ProjectsListingMixin:
    def list_project_chats(self, refresh_git_roots=None):
        return self.core.call(self._list_project_chats(refresh_git_roots=refresh_git_roots))

    def set_project_toggle(self, project_root, key, value):
        return self.core.call(self._set_project_toggle(project_root, key, value))

    async def _set_project_toggle(self, project_root, key, value):
        if not isinstance(key, str) or key not in PROJECT_DEFAULTS:
            raise ValueError(server_text(None, "project_toggle_key_invalid"))
        if type(value) is not bool:
            raise ValueError(server_text(None, "project_toggle_bool_required"))
        if not isinstance(project_root, str) or not project_root.strip():
            raise ValueError(server_text(None, "project_path_required"))
        root = normalize_project_root(project_root)
        if is_computer_project(root, self.core.store.data_dir):
            raise ValueError(server_text(None, "project_computer_toggle"))
        if not Path(root).is_dir() or (root != self.core.root and not self.core.store.state_path(root).is_file()
                                     and not self._slot_initialized(root)):
            raise ValueError(server_text(None, "project_registered_change_only"))
        async with self.core.project_write_lock(root):
            access = nullcontext() if self.core.slot_lock(root) else project_access(self.core, root)
            with access, self.core.project_context(root):
                if not self._slot_initialized(root):
                    self.core.state = self.core.store.load_state(root, recover=False)
                await self.core.flush_owners_async()
                if self.core.storage_error:
                    raise StoreError(server_text(None, "project_change_storage_failed"))
                if setting_value(self.core.state, "deleted_at"):
                    raise ValueError(server_text(None, "project_deleted_change"))
                candidate = copy_state(self.core.state)
                candidate[key] = value
                await state_edit.put_async(self.core, candidate, project=True)
        return dict(ok=True, project_root=root, key=key, value=value)

    def recent_project_roots(self):
        roots = [r for r in self.core.store.records.pc().get("recent_projects", [])
                 if not is_computer_project(r, self.core.store.data_dir)]
        if self.core.root and not is_computer_project(self.core.root, self.core.store.data_dir) and self.core.root not in roots:
            roots.insert(0, self.core.root)
        return roots

    async def _list_project_chats(self, *, include_git=True, refresh_git_roots=None, neighbor_of=None):
        refreshed_roots = None if refresh_git_roots is None else {
            normalize_project_root(root) for root in refresh_git_roots
        }
        projects = []
        git_items = []
        computer_root = computer_project_root(self.core.store.data_dir)

        def is_open(norm_root):
            return norm_root == self.core.root or self._slot_initialized(norm_root)

        roots = [computer_root, *self.recent_project_roots()]
        closed = []
        seen_closed = set()
        for raw_root in roots:
            norm_root = normalize_project_root(raw_root)
            if norm_root not in seen_closed and not is_open(norm_root):
                seen_closed.add(norm_root)
                closed.append((norm_root, norm_root == computer_root))
        loaded = await asyncio.to_thread(_read_closed_listings, self.core.store, closed) if closed else {}
        if closed:
            roots = [computer_root, *self.recent_project_roots()]
            missing = []
            for raw_root in roots:
                norm_root = normalize_project_root(raw_root)
                if norm_root not in loaded and norm_root not in seen_closed and not is_open(norm_root):
                    seen_closed.add(norm_root)
                    missing.append((norm_root, norm_root == computer_root))
            if missing:
                loaded.update(await asyncio.to_thread(_read_closed_listings, self.core.store, missing))
                roots = [computer_root, *self.recent_project_roots()]
        for raw_root in roots:
            norm_root = normalize_project_root(raw_root)
            item = dict(project_root=norm_root, name=Path(norm_root).name or norm_root, rooms=[], error=None)
            computer = norm_root == computer_root
            if computer:
                item.update(name=server_text(None, "project_this_computer"), computer=True)
            try:
                if is_open(norm_root):
                    if computer:
                        Path(norm_root).mkdir(parents=True, exist_ok=True)
                    if not Path(norm_root).is_dir():
                        raise ValueError(server_text(None, "project_path_missing"))
                    with self.core.project_context(norm_root):
                        state = self.core.state
                        room_running = _running_room_ids(state, self.core.tasks)
                        decisions = room_decisions(
                            all_proposals(state),
                            requests=all_requests(state),
                            active_tasks=self.core.tasks,
                            relay_switching=self.core.relay_switching,
                        )
                elif norm_root in loaded:
                    state, err, exists = loaded[norm_root]
                    if err is not None:
                        item["error"] = server_text(None, "project_damaged", detail=err) if exists else str(err)
                        projects.append(item)
                        continue
                    room_running = _running_room_ids(state)
                    decisions = room_decisions(all_proposals(state), requests=all_requests(state))
                else:
                    continue
                if setting_value(state, "deleted_at"):
                    continue
                item.update({key: state.get(key, default) for key, default in PROJECT_DEFAULTS.items()})
                live_rooms = [r for r in state.get("rooms", []) if r.get("deleted_at") is None]
                item["rooms"] = [dict(id=r["id"], title=r.get("title", ""), created_at=r.get("created_at"),
                    last_message_at=r.get("last_message_at"), running=r["id"] in room_running,
                    unread=r.get("unread", 0),
                    decision=decisions.get(r["id"], ""),
                    failure_unseen=r.get("failure_unseen") is True,
                    archived=r.get("archived") is True,
                    executor_auto=room_toggle(r, state_settings(state), "executor_auto"),
                    task_session_auto_reset=room_toggle(r, state_settings(state), "task_session_auto_reset"))
                    for r in live_rooms]
                for summary, room in zip(item["rooms"], live_rooms):
                    if room.get("split_damaged") is True:
                        summary["split_damaged"] = True
                    if room.get("hub"):
                        summary["hub"] = self.parts.hub.room_badge(room)
                if include_git and (neighbor_of is None or (not computer and norm_root != neighbor_of)):
                    git_items.append(item)
            except (StoreError, OSError, ValueError, TypeError, KeyError) as exc:
                item["error"] = server_text(None, "project_damaged", detail=exc) if Path(norm_root).is_dir() else str(exc)
            projects.append(item)
        try:
            links = WorktreeLinks(self.core.store.records).all()
        except (OSError, ValueError):
            links = []
        projects, hidden, display_root = _merge_worktree_rooms(projects, links, self.core.root)
        git_items = [item for item in git_items if item["project_root"] not in hidden]
        semaphore = asyncio.Semaphore(4)

        async def fill_git(item):
            root = item["project_root"]
            try:
                status = self.project_git_statuses.get(root)
                if status is None or refreshed_roots is None or root in refreshed_roots:
                    async with semaphore:
                        previous = self.project_git_statuses.get(root)
                        status = await asyncio.to_thread(host_commit.project_git_status, root)
                        current = self.project_git_statuses.get(root)
                        if current is previous:
                            self.project_git_statuses[root] = status
                        else:
                            status = current
                item["git"] = dict(status, initializing=root in self.parts.git.git_initializing)
            except (StoreError, OSError, ValueError, TypeError, KeyError) as exc:
                item["error"] = server_text(None, "project_damaged", detail=exc) if Path(root).is_dir() else str(exc)

        await asyncio.gather(*(fill_git(item) for item in git_items))
        return dict(ok=True, projects=projects, active_project_root=self.core.root,
                    active_display_root=display_root)

    def init_project_git(self, project_root):
        return self.core.call(self._init_project_git(project_root), timeout=host_commit.GIT_TIMEOUT * 4 + 10)

    def reorder_projects(self, roots):
        return self.core.call(self._reorder_projects(roots))

    async def _reorder_projects(self, roots):
        projects = (await self._list_project_chats(include_git=False))["projects"]
        current = [p["project_root"] for p in projects if not p.get("computer")]
        if not isinstance(roots, list) or any(not isinstance(r, str) for r in roots):
            raise ValueError(server_text(None, "project_sort_paths_mismatch"))
        ordered = [r for r in roots if r != computer_project_root(self.core.store.data_dir)]
        if (len(roots) != len(set(roots)) or len(ordered) != len(current) or set(ordered) != set(current)):
            raise ValueError(server_text(None, "project_sort_paths_mismatch"))
        latest = self.core.store.records.pc().get("recent_projects", [])
        latest_set = {r for r in latest if not is_computer_project(r, self.core.store.data_dir)}
        if self.core.root and not is_computer_project(self.core.root, self.core.store.data_dir):
            latest_set.add(self.core.root)
        kept = [root for root in ordered if root in latest_set]
        hidden = [root for root in latest
                  if root not in kept and not is_computer_project(root, self.core.store.data_dir)]
        self.core.store.records.save_pc(dict(recent_projects=kept + hidden))
        return {"ok": True}

    async def _init_project_git(self, project_root):
        if is_computer_project(project_root, self.core.store.data_dir):
            raise ValueError(server_text(None, "project_computer_git_init"))
        await self.core.flush_owners_async()
        self.core.assert_ready()
        root = normalize_project_root(project_root)
        if root in self.parts.git.git_initializing:
            raise RuntimeError(server_text(None, "project_git_init_running"))
        if root == self.core.root:
            state = self.core.snapshot()
        else:
            if not self.core.store.state_path(root).is_file() and not (hasattr(self.core, 'has_slot') and self.core.has_slot(root)):
                raise ValueError(server_text(None, "project_registered_git_only"))
            state = await self._inspect_project_state(root)
        slot = self.core.slot(root, create=False) if hasattr(self.core, 'slot') else None
        if setting_value(state, "deleted_at"):
            raise ValueError(server_text(None, "project_deleted_git_init"))
        if (slot and slot.tasks) or has_locks(state) or any(r.get("status") in request_states.ACTIVE for r in all_runs(state)):
            raise RuntimeError(server_text(None, "project_git_init_run_active"))
        if (slot and slot.pending_owners) or any(
            owner_cleanup_unsettled(r.get("process_owner"))
            for r in all_requests(state)
        ):
            raise RuntimeError(server_text(None, "project_git_init_process_unconfirmed"))
        self.parts.git.git_initializing.add(root)
        try:
            status = await asyncio.to_thread(host_commit.init_project, root)
            if status["error"] or not status["repository"]:
                raise host_commit.GitError(status["error"] or server_text(None, "project_git_init_result_unknown"))
            self.project_git_statuses[root] = status.copy()
            if status["tracked"]:
                self.parts.git.git_roots[root] = True
            self.core.publish()
            return {"ok": True, "project_root": root, "git": status}
        finally:
            self.parts.git.git_initializing.discard(root)
