from ...texts import server_text
import asyncio
from pathlib import Path

from ...conversation.basics import all_messages
from ...git import host_commit
from ...plan import board_files as plan_board_files, lifecycle as plan_lifecycle, sources as plan_sources
from ...plan.proposals_state import all_proposals, find_proposal, require_proposal
from ...project.rooms_state import active_room_id
from ...storage.room_state_files import plan_summaries
from ...storage.store_settings import setting_value
from .. import state_edit
from ..core import now_iso


def _inspect_plan_file(root, relative, folder_names):
    path = plan_sources.validate_plan_path(root, relative, folder_names=folder_names)
    info = path.stat()
    if info.st_size <= 262144:
        with path.open("rb"):
            pass
    return info.st_mtime_ns, info.st_size


def _inspect_plan_files(root, relatives):
    results = []
    try:
        folder_names = {entry.name for entry in (Path(root) / "adk" / "plans").iterdir()}
    except OSError as exc:
        return [(None, None, str(exc)) for _ in relatives]
    for relative in relatives:
        try:
            mtime_ns, size = _inspect_plan_file(root, relative, folder_names)
            results.append((mtime_ns, size, None))
        except (OSError, ValueError) as exc:
            results.append((None, None, str(exc)))
    return results


def _owner_ids(state):
    owners = {}
    for summary in sorted(plan_summaries(state), key=lambda p: (p.get("created_at", ""), p["id"]), reverse=True):
        owners.setdefault(summary.get("plan_path"), summary["id"])
    return owners


def _file_owner(state, relative, owner_ids, proposals):
    if relative not in owner_ids:
        return None
    owner_id = owner_ids[relative]
    return proposals.get(owner_id) or require_proposal(state, owner_id)


class PlanCatalogMixin:
    def plan_file_owner(self, relative):
        return _file_owner(self.core.state, relative, _owner_ids(self.core.state), {})

    def plan_file_retain(self, relative, proposal):
        default = setting_value(self.core.state, "retain_plan_files", False)
        return (proposal.get("retain_plan_file", default) if proposal else
                self.core.state.get("plan_file_retention", {}).get(relative, default))

    def _plan_file_delete_allowed(self, proposal):
        return plan_lifecycle.ended(self.core.state, proposal)

    def _plan_file_target(self, source, allow_other_room=False):
        result = plan_sources.read_source(self.core.root, self.core.state, source, limit=1)
        relative = result["source"]["path"]
        plan_sources.validate_plan_path(self.core.root, relative)
        if relative.endswith(".board.md"):
            raise ValueError(server_text(None, "plan_catalog_board_managed"))
        proposal = self.plan_file_owner(relative)
        if not allow_other_room and proposal and proposal.get("room_id") != active_room_id(self.core.state):
            raise ValueError(server_text(None, "plan_catalog_room_file_change"))
        return relative, proposal

    @staticmethod
    def _plan_file_scope(proposal):
        return dict(rooms=[proposal["room_id"]]) if proposal else dict(project=True)

    def set_plan_file_policy(self, retain, source):
        return self.core.call(self._set_plan_file_policy(retain, source))

    async def _set_plan_file_policy(self, retain, source):
        self._assert_board_ready()
        if type(retain) is not bool:
            raise ValueError(server_text(None, "plan_catalog_retention_bool"))
        async with self.core.project_save_lock():
            relative, proposal = self._plan_file_target(source)

            def update(candidate):
                if proposal:
                    require_proposal(candidate, proposal["id"])["retain_plan_file"] = retain
                else:
                    candidate.setdefault("plan_file_retention", {})[relative] = retain

            await state_edit.edit_async(self.core, update, **self._plan_file_scope(proposal))
        return dict(ok=True, retain=retain)

    def delete_plan_file(self, relative):
        return self.core.call(self._delete_plan_file(relative))

    async def _delete_plan_file(self, relative):
        root = self.core.root
        self._assert_board_ready()
        async with self.core.project_save_lock(root):
            relative, had_proposal = await self._delete_locked(relative)
        if had_proposal:
            await self.parts.plan_queue.advance(root)
        return dict(ok=True, path=relative)

    async def _delete_locked(self, relative):
        relative, proposal = self._plan_file_target(dict(kind="file", path=relative), allow_other_room=True)
        if self.plan_file_retain(relative, proposal):
            raise ValueError(server_text(None, "plan_catalog_disable_retention"))
        if proposal and not self._plan_file_delete_allowed(proposal):
            raise ValueError(server_text(None, "plan_catalog_delete_running"))
        plan_sources.validate_plan_path(self.core.root, relative)
        if proposal:
            plan_board_files.board_path(self.core.root, relative)

        async def record(status, error=None, *, deleted=False, commit_error=None):
            def update(candidate):
                if not proposal:
                    candidate.setdefault("plan_file_retention", {}).pop(relative, None)
                    return
                target = require_proposal(candidate, proposal["id"])
                target["plan_file"] = dict(target.get("plan_file") or {}, status=status, error=error)
                if commit_error:
                    target["plan_file"]["cleanup_commit_error"] = commit_error
                if deleted and target.get("plan_lifecycle", {}).get("state") not in plan_lifecycle.CLOSED:
                    target["plan_lifecycle"] = dict(state="discarded", at=now_iso())
                    if target.get("status") == "pending":
                        target["status"] = "cancelled"
                    plan_lifecycle.expire_held(candidate, target)

            await state_edit.edit_async(self.core, update, **self._plan_file_scope(proposal))

        if proposal:
            await record("cleanup_pending", server_text(None, "plan_catalog_delete_pending"))
        try:
            _, latest = self._plan_file_target(dict(kind="file", path=relative), allow_other_room=True)
            if self.plan_file_retain(relative, latest) or (latest and not self._plan_file_delete_allowed(latest)):
                raise ValueError(server_text(None, "plan_catalog_delete_state_changed"))
            plan_sources.validate_plan_path(self.core.root, relative).unlink()
        except (OSError, ValueError) as exc:
            if proposal:
                await record("cleanup_error", str(exc))
            raise
        board_error = commit_error = None
        if proposal:
            try:
                plan_board_files.remove(self.core.root, relative)
            except (OSError, ValueError) as exc:
                board_error = str(exc)
            reports = (message.get("evidence") or {} for message in all_messages(self.core.state)
                       if message.get("proposal_id") == proposal["id"])
            if any(isinstance(files, list) and relative in files
                   for files in (report.get("committed_files") for report in reports)):
                commit_error = await asyncio.to_thread(self.parts.git.commit_plan_cleanup, proposal)
        await record("cleanup_error" if board_error is not None else "cleaned", board_error,
                     deleted=True, commit_error=commit_error)
        if proposal:
            await self.parts.chat.cancel_plan_schedules(proposal["room_id"], proposal["id"])
        return relative, proposal is not None

    @staticmethod
    def _project_closed():
        return dict(ok=False, error=server_text(None, "plan_project_open_required"))

    def list_plan_sources(self, cursor=None, limit=50, include_closed=False):
        return self.core.call(self._list_plan_sources(cursor=cursor, limit=limit, include_closed=include_closed))

    async def _list_plan_sources(self, cursor=None, limit=50, include_closed=False):
        if not self.core.root:
            return self._project_closed()
        self._assert_board_ready()
        try:
            page = plan_sources.source_page(self.core.root, self.core.state, cursor, limit, include_closed)
            return await asyncio.to_thread(plan_sources.read_page, *page)
        except plan_sources.PlanListCursorError as error:
            return dict(ok=False, error=str(error), error_code=error.code)

    def read_plan_source(self, source, cursor=None, limit=16000):
        return self.core.call(self._read_plan_source(source, cursor=cursor, limit=limit))

    async def _read_plan_source(self, source, cursor=None, limit=16000):
        self._assert_board_ready()
        return plan_sources.read_source(self.core.root, self.core.state, source, cursor=cursor, limit=limit)

    def get_plan_source(self, proposal_id):
        return self.core.call(self._get_plan_source(proposal_id))

    async def _get_plan_source(self, proposal_id):
        self._assert_board_ready()
        proposal = find_proposal(self.core.state, proposal_id)
        if not proposal or proposal.get("deleted_at") or proposal.get("room_id") != active_room_id(self.core.state):
            raise ValueError(server_text(None, "plan_catalog_room_source_only"))
        path = plan_sources.validate_plan_path(self.core.root, proposal["plan_path"])
        return dict(ok=True, source=dict(kind="file", path=proposal["plan_path"],
                    title=plan_sources.extract_file_title(path)))

    def list_plan_files(self, include_git=True, selected_path=None):
        return self.core.call(self._list_plan_files(include_git, selected_path))

    async def _list_plan_files(self, include_git=True, selected_path=None):
        if not self.core.root:
            return self._project_closed()
        self._assert_board_ready()
        folder = Path(self.core.root) / "adk" / "plans"
        plan_sources.validate_plan_path(self.core.root, "adk/plans/check.md")
        selected = None
        if selected_path is not None:
            selected = plan_sources.validate_plan_path(self.core.root, selected_path)
        changes, git_error = {}, None
        is_git = include_git and await asyncio.to_thread(self.parts.git.is_git)
        if is_git:
            try:
                changes = await asyncio.to_thread(host_commit.status_changes, self.core.root, ["adk/plans"]) or {}
            except host_commit.GitError as exc:
                git_error = str(exc)
        items = []
        owner_ids = None
        proposals = {}
        if folder.is_dir():
            paths = sorted(path for path in folder.iterdir()
                           if path.suffix.lower() == ".md" and not path.name.endswith(".board.md"))
            if selected is not None and selected in paths[100:]:
                paths[99] = selected
            for path in paths[:100]:
                relative = path.relative_to(self.core.root).as_posix()
                item = dict(path=relative, changed=relative in changes)
                if owner_ids is None:
                    owner_ids = _owner_ids(self.core.state)
                    for owner in all_proposals(self.core.state):
                        proposals.setdefault(owner.get("id"), owner)
                proposal = _file_owner(self.core.state, relative, owner_ids, proposals)
                retain = self.plan_file_retain(relative, proposal)
                item.update(proposal_id=proposal["id"] if proposal else None, retain=retain,
                            can_delete=not retain and (not proposal or self._plan_file_delete_allowed(proposal)))
                items.append(item)
            if items:
                inspected = await asyncio.to_thread(_inspect_plan_files, self.core.root, [item["path"] for item in items])
                for item, (mtime_ns, size, error) in zip(items, inspected):
                    if error is not None:
                        item["error"] = error
                        item["can_delete"] = False
                    else:
                        item.update(mtime_ns=mtime_ns, size=size)
        return dict(ok=True, files=items, limit=100, git_error=git_error, git=is_git,
                    proposals=[dict(proposal_id=p["id"], path=plan_sources.source_path(p))
                               for p in self.core.state["proposals"] if p.get("room_id") == active_room_id(self.core.state)])
