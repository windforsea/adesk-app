# -*- coding: utf-8 -*-
from __future__ import annotations

from ...conversation import request_states
from ...texts import server_text
import asyncio
from copy import deepcopy

from ...cli_runner.live_input import DEFAULT_INTERRUPT_TIMEOUT_SECONDS
from ...conversation.basics import all_requests, all_runs


def _terminate_job_obj(job):
    if getattr(job, "closed", False):
        return True
    if hasattr(job, "terminate") and callable(job.terminate):
        res = job.terminate()
        return res is not False
    return True


def _close_job_obj(job):
    if hasattr(job, "close") and callable(job.close):
        job.close()


class RoomReapMixin:
    def _collect_room_process_holders(self, room_id):
        runs = [r for r in all_runs(self.core.state) if r.get("room_id") == room_id]
        room_run_ids = {r["id"] for r in runs if r.get("id")}
        requests = [
            req for req in all_requests(self.core.state)
            if req.get("room_id") == room_id or req.get("run_id") in room_run_ids
        ]
        room_run_ids.update(req["run_id"] for req in requests if req.get("run_id"))
        room_request_ids = {req["id"] for req in requests if req.get("id")}

        task_ids = [
            run_id for run_id in list(self.core.tasks)
            if run_id in room_run_ids or (self.parts.chat.find_run(run_id) or {}).get("room_id") == room_id
        ]
        room_run_ids.update(task_ids)

        active_run_ids = list(dict.fromkeys(
            [r["id"] for r in runs if r.get("status") in request_states.ACTIVE]
            + task_ids
            + [req["run_id"] for req in requests if req.get("status") in request_states.ACTIVE and req.get("run_id")]
        ))

        live_inputs = {}
        for req_id, entry in list((getattr(self.core, 'live_inputs', None) or {}).items()):
            req_obj = entry.get("request") if isinstance(entry, dict) else None
            if req_id in room_request_ids or (
                isinstance(req_obj, dict)
                and (req_obj.get("room_id") == room_id or req_obj.get("run_id") in room_run_ids)
            ):
                live_inputs[req_id] = entry
                room_request_ids.add(req_id)
                if isinstance(req_obj, dict) and req_obj.get("run_id"):
                    room_run_ids.add(req_obj["run_id"])

        active_processes = {}
        for req_id, record in list((getattr(self.core.runner, "_active_processes", None) or {}).items()):
            rec = record if isinstance(record, dict) else {}
            live_in = rec.get("live_input") if isinstance(rec.get("live_input"), dict) else {}
            live_req = live_in.get("request") if isinstance(live_in.get("request"), dict) else {}
            owner = rec.get("owner") if isinstance(rec.get("owner"), dict) else {}
            if (
                req_id in room_request_ids
                or rec.get("room_id") == room_id
                or rec.get("run_id") in room_run_ids
                or owner.get("room_id") == room_id
                or live_req.get("room_id") == room_id
                or live_req.get("run_id") in room_run_ids
            ):
                active_processes[req_id] = record
                room_request_ids.add(req_id)

        clients = []
        seen_clients = set()

        def _add_client(candidate_client):
            if candidate_client is not None and id(candidate_client) not in seen_clients:
                seen_clients.add(id(candidate_client))
                clients.append(candidate_client)

        for entry in live_inputs.values():
            if isinstance(entry, dict):
                _add_client(entry.get("client"))
                _add_client(getattr(entry.get("stream"), "client", None))
                _add_client(getattr(entry.get("active"), "client", None))
        for record in active_processes.values():
            if isinstance(record, dict):
                _add_client(record.get("client"))
                _add_client(getattr(record.get("stream"), "client", None))
                live_in = record.get("live_input")
                if isinstance(live_in, dict):
                    _add_client(live_in.get("client"))
                    _add_client(getattr(live_in.get("stream"), "client", None))

        owner_requests = []
        for req in requests:
            owner = self.core.pending_owners.get(req["id"]) or req.get("process_owner") or {}
            if isinstance(owner, dict) and owner.get("cleanup_status") in ("running", "unresolved", "unverified"):
                owner_requests.append(req)

        active_request_ids = list(dict.fromkeys(
            [
                req["id"] for req in requests
                if req.get("status") in request_states.ACTIVE
                or (self.core.pending_owners.get(req["id"]) or req.get("process_owner") or {}).get("cleanup_status") == "running"
            ]
            + list(active_processes.keys())
            + list(live_inputs.keys())
        ))

        has_finished_records = (
            bool(runs or requests)
            and not active_run_ids
            and not task_ids
            and not any(req.get("status") in request_states.ACTIVE for req in requests)
        )
        chat_delegations = [
            entry for entry in getattr(self.core, 'chat_delegations', {}).values()
            if entry.get("room_id") == room_id
        ]
        is_running = bool(
            active_run_ids
            or task_ids
            or chat_delegations
            or any(req.get("status") in request_states.ACTIVE for req in requests)
            or (not has_finished_records and (active_processes or live_inputs or clients))
        )
        has_holders = bool(
            active_run_ids or task_ids or active_processes or live_inputs or clients
            or owner_requests or chat_delegations
        )
        return {
            "room_run_ids": room_run_ids,
            "room_request_ids": room_request_ids,
            "active_run_ids": active_run_ids,
            "task_ids": task_ids,
            "chat_delegations": chat_delegations,
            "active_processes": active_processes,
            "live_inputs": live_inputs,
            "clients": clients,
            "owner_requests": owner_requests,
            "active_request_ids": active_request_ids,
            "is_running": is_running,
            "has_holders": has_holders,
        }

    async def _stop_and_reap_room_processes(self, room_id, holders):
        for run_id in holders["active_run_ids"]:
            if self.parts.chat.find_run(run_id) is not None:
                try:
                    await self.parts.chat.stop_run_async(run_id)
                except Exception as err:
                    self.core.events.put({"type": "ERROR", "error": server_text(None, "project_room_reap_run_stop_failed", room_id=room_id, run_id=run_id, detail=err)})

        remaining_task_ids = list(dict.fromkeys(
            holders["task_ids"] + [
                run_id for run_id in list(self.core.tasks)
                if run_id in holders["room_run_ids"] or (self.parts.chat.find_run(run_id) or {}).get("room_id") == room_id
            ]
        ))
        for run_id in remaining_task_ids:
            task = self.core.tasks.get(run_id)
            if task is not None:
                try:
                    task.cancel()
                    done, _ = await asyncio.wait([task], timeout=DEFAULT_INTERRUPT_TIMEOUT_SECONDS)
                    if not done:
                        raise TimeoutError(server_text(None, "project_room_reap_cancel_timeout"))
                    if not task.cancelled():
                        task.exception()
                except Exception as err:
                    self.core.events.put({"type": "ERROR", "error": server_text(None, "project_room_reap_task_cancel_failed", room_id=room_id, run_id=run_id, detail=err)})
                finally:
                    self.core.tasks.pop(run_id, None)

        after = self._collect_room_process_holders(room_id)
        live_inputs = dict(holders["live_inputs"])
        live_inputs.update(after["live_inputs"])
        active_processes = dict(holders["active_processes"])
        active_processes.update(after["active_processes"])

        live_map = getattr(self.core, 'live_inputs', None)
        for req_id, entry in live_inputs.items():
            if isinstance(live_map, dict):
                live_map.pop(req_id, None)
            if isinstance(entry, dict):
                entry["interrupted"] = True
                queue = entry.get("queue")
                if queue is not None and hasattr(queue, "put_nowait"):
                    try:
                        queue.put_nowait(None)
                    except Exception:
                        pass

        seen_clients = set()
        all_clients = []
        for client in holders["clients"] + after["clients"]:
            if client is not None and id(client) not in seen_clients:
                seen_clients.add(id(client))
                all_clients.append(client)
        for client in all_clients:
            close_fn = getattr(client, "close", None)
            if callable(close_fn):
                try:
                    res = close_fn()
                    if asyncio.iscoroutine(res):
                        await res
                except Exception as err:
                    self.core.events.put({"type": "ERROR", "error": server_text(None, "project_room_reap_client_close_failed", room_id=room_id, detail=err)})

        cancel_req_ids = list(dict.fromkeys(
            holders["active_request_ids"] + after["active_request_ids"] + list(active_processes.keys())
        ))
        cancel_fn = getattr(self.core.runner, "cancel", None)
        runner_active = getattr(self.core.runner, "_active_processes", None)
        for req_id in cancel_req_ids:
            was_in_active = isinstance(runner_active, dict) and req_id in runner_active
            if callable(cancel_fn):
                try:
                    res = cancel_fn(req_id)
                    cancelled = (await res) if asyncio.iscoroutine(res) else res
                    if was_in_active and cancelled is False:
                        self.core.events.put({"type": "ERROR", "error": server_text(None, "project_room_reap_cancel_failed", room_id=room_id, request_id=req_id)})
                except Exception as err:
                    self.core.events.put({"type": "ERROR", "error": server_text(None, "project_room_reap_cancel_error", room_id=room_id, request_id=req_id, detail=err)})

        for req_id, record in active_processes.items():
            released_by_cancel = callable(cancel_fn) and isinstance(runner_active, dict) and req_id not in runner_active
            if isinstance(runner_active, dict):
                runner_active.pop(req_id, None)
            if not isinstance(record, dict):
                continue
            live_in = record.get("live_input")
            if isinstance(live_in, dict):
                live_in["interrupted"] = True
                queue = live_in.get("queue")
                if queue is not None and hasattr(queue, "put_nowait"):
                    try:
                        queue.put_nowait(None)
                    except Exception:
                        pass
            job = record.get("job")
            if job is not None and not released_by_cancel:
                try:
                    if not _terminate_job_obj(job):
                        self.core.events.put({"type": "ERROR", "error": server_text(None, "project_room_reap_job_failed", room_id=room_id, request_id=req_id)})
                except Exception as err:
                    self.core.events.put({"type": "ERROR", "error": server_text(None, "project_room_reap_job_error", room_id=room_id, request_id=req_id, detail=err)})
                finally:
                    try:
                        _close_job_obj(job)
                    except Exception:
                        pass
            proc = record.get("proc")
            if proc is not None and hasattr(proc, "poll") and proc.poll() is None:
                try:
                    proc.kill()
                except Exception as err:
                    self.core.events.put({"type": "ERROR", "error": server_text(None, "project_room_reap_terminate_failed", room_id=room_id, request_id=req_id, detail=err)})

        for err in await self.parts.chat.stop_chat_delegations_for_room(self.core.root, room_id):
            self.core.events.put({"type": "ERROR", "error": server_text(None, "project_room_reap_delegate_failed", room_id=room_id, detail=err)})

        self.core.flush_owners()
        owner_req_map = {}
        for req in holders["owner_requests"] + after["owner_requests"]:
            if req.get("id"):
                owner_req_map[req["id"]] = req
        for req in all_requests(self.core.state):
            if req.get("room_id") == room_id or req.get("run_id") in holders["room_run_ids"]:
                owner = self.core.pending_owners.get(req["id"]) or req.get("process_owner") or {}
                if isinstance(owner, dict) and owner.get("cleanup_status") in ("running", "unresolved", "unverified"):
                    owner_req_map[req["id"]] = req

        reap_fn = getattr(self.core.runner, "_reap_owner", None)
        for req_id, req in owner_req_map.items():
            owner = deepcopy(self.core.pending_owners.get(req_id) or req.get("process_owner") or {})
            if owner.get("cleanup_status") not in ("running", "unresolved", "unverified"):
                continue
            job = owner.pop("job", None) or owner.pop("job_handle", None)
            if job is not None:
                try:
                    if not _terminate_job_obj(job):
                        self.core.events.put({"type": "ERROR", "error": server_text(None, "project_room_reap_job_failed", room_id=room_id, request_id=req_id)})
                except Exception as err:
                    self.core.events.put({"type": "ERROR", "error": server_text(None, "project_room_reap_job_error", room_id=room_id, request_id=req_id, detail=err)})
                finally:
                    try:
                        _close_job_obj(job)
                    except Exception:
                        pass
            if callable(reap_fn):
                try:
                    res = reap_fn(owner, "cancelled")
                    reaped = (await res) if asyncio.iscoroutine(res) else res
                except Exception as err:
                    self.core.events.put({"type": "ERROR", "error": server_text(None, "project_room_reap_owner_failed", room_id=room_id, request_id=req_id, detail=err)})
                    reaped = dict(owner, cleanup_status="unresolved", termination_reason="cancelled")
                else:
                    if not isinstance(reaped, dict) or reaped.get("cleanup_status") != "reaped":
                        status_label = reaped.get("cleanup_status") if isinstance(reaped, dict) else "unknown"
                        self.core.events.put({"type": "ERROR", "error": server_text(None, "project_room_reap_owner_incomplete", room_id=room_id, request_id=req_id, status=status_label)})
            elif callable(cancel_fn) and isinstance(runner_active, dict) and owner.get("pc_id") and owner.get("work_dir"):
                try:
                    self.parts.chat.restore_process(req)
                    res = cancel_fn(req_id)
                    if asyncio.iscoroutine(res):
                        await res
                    reaped = deepcopy(req.get("process_owner") or dict(owner, cleanup_status="reaped"))
                except Exception as err:
                    self.core.events.put({"type": "ERROR", "error": server_text(None, "project_room_reap_owner_failed", room_id=room_id, request_id=req_id, detail=err)})
                    reaped = deepcopy(req.get("process_owner") or dict(owner, cleanup_status="unresolved"))
            else:
                reaped = dict(owner, cleanup_status="reaped", termination_reason="cancelled")
            if isinstance(reaped, dict):
                self.core.pending_owners[req_id] = reaped
        self.core.flush_owners()
