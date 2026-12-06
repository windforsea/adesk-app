from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from stat import S_ISREG

from ..plan import board_files as plan_board_files
from ..plan import sources as plan_sources
from ..cli_runner import claude_api_billing
from ..executor import model_bench
from .conversation.screen_messages import select_screen_messages
from .screen_parts import PartVersions

MODEL_DATA = Path(__file__).resolve().parents[2] / "data"
ACTIVE = ("queued", "running")
UNSETTLED_PROCESS = ("unverified", "unresolved", "running")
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


def _file_version(path):
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    if not S_ISREG(info.st_mode):
        return None
    return info.st_mtime_ns, info.st_size, info.st_ino


def _board_contents(root, plan_path, cache):
    paths = (plan_board_files.board_path(root, plan_path), plan_board_files.ai_path(root, plan_path))
    key = tuple((path, _file_version(path)) for path in paths)
    if cache.get("board", (None,))[0] != key:
        cache["board"] = key, plan_board_files.load(root, plan_path)
    return cache["board"][1]


def _board_title(root, plan_path, cache):
    path = plan_sources.validate_plan_path(root, plan_path)
    version = _file_version(path)
    if version is None:
        return path.stem
    key = path, version
    if cache.get("title", (None,))[0] != key:
        cache["title"] = key, plan_sources.extract_file_title(path)
    return cache["title"][1]


def _proposal_summary(proposal):
    return {key: proposal[key] for key in PROPOSAL_SUMMARY_FIELDS if key in proposal}


def room_summary(state, owners):
    requests, runs = state.get("requests") or [], state.get("runs") or []
    running = {item.get("room_id") for item in (requests or runs) if item.get("status") in ACTIVE}
    run_rooms = {run.get("room_id") for run in runs if run.get("status") in ACTIVE}
    process_rooms = {request.get("room_id") for request in requests
                     if (owners.get(request.get("id")) or request.get("process_owner") or {}).get("cleanup_status")
                     in UNSETTLED_PROCESS}
    rooms = {}
    for room in state.get("rooms") or []:
        if room.get("deleted_at"):
            continue
        room_id = room["id"]
        blocked = "running" if room_id in run_rooms else "process" if room_id in process_rooms else ""
        rooms[room_id] = dict(unread=room.get("unread", 0), running=room_id in running, blocked=blocked)
    return dict(running=bool(running), rooms=rooms)


class ControllerViewMixin:

    def board_view(self, state, room_id):
        board = dict(room_id=room_id, plan_path=None, plan_title="", board_path=None, human_text="", ai_text="",
                     confirmed_at=None, confirmed_by=None,
                     editable=False, **plan_board_files.human_view(""))
        if not self.root or not room_id:
            return board
        root = self.root
        proposal = plan_board_files.active_proposal(state, room_id)
        if proposal is None:
            return board
        cache = self.__dict__.setdefault("_board_file_cache", {})
        plan_path = proposal["plan_path"]
        preparation = proposal.get("board_preparation")
        loaded = None
        if not preparation or preparation.get("state") == "ready":
            try:
                loaded = _board_contents(root, plan_path, cache)
            except (OSError, ValueError):
                return board
        try:
            board["plan_title"] = _board_title(root, plan_path, cache)
        except (OSError, ValueError):
            pass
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

        def message_view(messages):
            for message in messages:
                if not message.get("deleted_at"):
                    source_by_id.setdefault(message["id"], message)
            selected, feed_window, next_anchor = select_screen_messages(
                messages,
                active,
                proposals=proposals,
                runs=runs,
                window_anchor=self.feed_window,
                root=self.root,
            )
            feed_window_box[0] = feed_window
            self.feed_window = next_anchor
            return selected

        def proposal_view(items):
            return [proposal if active is not None and proposal.get("room_id") == active
                    else dict(_proposal_summary(proposal), project_root=proposal.get("project_root"))
                    for proposal in items]

        state = self.snapshot(message_view=message_view, proposal_view=proposal_view)
        state["feed_window"] = feed_window_box[0]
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
        if getattr(self, 'older_state', None):
            state["older_state"] = deepcopy(self.older_state)
        from ..identity import AI_MENTION_NAMES
        state["ai_mention_names"] = deepcopy(AI_MENTION_NAMES)
        active_room_id = state.get("active_room_id")
        state["room_summaries"] = self.room_summaries(state)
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
        from ..plan.resume import AUTO_RESUME_LIMIT
        for item in (*state["messages"], *state["proposals"]):
            if item.get("task_question"):
                item["task_question"]["auto_resume_limit"] = AUTO_RESUME_LIMIT
        state["live_progress"] = self.parts.chat.room_live_progress(active_room_id)
        for request in state["requests"]:
            request.pop("usage", None)
        current_children = self.parts.cli_runs.attach_request_views(state)
        state["cli_runs"] = self.parts.cli_runs.cli_runs(current_children=current_children)
        state["model_tiers"] = self.model_tiers()
        state["publish_seq"] = self.__dict__.get("_publish_seq", 0)
        versions = getattr(self, "_part_versions", None)
        if versions is None:
            versions = self._part_versions = PartVersions()
        return versions.stamp(state)

    def cached_plan_view(self, proposal, plan_cache):
        from ..plan import document as plan_document
        from ..plan.sources import validate_plan_path
        path = validate_plan_path(proposal["project_root"], proposal["plan_path"])
        key = (str(path), path.stat().st_mtime_ns)
        if key not in plan_cache:
            loaded = plan_document.load(proposal)
            for old_key in [k for k in plan_cache if k[0] == str(path)]:
                plan_cache.pop(old_key, None)
            plan_cache[key] = loaded
        return plan_cache[key]

    def active_proposal_view(self, proposal, source_by_id, plan_cache, revision):
        source = source_by_id.get(proposal.get("source_message_id"))
        if source:
            proposal["source_sender"] = source["sender"]
        if proposal.get("plan_path"):
            try:
                proposal["plan_view"] = self.cached_plan_view(proposal, plan_cache)
                if proposal.get("status") == "pending" and "path_check" not in proposal:
                    failed = self.parts.plan_review.path_check_error(self.root, proposal["id"])
                    if failed and failed[0] == revision:
                        raise ValueError(failed[1])
                    self.parts.plan_review.schedule_path_check(proposal["id"])
            except (OSError, ValueError) as exc:
                proposal["plan_error"] = str(exc)
        return proposal

    def summarize_proposal(self, proposal, plan_cache):
        summary = _proposal_summary(proposal)
        plan_file = proposal.get("plan_file")
        if (isinstance(plan_file, dict) and plan_file.get("status") in CLEANUP_ERROR_STATUSES
                and proposal.get("plan_path") and proposal.get("project_root")):
            try:
                title = self.cached_plan_view(proposal, plan_cache).get("title")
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
            if slot is current:
                summaries[root] = room_summary(public, {})
            elif isinstance(slot.state, dict):
                summaries[root] = room_summary(slot.state, slot.pending_owners)
        return summaries

    def model_tiers(self):
        paths = (MODEL_DATA / "model_bench.json", MODEL_DATA / "model_cli_map.json")
        try:
            key = tuple((path, _file_version(path)) for path in paths)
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
        if emit_state:
            self.events.put({"type": "STATE_CHANGED", "state": snapshot})
        self.parts.cli_runs.emit_cli_runs(snapshot.get("cli_runs"))
        return snapshot
