from __future__ import annotations

from ...conversation import request_states
from collections import OrderedDict
from copy import deepcopy
from datetime import datetime, timezone
import math
from pathlib import Path
from stat import S_ISREG
import time

from ...conversation.basics import all_requests, all_runs, find_run
from ...fileio import read_json
from ...identity import canonical_ai
from ...plan.applicant import is_applicant_call
from ...plan.proposals_state import all_proposals
from ...project.rooms_state import all_rooms
from ...storage.store_settings import get_settings
from ...task import delegation_states
from ...texts import server_text
from ..task.wave_run import WAVE_REPORT_NAME


def delegation_item_running(item) -> bool:
    return delegation_states.is_item_running(item)


PHASE_CLEANUP = "cleanup"
PHASE_COMMAND_WAIT = "command_wait"
PHASE_ANSWERING = "answering"
_TASK_KINDS = ("task", "task_board", "task_relay")
OUTPUT_EMIT_SECONDS = 30.0
WAVE_DELEGATE = "delegate"
WAVE_VERIFY = "verify"
WAVE_REPORT = "report"
WAVE_POLL_SECONDS = 1.0
MAX_BATCH_FILES = 256
ENDED_ITEM_CLASSES = frozenset({
    delegation_states.ITEM_DONE, delegation_states.ITEM_RUN_ERROR, delegation_states.ITEM_BOUNDARY_VIOLATION,
    delegation_states.ITEM_SKIPPED, delegation_states.ITEM_CANCELLED,
})


def _item_cli(item):
    executor = item.get("executor") if isinstance(item.get("executor"), dict) else {}
    return str(executor.get("cli") or item.get("cli") or "")


def _wait_view(live):
    return PHASE_COMMAND_WAIT, str(live.get("wait_started_at") or ""), dict(
        processes=list(live.get("wait_processes") or []), commands=list(live.get("wait_commands") or []))


def _wave_phase(runtime_dirs):
    if any((folder / WAVE_REPORT_NAME).exists() for folder in runtime_dirs):
        return WAVE_REPORT
    if any((folder / "verification" / "output.txt").exists() for folder in runtime_dirs):
        return WAVE_VERIFY
    return WAVE_DELEGATE


class CliRunsPart:
    PART_DEPENDENCIES = ("chat",)

    def __init__(self, core, parts):
        self.core = core
        self.parts = parts
        self.last_cli_runs = []
        self.stopped_relay_calls = set()
        self._output_times = {}
        self._batch_files = OrderedDict()
        self._waves = {}
        self._wave_timer = False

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
        entries = getattr(self.core, 'live_inputs', {})
        pending_owners = getattr(self.core, 'pending_owners', {}) or {}
        views = {}
        built = {}
        for request in all_requests(state):
            if not isinstance(request, dict) or not request.get("id"):
                continue
            phase, since, wait = self._request_process_view(state, request, entries)
            request_id = request["id"]
            if request_id not in built:
                built[request_id] = self._build_delegations(self.core.root, request)
            delegations = [dict({key: child.get(key, "") for key in ("item_id", "cli", "model", "effort", "status")},
                                **({"summary": child["summary"]} if child.get("summary") else {}))
                           for child in built[request_id][0]]
            if not phase and not delegations and request.get("status") not in request_states.ACTIVE:
                continue
            owner = pending_owners.get(request["id"]) or request.get("process_owner") or {}
            views[request["id"]] = dict(
                started_at=self._request_started_at(request, owner if isinstance(owner, dict) else {}, since),
                process_phase=phase, **wait, **({"delegations": delegations} if delegations else {}))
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
                dirs.append(self.core.store.runtime_dir(root, agent_id, req_id))
            except Exception:
                pass
        return dirs

    def _batch_items_for_request(self, root, request):
        return self._scan_batch_items(root, request)[0]

    def _scan_batch_items(self, root, request):
        merged, latest = {}, {}
        for runtime_dir in self.request_runtime_dirs(root, request):
            batch_dir = Path(runtime_dir) / "delegation_batches"
            try:
                paths = []
                for path in batch_dir.glob("*.json"):
                    try:
                        info = path.stat()
                    except FileNotFoundError:
                        continue
                    if S_ISREG(info.st_mode):
                        version = info.st_mtime_ns, info.st_size, info.st_ino
                        paths.append((version[0], path.name, path, version))
            except OSError:
                continue
            for _, _, path, version in sorted(paths):
                data = self._read_batch_file(path, version)
                if not isinstance(data, dict) or not isinstance(data.get("items"), list):
                    continue
                terminal = delegation_states.is_batch_terminal(data)
                for item in data["items"]:
                    if not isinstance(item, dict):
                        continue
                    item_id = str(item.get("id") or item.get("item_id") or "")
                    if not item_id:
                        continue
                    latest[item_id] = path, item
                    if not terminal:
                        merged[item_id] = path, item
        return merged, latest

    def _read_batch_file(self, path, version):
        cached = self._batch_files.get(path)
        if cached and cached[0] == version:
            self._batch_files.move_to_end(path)
            return cached[1]
        data = read_json(path)
        if data is not None:
            self._batch_files[path] = version, data
            self._batch_files.move_to_end(path)
            if len(self._batch_files) > MAX_BATCH_FILES:
                self._batch_files.popitem(last=False)
        else:
            self._batch_files.pop(path, None)
        return data

    def _build_delegations(self, root, request):
        active, latest = self._scan_batch_items(root, request)
        children = []
        for _, item in active.values():
            item_class = item.get("class")
            if item_class == delegation_states.ITEM_RUNNING:
                child_status = delegation_states.DISPLAY_ENDED if item.get("ended_at") else delegation_states.DISPLAY_RUNNING
            elif item_class == delegation_states.ITEM_PENDING:
                child_status = delegation_states.DISPLAY_QUEUED
            else:
                continue
            executor = item.get("executor") if isinstance(item.get("executor"), dict) else {}
            created = item.get("pid_created_at")
            started = (datetime.fromtimestamp(created, timezone.utc).isoformat()
                       if child_status == delegation_states.DISPLAY_RUNNING and isinstance(created, (int, float)) else "")
            children.append(dict(
                item_id=str(item.get("id") or item.get("item_id") or ""),
                cli=_item_cli(item),
                model=str(executor.get("model") or item.get("model") or ""),
                effort=str(executor.get("effort") or item.get("effort") or ""),
                **{"class": str(item_class)},
                pid=item.get("pid"),
                status=child_status,
                **({"started_at": started} if started else {}),
                **({"summary": str(item["assignment"])} if item.get("assignment") else {}),
            ))
        children.extend(self.parts.chat.queued_chat_delegation_children(root, str(request.get("id") or "")))
        ended = [dict(item_id=item_id, cli=_item_cli(item), **{"class": str(item.get("class"))})
                 for item_id, (_, item) in latest.items()
                 if item.get("class") in ENDED_ITEM_CLASSES
                 and not delegation_states.is_item_active(active.get(item_id, (None, None))[1])]
        return children, ended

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
        runs = []
        seen_requests = set()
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
                    built = self._build_delegations(root, req)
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
            runs.extend(self._merge_relay_runs(state, entries))
        times = self._output_times
        for key in [key for key in times if key not in listed]:
            times.pop(key, None)
        self._waves = waves
        self._watch_waves()
        return runs

    def _merge_relay_runs(self, state, entries):
        waiting_run_ids = {
            run.get("id") for run in all_runs(state)
            if run.get("task_stop_waiting")
        }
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
                effort=own["effort"] if own_active else str(proposal.get("effort") or ""),
                status=status,
                process_phase=own["process_phase"] if own is not None else "",
                last_output_at=own["last_output_at"] if own is not None else "",
                children=[child, *run["children"], *absorbed],
                ended=[*run["ended"], *ended],
                **({"conversation_request_id": own["request_id"]} if own is not None else {}),
                **({"relay_started_at": own["started_at"]} if own_active else {}),
            ))
        return merged

    def emit_cli_runs(self, runs=None):
        current = deepcopy(self.cli_runs() if runs is None else runs)
        previous = self.last_cli_runs
        if previous is not None and current == previous:
            return False
        self.last_cli_runs = current
        self.core.events.put({"type": "CLI_RUNS", "cli_runs": deepcopy(current)})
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
            queued_res = self.parts.chat.stop_chat_delegations_for_request(request_id, target_id, root=root)
            if queued_res is not None:
                return queued_res
            matched = self._batch_items_for_request(root, req).get(target_id)
            if matched is None:
                return {"ok": False, "error": server_text(None, "cli_runs_item_missing", item_id=target_id)}
            return await self.parts.chat.stop_batch_item(matched[0], target_id)
        if req.get("kind") == "task_relay":
            return await self._stop_relay_call(req)
        batch_res = self.parts.chat.stop_chat_delegations_for_request(request_id, None, root=root)
        active = req.get("status") in request_states.ACTIVE
        if not active and batch_res is not None:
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
