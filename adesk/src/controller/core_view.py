from __future__ import annotations

import asyncio
from copy import deepcopy
from pathlib import Path

from ..conversation import request_states
from ..conversation.basics import is_active
from ..fileio import file_version, is_link
from ..storage.state_copy import copy_state
from ..plan import board_files as plan_board_files
from ..plan import document as plan_document
from ..plan import sources as plan_sources
from ..cli_runner import claude_api_billing
from ..executor import model_bench
from .conversation import screen_messages
from .screen_parts import PartVersions
from .shell.attention_targets import room_decisions

MODEL_DATA = Path(__file__).resolve().parents[2] / "data"
CLEANUP_ERROR_STATUSES = ("cleanup_error", "cleanup_pending")
PROPOSAL_SUMMARY_FIELDS = (
    "id",
    "room_id",
    "plan_path",
    "status",
    "updated_at",
    "created_at",
    "approval_id",
    "plan_lifecycle",
    "retain_plan_file",
    "plan_file",
    "deleted_at",
)


def _board_contents(root, plan_path, cache):
    paths = (plan_board_files.board_path(root, plan_path), plan_board_files.ai_path(root, plan_path))
    key = tuple((path, file_version(path)) for path in paths)
    if cache.get("board", (None,))[0] != key:
        cache["board"] = key, plan_board_files.load(root, plan_path)
    return cache["board"][1]


def _plan_folder_version(root):
    project = Path(root).absolute()
    folder = project / "adk" / "plans"
    if any(is_link(path) for path in (project, folder.parent, folder)):
        return None
    try:
        info = folder.stat()
    except OSError:
        return None
    return info.st_mtime_ns, info.st_ino


def _load_plan_views(keys, cached):
    views = {}
    folders = {}
    for root, relative in keys:
        key = root, relative
        version, title = None, ""
        try:
            if root not in folders:
                folders[root] = _plan_folder_version(root)
            folder = folders[root]
            previous = cached.get(key)
            if folder and previous and not previous[2] and previous[0]:
                path, stamp, parent = previous[0]
                if stamp and parent == folder and not is_link(path) and file_version(path) == stamp:
                    views[key] = previous
                    continue
            path = plan_sources.validate_plan_path(root, relative)
            version = path, file_version(path), folder
            title = path.name if version[1] else path.stem
            raw = path.read_bytes().decode("utf-8", errors="replace")
            if version[1]:
                title = plan_sources.extract_text_title(raw, path.name)
            view = plan_document.parse(raw)
            views[key] = version, view, None, title
        except OSError as exc:
            views[key] = None, None, str(exc), title
        except ValueError as exc:
            views[key] = version, None, str(exc), title
    return views


def _show_plan_title(proposal):
    plan_file = proposal.get("plan_file")
    return bool(proposal.get("queue")) or (
        isinstance(plan_file, dict) and plan_file.get("status") in CLEANUP_ERROR_STATUSES
    )


def _proposal_summary(proposal):
    summary = {key: proposal[key] for key in PROPOSAL_SUMMARY_FIELDS if key in proposal}
    if queue := proposal.get("queue"):
        summary["queue"] = {key: queue.get(key) for key in ("status", "order_at", "after_proposal_id")}
    return summary


def room_summary(state, owners, *, proposals=None, active_tasks=(), relay_switching=()):
    requests, runs = state.get("requests") or [], state.get("runs") or []
    running = {item.get("room_id") for item in (requests or runs) if is_active(item)}
    run_rooms = {run.get("room_id") for run in runs if is_active(run)}
    process_rooms = {request.get("room_id") for request in requests
                     if (owners.get(request.get("id")) or request.get("process_owner") or {}).get("cleanup_status")
                     in request_states.UNREAPED_PROCESS_STATUSES}
    decisions = room_decisions(
        state.get("proposals") if proposals is None else proposals,
        requests=requests,
        active_tasks=active_tasks,
        relay_switching=relay_switching,
    )
    rooms = {}
    for room in state.get("rooms") or []:
        if room.get("deleted_at"):
            continue
        room_id = room["id"]
        blocked = "running" if room_id in run_rooms else "process" if room_id in process_rooms else ""
        rooms[room_id] = dict(
            unread=room.get("unread", 0),
            running=room_id in running,
            blocked=blocked,
            decision=decisions.get(room_id, ""),
            failure_unseen=room.get("failure_unseen") is True,
        )
    return dict(running=bool(running), rooms=rooms)


class ControllerViewMixin:

    def board_view(self, state, room_id, root=None, cache=None):
        if root is None:
            root = self.root
        board = dict(room_id=room_id, plan_path=None, plan_title="", board_path=None, human_text="", ai_text="",
                     confirmed_at=None, confirmed_by=None,
                     editable=False, **plan_board_files.human_view(""))
        if not root or not room_id:
            return board
        proposal = plan_board_files.active_proposal(state, room_id)
        if proposal is None:
            return board
        if cache is None:
            cache = self.__dict__.setdefault("_board_file_cache", {})
        plan_path = proposal["plan_path"]
        preparation = proposal.get("board_preparation")
        loaded = None
        if not preparation or preparation.get("state") == "ready":
            try:
                loaded = _board_contents(root, plan_path, cache)
            except (OSError, ValueError):
                return board
        prepared = self.plan_view_cache.get((proposal.get("project_root") or root, plan_path))
        if prepared:
            board["plan_title"] = prepared[3]
        if not loaded or not loaded["text"]:
            return board
        meta = proposal.get("board_editor") or {}
        board.update(plan_path=plan_path, board_path=loaded["path"], human_text=loaded["human_text"],
                     ai_text=loaded["ai_text"],
                     confirmed_at=loaded["confirmed_at"], confirmed_by=meta.get("confirmed_by"),
                     editable=True, **plan_board_files.human_view(loaded["human_text"]))
        return board

    def public_snapshot(self):
        active = self.state.get("active_room_id")
        source_by_id = {}
        feed_window_box = [{"before": 0, "start_at": None}]
        proposals = self.state.get("proposals", ())
        runs = self.state.get("runs", ())
        use_cache = not self.pending_results
        refs = screen_messages.selection_references(proposals, runs) if use_cache else None
        if refs is not None:
            refs = (*refs, tuple(p.get("source_message_id") for p in proposals
                                 if active is not None and p.get("room_id") == active))

        def message_view(messages):
            if use_cache:
                cache = self.__dict__.get("_screen_message_cache")
                key = (self.root, active, self.feed_window, refs, self.state_epoch)
                active_messages = [message for message in messages if message.get("room_id") == active]
                revisions = dict(self.room_revisions)
                if (
                    cache is not None
                    and cache["key"] == key
                    and cache["active_messages"] == active_messages
                    and not screen_messages.other_room_changes_matter(
                        messages, active, cache["revisions"], revisions, cache["dependencies"])
                ):
                    cache["revisions"] = revisions
                    source_by_id.update(cache["source_by_id"])
                    feed_window_box[0] = dict(cache["feed_window"])
                    self.feed_window = cache["anchor"]
                    return cache["selected"]
            local_source_by_id = {}
            for message in messages:
                if not message.get("deleted_at"):
                    local_source_by_id.setdefault(message["id"], message)
            selected, feed_window, next_anchor = screen_messages.select_screen_messages(
                messages,
                active,
                proposals=proposals,
                runs=runs,
                window_anchor=self.feed_window,
                root=self.root,
            )
            source_by_id.update(local_source_by_id)
            feed_window_box[0] = feed_window
            self.feed_window = next_anchor
            if use_cache:
                self._screen_message_cache = {
                    "key": (self.root, active, next_anchor, refs, self.state_epoch),
                    "anchor": next_anchor,
                    "active_messages": copy_state(active_messages),
                    "revisions": revisions,
                    "dependencies": screen_messages.selection_dependencies(
                        selected, active, proposals, runs, feed_window),
                    "selected": selected,
                    "feed_window": dict(feed_window),
                    "source_by_id": local_source_by_id,
                }
            return selected

        def proposal_view(items):
            return [proposal if active is not None and proposal.get("room_id") == active
                    else dict(_proposal_summary(proposal), project_root=proposal.get("project_root"))
                    for proposal in items]

        def room_view(items):
            return [item for item in items if active is not None and item.get("room_id") == active]

        state = self.snapshot(message_view=message_view, proposal_view=proposal_view, room_view=room_view)
        for room in state["rooms"]:
            if "scheduled_calls" in room:
                room["scheduled_calls"] = [
                    {key: item[key] for key in ("id", "trigger", "run_at", "prompt", "agent_id", "model", "effort", "chain_count")}
                    for item in room["scheduled_calls"]]
        state["feed_window"] = feed_window_box[0]
        state["message_room_revision"] = self.room_revisions.get(active, 0)
        if getattr(self.parts, "hub", None) is not None:
            hub = self.parts.hub.view()
            if hub["rooms"] or hub["progress"] is not None:
                state["hub"] = hub
        state["claude_api_key_present"] = claude_api_billing.key_present()
        if self.startup_error and getattr(self, 'startup_recovery', None):
            state["startup_recovery"] = dict(self.startup_recovery)
        notice = getattr(self.store, "quarantine_notices", {}).get(self.root)
        if notice:
            state["quarantine_notice"] = deepcopy(notice)
        older = next((slot for slot in (self.current_slot(), *self.open_slots()) if self.older_state_ready(slot)), None)
        if older is not None:
            state["older_state"] = self.older_state_view(older)
        from ..identity import AI_MENTION_NAMES
        state["ai_mention_names"] = deepcopy(AI_MENTION_NAMES)
        active_room_id = state.get("active_room_id")
        state["room_summaries"] = self.room_summaries(None if use_cache else state)
        state["runs"] = [
            run for run in state["runs"]
            if active_room_id is not None and run.get("room_id") == active_room_id
        ]
        state["requests"] = [
            request for request in state["requests"]
            if active_room_id is not None and request.get("room_id") == active_room_id
        ]
        plan_cache = self.plan_view_cache
        state["proposals"] = [
            self.active_proposal_view(proposal, source_by_id, plan_cache, state["revision"])
            if active_room_id is not None and proposal.get("room_id") == active_room_id
            else self.summarize_proposal(proposal, plan_cache)
            for proposal in state["proposals"]
        ]
        state["blackboard"] = self.board_view(state, active_room_id)
        screen_messages.attach_resume_limit((*state["messages"], *state["proposals"]))
        state["live_progress"] = self.parts.chat.room_live_progress(active_room_id)
        for request in state["requests"]:
            request.pop("usage", None)
        current_children = self.parts.cli_runs.attach_request_views(state)
        state["cli_runs"] = self.parts.cli_runs.cli_runs(current_children=current_children)
        state["managed_programs"] = self.parts.cli_runs.managed_programs_view()
        state["managed_program_requests"] = self.parts.cli_runs.managed_program_requests_view()
        state["model_tiers"] = self.model_tiers()
        state["publish_seq"] = self.__dict__.get("_publish_seq", 0)
        versions = getattr(self, "_part_versions", None)
        if versions is None:
            versions = self._part_versions = PartVersions()
        return versions.stamp(state)

    async def prepare_plan_views(self):
        lock = self.__dict__.setdefault("_plan_view_lock", asyncio.Lock())
        async with lock:
            with self.project_context(self.active_root or ""):
                active = self.state.get("active_room_id")
                keys = {
                    (p["project_root"], p["plan_path"]) for p in self.state.get("proposals", ())
                    if p.get("project_root") and p.get("plan_path")
                    and ((active is not None and p.get("room_id") == active) or _show_plan_title(p))
                }
            views = await asyncio.to_thread(_load_plan_views, keys, self.plan_view_cache) if keys else {}
            changed = any(self.plan_view_cache.get(key) != view for key, view in views.items())
            self.plan_view_cache.update(views)
            return changed, bool(keys)

    def schedule_plan_views(self, delay=0):
        if self.__dict__.get("_plan_view_poll") is None and not self.__dict__.get("_plan_view_closed"):
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return
            self._plan_view_poll = loop.call_later(delay, self.start_plan_view_refresh)

    def start_plan_view_refresh(self):
        self._plan_view_poll = asyncio.create_task(self.refresh_plan_views())

    async def refresh_plan_views(self):
        has_plans = False
        try:
            changed, has_plans = await self.prepare_plan_views()
            if changed and not self.__dict__.get("_plan_view_closed"):
                self.publish()
        finally:
            self._plan_view_poll = None
            if has_plans:
                self.schedule_plan_views(delay=1)

    def resume_plan_view_refresh(self):
        self._plan_view_closed = False
        self.schedule_plan_views()

    async def stop_plan_view_refresh(self):
        self._plan_view_closed = True
        poll = self.__dict__.get("_plan_view_poll")
        if isinstance(poll, asyncio.Task):
            await poll
        elif poll is not None:
            poll.cancel()
            self._plan_view_poll = None

    def cached_plan_view(self, proposal, plan_cache):
        prepared = plan_cache.get((proposal.get("project_root"), proposal.get("plan_path")))
        if prepared is None:
            return None
        _, view, error, _ = prepared
        if error is not None:
            raise ValueError(error)
        return view

    def active_proposal_view(self, proposal, source_by_id, plan_cache, revision):
        source = source_by_id.get(proposal.get("source_message_id"))
        if source:
            proposal["source_sender"] = source["sender"]
        if proposal.get("plan_path"):
            try:
                view = self.cached_plan_view(proposal, plan_cache)
                if view is not None:
                    proposal["plan_view"] = view
                if view is not None and proposal.get("status") == "pending" and "path_check" not in proposal:
                    failed = self.parts.plan_review.path_check_error(self.root, proposal["id"])
                    if failed and failed[0] == revision:
                        raise ValueError(failed[1])
                    self.parts.plan_review.schedule_path_check(proposal["id"])
            except (OSError, ValueError) as exc:
                proposal["plan_error"] = str(exc)
        return proposal

    def summarize_proposal(self, proposal, plan_cache):
        summary = _proposal_summary(proposal)
        if _show_plan_title(proposal):
            try:
                title = (self.cached_plan_view(proposal, plan_cache) or {}).get("title")
            except (OSError, ValueError):
                title = None
            if title:
                summary["plan_view"] = {"title": title}
        return summary

    def room_summaries(self, public):
        summaries, current = {}, self.current_slot()
        for slot in self.open_slots():
            root = self.parts.cli_runs.slot_project_meta(slot)[2]
            if not root:
                continue
            if slot is current and public is not None:
                proposals = slot.state.get("proposals") if isinstance(slot.state, dict) else None
                summaries[root] = room_summary(
                    public, {}, proposals=proposals,
                    active_tasks=slot.tasks, relay_switching=slot.relay_switching,
                )
            elif isinstance(slot.state, dict):
                summaries[root] = room_summary(
                    slot.state, slot.pending_owners,
                    active_tasks=slot.tasks, relay_switching=slot.relay_switching,
                )
        return summaries

    def model_tiers(self):
        paths = (MODEL_DATA / "model_bench.json", MODEL_DATA / "model_cli_map.json")
        try:
            key = tuple((path, file_version(path)) for path in paths)
        except OSError:
            return {}
        if any(version is None for _, version in key):
            return {}
        cached = self.__dict__.get("_model_tier_cache")
        if not cached or cached[0] != key:
            try:
                tiers = model_bench.model_tiers(model_bench.load_bench(paths[0]), model_bench.load_cli_map(paths[1]))
            except (OSError, ValueError):
                tiers = {}
            cached = self._model_tier_cache = (key, tiers)
        return dict(cached[1])

    def publish(self, *, emit_state=True):
        self.ensure_slots()
        self._publish_seq = self.__dict__.get("_publish_seq", 0) + 1
        with self.project_context(self.active_root or ""):
            snapshot = self.public_snapshot()
        self.schedule_plan_views()
        if emit_state:
            self.events.put({"type": "STATE_CHANGED", "state": snapshot})
        elif (remote := getattr(self.parts, "remote", None)) is not None:
            remote.offer_state(snapshot)
        self.parts.cli_runs.emit_cli_runs(snapshot.get("cli_runs"))
        return snapshot
