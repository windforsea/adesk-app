from __future__ import annotations

from ...conversation import request_states
import asyncio
from collections import OrderedDict
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
import math
from pathlib import Path
import threading
import time

from ...cli_runner.managed_programs import ManagedProgramManager
from .program_requests import ProgramRequestCoordinator
from .message_requests import MessageRequestsMixin
from .request_channels import RequestChannelCoordinator
from ...conversation.basics import all_requests, all_runs, find_run
from ...identity import canonical_ai
from ...plan.applicant import is_applicant_call, relay_effort
from ...plan.proposals_state import all_proposals
from ...project.rooms_state import all_rooms
from ...storage.store import store_data_dir
from ...storage.store_settings import get_settings, state_settings
from ...task import delegation_states
from ...task.temporary import make_request_temporary
from ...texts import server_text
from ..task.wave_run import WAVE_REPORT_NAME
from .batch_items import CliRunsBatchMixin


PHASE_CLEANUP = "cleanup"
PHASE_COMMAND_WAIT = "command_wait"
PHASE_ANSWERING = "answering"
_TASK_KINDS = ("task", "task_board", "task_relay")
OUTPUT_EMIT_SECONDS = 30.0
WAVE_DELEGATE = "delegate"
WAVE_VERIFY = "verify"
WAVE_REPORT = "report"
WAVE_POLL_SECONDS = 1.0


def _wait_view(live):
    return PHASE_COMMAND_WAIT, str(live.get("wait_started_at") or ""), dict(
        processes=list(live.get("wait_processes") or []), commands=list(live.get("wait_commands") or []))


def _wave_phase(runtime_dirs):
    if any((folder / WAVE_REPORT_NAME).exists() for folder in runtime_dirs):
        return WAVE_REPORT
    if any((folder / "verification" / "output.txt").exists() for folder in runtime_dirs):
        return WAVE_VERIFY
    return WAVE_DELEGATE


class CliRunsPart(CliRunsBatchMixin, MessageRequestsMixin):
    PART_DEPENDENCIES = ("chat",)

    def __init__(self, core, parts):
        self.core = core
        self.parts = parts
        self.last_cli_runs = []
        self.stopped_relay_calls = set()
        self._output_times = {}
        self._batch_files = OrderedDict()
        self._finished_delegations = {}
        self._waves = {}
        self._wave_timer = False
        self._refresh_memo = None
        self.last_managed_programs = []
        self.last_managed_program_requests = []
        self._managed_emit_lock = threading.Lock()
        self._managed_emit_running = False
        self._managed_emit_dirty = False
        store = getattr(core, "store", None)
        self.managed_programs = ManagedProgramManager(
            on_change=self.emit_managed_programs,
            data_dir=store_data_dir(store) if store is not None else None,
        )
        self.request_channels = RequestChannelCoordinator(
            on_error=self._emit_program_request_error,
            is_closing=lambda: self.managed_programs.closing,
        )
        self.request_channels.register_handler("ai_message", self.handle_message_request)
        self.program_requests = ProgramRequestCoordinator(
            self.managed_programs,
            channels=self.request_channels,
            on_change=self.emit_managed_programs,
        )

    def _emit_program_request_error(self, message):
        events = getattr(self.core, "events", None)
        if events is not None and message:
            events.put({"type": "ERROR", "error": str(message)})

    def managed_programs_view(self):
        return self.program_requests.list_programs()

    def managed_program_requests_view(self):
        return self.program_requests.list_requests()

    def emit_managed_programs(self):
        with self._managed_emit_lock:
            self._managed_emit_dirty = True
            if self._managed_emit_running:
                return False
            self._managed_emit_running = True
        emitted = False
        released = False
        try:
            while True:
                with self._managed_emit_lock:
                    if not self._managed_emit_dirty:
                        self._managed_emit_running = False
                        released = True
                        return emitted
                    self._managed_emit_dirty = False
                programs = self.managed_programs_view()
                requests = self.managed_program_requests_view()
                payload = None
                with self._managed_emit_lock:
                    changed = (
                        programs != self.last_managed_programs
                        or requests != self.last_managed_program_requests
                    )
                    if changed:
                        self.last_managed_programs = deepcopy(programs)
                        self.last_managed_program_requests = deepcopy(requests)
                        payload = {
                            "type": "MANAGED_PROGRAMS",
                            "managed_programs": deepcopy(programs),
                            "managed_program_requests": deepcopy(requests),
                        }
                if payload is not None:
                    events = getattr(self.core, "events", None)
                    if events is not None:
                        events.put(payload)
                    emitted = True
        except BaseException:
            if not released:
                with self._managed_emit_lock:
                    self._managed_emit_running = False
            raise

    def open_program_request_channel(self, project_root, room_id, call_id, temp_root, *, settings=None):
        return self.request_channels.open_channel(
            project_root, room_id, call_id, temp_root, settings=settings,
        )

    def open_call_program_channel(self, project_root, room_id, call_id, runtime_dir, *, settings=None):
        if runtime_dir is None:
            return None
        try:
            folder = make_request_temporary(project_root, runtime_dir, settings=settings)
            return self.open_program_request_channel(
                project_root, room_id, call_id, folder, settings=settings,
            )
        except (ValueError, OSError):
            return None

    def open_request_program_channel(self, request, runtime_dir):
        return self.open_call_program_channel(
            self.core.root, request["room_id"], request["id"], runtime_dir,
            settings=state_settings(self.core.state),
        )

    def close_program_request_channel(self, channel_id):
        self.request_channels.close_channel(channel_id)

    def stop_managed_program(self, program_id):
        return self.core.call(self._stop_managed_program(program_id))

    async def _stop_managed_program(self, program_id):
        return await asyncio.to_thread(self.program_requests.stop_program, program_id)

    def shutdown_managed_programs(self, *, timeout=5.0):
        self.request_channels.close_all()
        return self.managed_programs.shutdown(timeout=timeout)

    def resume_managed_programs(self):
        self.managed_programs.resume_after_shutdown()
        self.request_channels.resume_after_shutdown()

    def force_shutdown_managed_programs(self, *, timeout=5.0):
        self.request_channels.close_all()
        return self.managed_programs.force_shutdown(timeout=timeout)

    @contextmanager
    def refresh_scope(self):
        if self._refresh_memo is not None:
            yield self._refresh_memo
            return
        self._refresh_memo = memo = dict(bases={}, stats={})
        try:
            yield memo
        finally:
            self._refresh_memo = None

    def _runtime_base(self, root):
        memo = self._refresh_memo
        if memo is None:
            return self.core.store.runtime_base(root)
        key = str(root)
        bases = memo["bases"]
        if key not in bases:
            try:
                bases[key] = self.core.store.runtime_base(root)
            except Exception as err:
                bases[key] = err
        base = bases[key]
        if isinstance(base, Exception):
            raise base
        return base

    def _request_process_view(self, state, request, entries):
        request_id = request.get("id")
        if request.get("kind") in _TASK_KINDS:
            live = (entries or {}).get(request_id) or {}
            task = live.get("task")
            if (request.get("status") == request_states.RUNNING and live.get("command_wait")
                    and task is not None and not task.done()):
                return _wait_view(live)
            return "", "", {}
        if request.get("status") == request_states.RUNNING:
            entry = (entries or {}).get(request_id) or {}
            task = entry.get("task")
            closing = (entry.get("input_closed") and task is not None and not task.done()
                       and not entry.get("process_ended"))
            return (PHASE_CLEANUP, "", {}) if closing else ("", "", {})
        if request.get("status") != request_states.COMPLETED:
            return "", "", {}
        process_id = request.get("process_request_id") or request_id
        live = (entries or {}).get(process_id) or {}
        task = live.get("task")
        check = getattr(self.core.runner, "live_input_unavailable", None)
        if (live.get("turn_request_id", process_id) == request_id and task is not None and not task.done()
                and not live.get("process_ended")):
            if live.get("command_wait"):
                return _wait_view(live)
            if (live.get("turn_started_at") and not live.get("input_closed")
                    and not (callable(check) and check(process_id))):
                return PHASE_ANSWERING, str(live["turn_started_at"]), {}
        entry = (entries or {}).get(request_id)
        task = (entry or {}).get("task")
        if entry is None or task is None or task.done() or entry.get("process_ended"):
            return "", "", {}
        run = find_run(state, request.get("run_id")) or {}
        if run.get("live_input_active"):
            return "", "", {}
        if not entry.get("input_closed") and not (callable(check) and check(request_id)):
            return "", "", {}
        return PHASE_CLEANUP, "", {}

    def _request_started_at(self, request, owner, since=""):
        return str(since or request.get("started_at") or owner.get("started_at") or request.get("created_at") or "")

    def attach_request_views(self, state):
        self._refresh_memo = dict(bases={}, stats={})
        try:
            return self._attach_request_views(state)
        except BaseException:
            self._refresh_memo = None
            raise

    def _attach_request_views(self, state):
        entries = getattr(self.core, 'live_inputs', {})
        pending_owners = getattr(self.core, 'pending_owners', {}) or {}
        views = {}
        built = {}
        queued = self.parts.chat.queued_chat_delegations_by_request(self.core.root)
        for request in all_requests(state):
            if not isinstance(request, dict) or not request.get("id"):
                continue
            phase, since, wait = self._request_process_view(state, request, entries)
            request_id = request["id"]
            if request_id not in built:
                built[request_id] = self._build_delegations(self.core.root, request, queued)
            delegations = [dict({key: child.get(key, "") for key in ("item_id", "cli", "model", "effort", "status")},
                                **({"summary": child["summary"]} if child.get("summary") else {}))
                           for child in built[request_id][0]]
            if not phase and not delegations and request.get("status") not in request_states.ACTIVE:
                continue
            owner = pending_owners.get(request["id"]) or request.get("process_owner") or {}
            views[request["id"]] = dict(
                started_at=self._request_started_at(request, owner if isinstance(owner, dict) else {}, since),
                process_phase=phase, **wait, **({"delegations": delegations} if delegations else {}),
                **({"session_wait": True} if self.core.waiting_for_session(request_id) else {}))
        state["request_views"] = views
        return built

    def slot_project_meta(self, slot):
        state = slot.state if isinstance(slot.state, dict) else {}
        settings = get_settings(state)
        root = slot.root or settings.get("project_root") or ""
        project_id = str(state.get("project_id") or root or "")
        project_name = str(
            state.get("project_name")
            or settings.get("project_name")
            or (Path(root).name if root else "")
            or project_id
        )
        return project_id, project_name, root

    def request_runtime_dirs(self, root, request):
        dirs = []
        custom = request.get("runtime_dir")
        if isinstance(custom, (str, Path)) and str(custom).strip():
            dirs.append(Path(custom))
        req_id = request.get("id")
        agent_id = request.get("agent_id")
        if root and isinstance(req_id, str) and req_id and isinstance(agent_id, str) and agent_id:
            try:
                dirs.append(self.core.store.runtime_dir(root, agent_id, req_id, base=self._runtime_base(root)))
            except Exception:
                pass
        return dirs

    def note_output(self, request_id):
        item = self._output_times.setdefault(request_id, {})
        item["latest"] = time.time()
        loop = getattr(self.core, "loop", None)
        if loop is None:
            item["shown"] = item["latest"]
            return
        if item.get("timer"):
            return

        def show():
            item["timer"] = False
            latest = item["latest"]
            record = (getattr(self.core.runner, "_active_processes", None) or {}).get(request_id) or {}
            touched = record.get("last_output_at")
            if isinstance(touched, (int, float)):
                latest = max(latest, time.time() - (time.monotonic() - touched))
            item.update(shown=latest, sent=time.monotonic())
            self.emit_cli_runs()

        wait = item.get("sent", -math.inf) + OUTPUT_EMIT_SECONDS - time.monotonic()
        item["timer"] = True
        try:
            loop.call_soon_threadsafe(loop.call_later, max(0.0, wait), show)
        except RuntimeError:
            item["timer"] = False

    def _request_last_output_at(self, request):
        direct = request.get("last_output_at")
        if isinstance(direct, str) and direct:
            return direct
        item = self._output_times.get(request.get("process_request_id") or request.get("id"))
        shown = (item or {}).get("shown")
        return datetime.fromtimestamp(shown, timezone.utc).isoformat() if shown else ""

    def _watch_waves(self):
        loop = getattr(self.core, "loop", None)
        if loop is None or self._wave_timer or not self._waves:
            return
        self._wave_timer = True
        try:
            loop.call_soon_threadsafe(loop.call_later, WAVE_POLL_SECONDS, self._check_waves)
        except RuntimeError:
            self._wave_timer = False

    def _check_waves(self):
        self._wave_timer = False
        if any(_wave_phase(folders) != phase for folders, phase in list(self._waves.values())):
            self.emit_cli_runs()
        self._watch_waves()

    def cli_runs(self, *, current_children=None):
        try:
            with self.refresh_scope():
                return self._cli_runs(current_children=current_children)
        finally:
            self._refresh_memo = None

    def _cli_runs(self, *, current_children=None):
        runs = []
        seen_requests = set()
        existing_requests = set()
        listed = set()
        waves = {}
        current_slot = self.core.current_slot() if current_children is not None else None
        for slot in self.core.open_slots():
            state = slot.state if isinstance(slot.state, dict) else {}
            requests = all_requests(state)
            if not isinstance(requests, list) or not requests:
                continue
            entries = []
            project_id, project_name, root = self.slot_project_meta(slot)
            known_children = current_children if slot is current_slot and root == slot.root else {}
            queued = None
            rooms = {
                r.get("id"): r for r in all_rooms(state)
                if isinstance(r, dict) and r.get("id")
            }
            pending_owners = getattr(slot, "pending_owners", {}) or {}
            live_entries = getattr(slot, "live_inputs", {}) or {}
            waiting_run_ids = {
                run.get("id") for run in all_runs(state)
                if run.get("task_stop_waiting")
            }
            for req in requests:
                if not isinstance(req, dict):
                    continue
                request_id = str(req.get("id") or "")
                if not request_id or request_id in seen_requests:
                    continue
                existing_requests.add(request_id)
                if self.core.waiting_for_session(request_id, slot):
                    continue
                req_status = req.get("status")
                owner = pending_owners.get(request_id) or req.get("process_owner") or {}
                if not isinstance(owner, dict):
                    owner = {}
                cleanup_status = owner.get("cleanup_status")
                unverified_ended = (
                    req_status not in request_states.ACTIVE
                    and cleanup_status in ("unverified", "unresolved")
                )
                built = known_children.get(req.get("id"))
                if built is None:
                    if queued is None:
                        queued = self.parts.chat.queued_chat_delegations_by_request(root)
                    built = self._build_delegations(root, req, queued)
                children, ended = built
                phase, since, _ = self._request_process_view(state, req, live_entries)
                if req_status not in request_states.ACTIVE and not unverified_ended and not children and not phase:
                    continue
                seen_requests.add(request_id)
                listed.add(req.get("process_request_id") or request_id)
                if req_status in request_states.ACTIVE or unverified_ended or phase:
                    status = (delegation_states.DISPLAY_QUEUED
                              if req_status == request_states.QUEUED or unverified_ended
                              else delegation_states.DISPLAY_RUNNING)
                else:
                    status = delegation_states.DISPLAY_RELAYING
                if req.get("kind") == "task" and req.get("run_id") in waiting_run_ids:
                    status = delegation_states.DISPLAY_QUEUED
                room_id = str(req.get("room_id") or "")
                room_obj = rooms.get(room_id) or {}
                room_title = str(req.get("room_title") or room_obj.get("title") or "")
                agent_id = str(req.get("agent_id") or "")
                executor = req.get("executor") if isinstance(req.get("executor"), dict) else {}
                ai = str(req.get("ai") or canonical_ai(agent_id) or agent_id)
                model = str(req.get("model") or executor.get("model") or "")
                effort = str(req.get("effort") or executor.get("effort") or "")
                started_at = self._request_started_at(req, owner, since)
                last_output_at = self._request_last_output_at(req)
                wave = None
                if req.get("kind") == "task" and req.get("wave_delegated"):
                    folders = self.request_runtime_dirs(root, req)
                    wave = dict(steps=list(req.get("wave_steps") or ()), phase=_wave_phase(folders))
                    model = effort = ""
                    if req_status in request_states.ACTIVE and wave["phase"] != WAVE_REPORT:
                        waves[request_id] = folders, wave["phase"]
                entries.append((req, dict(
                    project_id=str(req.get("project_id") or project_id),
                    project_name=str(req.get("project_name") or project_name),
                    room_id=room_id,
                    room_title=room_title,
                    request_id=request_id,
                    run_id=str(req.get("run_id") or ""),
                    ai=ai,
                    model=model,
                    effort=effort,
                    status=status,
                    process_phase=phase,
                    cleanup_status=str(cleanup_status) if unverified_ended else "",
                    started_at=started_at,
                    last_output_at=last_output_at,
                    children=children,
                    ended=ended,
                    **({"wave": wave} if wave else {}),
                )))
            runs.extend(self._merge_relay_runs(state, entries, waiting_run_ids))
        times = self._output_times
        for key in [key for key in times if key not in listed]:
            times.pop(key, None)
        finished = self._finished_delegations
        if finished:
            for key in [key for key in finished if key not in existing_requests]:
                finished.pop(key, None)
        self._waves = waves
        self._watch_waves()
        return runs

    def _merge_relay_runs(self, state, entries, waiting_run_ids):
        proposals = {
            p.get("id"): p for p in all_proposals(state)
            if isinstance(p, dict) and p.get("id")
        }

        def relay_proposal(req):
            if req.get("kind") != "task" or not req.get("task_relay"):
                return None
            proposal = proposals.get(req.get("proposal_id")) or {}
            return proposal if proposal.get("agent_id") else None

        relayed = {req.get("run_id") for req, _ in entries if relay_proposal(req)}
        preparing = {
            req["run_id"] for req, _ in entries
            if req.get("kind") == "task_board" and req.get("run_id")
            and req.get("status") in request_states.ACTIVE
        }
        layers = {
            req.get("run_id"): run for req, run in entries
            if req.get("kind") in ("task_board", "task_relay") and req.get("run_id") in relayed
        }
        tasks_by_room = {}
        for req, _ in entries:
            if req.get("kind") == "task" and req.get("status") in request_states.ACTIVE:
                proposal = proposals.get(req.get("proposal_id"))
                if proposal:
                    tasks_by_room.setdefault(req.get("room_id"), []).append((req, proposal))
        conversations = {}
        for req, run in entries:
            if req.get("kind") not in ("chat", "mention", "discussion") or req.get("status") not in request_states.ACTIVE:
                continue
            for task, proposal in tasks_by_room.get(req.get("room_id"), ()):
                if is_applicant_call(state, proposal, req):
                    run["applicant_conversation"] = True
                    if task.get("task_relay"):
                        conversations[task["id"]] = run
        absorbed_ids = {run["request_id"] for run in conversations.values()}
        merged = []
        for req, run in entries:
            if (req.get("kind") == "task" and not req.get("task_relay")
                    and req.get("run_id") in preparing):
                continue
            if run["request_id"] in absorbed_ids:
                continue
            if req.get("kind") in ("task_board", "task_relay") and req.get("run_id") in relayed:
                continue
            proposal = relay_proposal(req)
            if proposal is None:
                merged.append(run)
                continue
            layer = layers.get(req.get("run_id"))
            conversation = conversations.get(req["id"])
            own = conversation if conversation is not None else layer
            own_active = own is not None and own["status"] != delegation_states.DISPLAY_RELAYING
            child = dict(
                item_id=run["request_id"],
                cli=run["ai"],
                model=run["model"],
                effort=run["effort"],
                **{"class": delegation_states.ITEM_RUNNING
                   if run["status"] == delegation_states.DISPLAY_RUNNING else delegation_states.ITEM_PENDING},
                pid=req.get("pid"),
                status=run["status"],
                process_phase=run["process_phase"],
                last_output_at=run["last_output_at"],
            )
            if "wave" in run:
                child["wave"] = run["wave"]
            if req.get("run_id") in waiting_run_ids:
                status = delegation_states.DISPLAY_QUEUED
            elif conversation is not None:
                status = delegation_states.DISPLAY_RUNNING
            elif layer is not None:
                status = layer["status"]
            elif run["status"] == delegation_states.DISPLAY_RUNNING:
                status = delegation_states.DISPLAY_RELAYING
            else:
                status = delegation_states.DISPLAY_QUEUED
            absorbed = [] if own is None else [dict(item, request_id=own["request_id"]) for item in own["children"]]
            ended = [] if own is None else [dict(item, request_id=own["request_id"]) for item in own["ended"]]
            merged.append(dict(
                {key: value for key, value in run.items() if key != "wave"},
                ai=canonical_ai(proposal["agent_id"]),
                model=str(proposal.get("model") or ""),
                effort=own["effort"] if own_active else str(relay_effort(state, proposal) or ""),
                status=status,
                process_phase=own["process_phase"] if own is not None else "",
                last_output_at=own["last_output_at"] if own is not None else "",
                children=[child, *run["children"], *absorbed],
                ended=[*run["ended"], *ended],
                **({"conversation_request_id": own["request_id"]} if own is not None else {}),
                **({"relay_started_at": own["started_at"]} if own_active else {}),
            ))
        return merged

    def has_active_runs(self) -> bool:
        if any(run.get("cleanup_status") not in ("unverified", "unresolved")
               or run.get("children") or run.get("process_phase") for run in self.last_cli_runs or ()):
            return True
        try:
            for slot in self.core.open_slots():
                if slot.tasks or slot.chat_delegations or slot.task_committing:
                    return True
                if any(call["lock"].locked() for call in list(slot.chat_calls.values())):
                    return True
                state = slot.state if isinstance(slot.state, dict) else {}
                if any(item.get("status") in request_states.ACTIVE for item in (*all_runs(state), *all_requests(state))):
                    return True
        except RuntimeError:
            return False
        return False

    def emit_cli_runs(self, runs=None):
        current = self.cli_runs() if runs is None else runs
        previous = self.last_cli_runs
        if previous is not None and current == previous:
            return False
        self.last_cli_runs = deepcopy(current)
        self.core.events.put({"type": "CLI_RUNS", "cli_runs": current if runs is None else deepcopy(current)})
        return True

    def _find_request_slot(self, request_id):
        if not isinstance(request_id, str) or not request_id.strip():
            return None, None
        for slot in self.core.open_slots():
            state = slot.state if isinstance(slot.state, dict) else {}
            for req in all_requests(state):
                if isinstance(req, dict) and req.get("id") == request_id:
                    return slot, req
        return None, None

    def stop_cli(self, request_id, item_id=None):
        return self.core.call(self._stop_cli(request_id, item_id))

    async def _stop_cli(self, request_id, item_id=None):
        slot, req = self._find_request_slot(request_id)
        if slot is None or req is None:
            return {"ok": False, "error": server_text(None, "cli_runs_request_missing", request_id=request_id)}
        _, _, root = self.slot_project_meta(slot)
        if item_id is not None and str(item_id).strip() not in ("", request_id):
            target_id = str(item_id).strip()
            queued_res = await self.parts.chat.stop_chat_delegations_for_request(request_id, target_id, root=root)
            if queued_res is not None:
                return queued_res
            matched = self._batch_items_for_request(root, req).get(target_id)
            if matched is None:
                return {"ok": False, "error": server_text(None, "cli_runs_item_missing", item_id=target_id)}
            return await self.parts.chat.stop_batch_item(matched[0], target_id)
        if req.get("kind") == "task_relay":
            return await self._stop_relay_call(req)
        batch_res = await self.parts.chat.stop_chat_delegations_for_request(request_id, None, root=root)
        owner = (getattr(slot, "pending_owners", {}) or {}).get(request_id) or req.get("process_owner") or {}
        unreaped = isinstance(owner, dict) and owner.get("cleanup_status") in ("running", "unresolved", "unverified")
        active = req.get("status") in request_states.ACTIVE
        if not active and not unreaped and batch_res is not None:
            self.emit_cli_runs()
            if not batch_res.get("ok") and batch_res.get("error"):
                return {"ok": False, "error": batch_res["error"]}
            return {"ok": True}
        run_id = req.get("run_id")
        if not isinstance(run_id, str) or not run_id:
            return {"ok": False, "error": server_text(None, "cli_runs_run_id_missing")}
        with self.core.project_context(slot.root):
            try:
                if req.get("kind") == "task":
                    await self.parts.chat.stop_run_async(run_id, request_id=request_id)
                elif req.get("kind") == "mention":
                    await self.parts.chat.stop_run_async(run_id, resend_unanswered=True)
                else:
                    await self.parts.chat.stop_run_async(run_id)
            except Exception as exc:
                return {"ok": False, "error": str(exc)}
        self.emit_cli_runs()
        if batch_res and not batch_res.get("ok") and batch_res.get("error"):
            return {"ok": False, "error": batch_res["error"]}
        return {"ok": True}

    async def _stop_relay_call(self, req):
        if req.get("status") in request_states.ACTIVE:
            self.stopped_relay_calls.add(req["id"])
            try:
                await self.core.runner.cancel(req["id"])
            except Exception as exc:
                return {"ok": False, "error": str(exc)}
        self.emit_cli_runs()
        return {"ok": True}
