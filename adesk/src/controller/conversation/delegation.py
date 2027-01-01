from __future__ import annotations

import asyncio
from copy import deepcopy
import os
from pathlib import Path
import re
import subprocess
import uuid

from ...conversation.desk_guide import delegate_python
from ...texts import server_text

from adesk.scripts.test_gate import set_app_scope
from ...storage.store_settings import is_test_enabled, setting_value, state_settings
from ...task import delegation_states
from ...fileio import atomic_json, normalize_rel_path
from ...identity import canonical_ai
from .delegation_batch import _read_json_dict

_BATCH_ID_RE = re.compile(r"\b(\d{8}T\d{6}Z-batch-[0-9a-f]{8})\b")
_WINDOWS_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


def _assignment_summary(item: dict, index: int) -> str:
    body = str(item.get("body") or "").strip()
    for line in body.splitlines():
        cleaned = line.strip().lstrip("#").strip()
        if cleaned:
            return cleaned[:120]
    raw_path = str(item.get("path") or "").strip()
    return server_text(None, "chat_delegation_instruction", name=Path(raw_path).name) if raw_path else server_text(None, "chat_delegation_item", index=index)


class ChatDelegationMixin:
    def _delegate_batch_script(self) -> Path:
        return Path(__file__).resolve().parents[3] / "scripts" / "delegate" / "delegate_batch.py"

    def delegate_scripts_dir(self) -> Path:
        return self._delegate_batch_script().parent

    def _chat_delegation_setting(self, key: str, default: int, slot=None) -> int:
        state = slot.state if slot is not None and isinstance(slot.state, dict) else getattr(self.core, 'state', {})
        value = setting_value(state, key, default)
        return value if type(value) is int and value >= 1 else default

    def _build_chat_delegation_plan(self, request: dict, message: dict, requests: list[dict], *, max_parallel: int):
        msg_id = str(message.get("id") or request.get("id") or uuid.uuid4().hex[:8])
        agent_id = str(request.get("agent_id") or "")
        delegator = canonical_ai(agent_id) or agent_id or "AI"
        plan_items, bodies = [], {}
        for index, req_item in enumerate(requests, 1):
            item_id = f"d{index}"
            files = [normalize_rel_path(f) for f in (req_item.get("files") or []) if normalize_rel_path(f)]
            item = {
                "id": item_id,
                "assignment": _assignment_summary(req_item, index),
                "files": files,
                "difficulty": str(req_item.get("difficulty") or "standard"),
            }
            for opt in ("cli", "model", "effort"):
                if req_item.get(opt):
                    item[opt] = str(req_item[opt])
            plan_items.append(item)
            bodies[item_id] = str(req_item.get("body") or req_item.get("path") or item["assignment"])
        plan = {
            "version": 1,
            "task_id": f"chat-{msg_id}",
            "delegator": delegator,
            "max_parallel": max(1, int(max_parallel)),
            "groups": [[item["id"] for item in plan_items]],
            "items": plan_items,
        }
        return plan, bodies

    def _entry_active_item_count(self, entry: dict) -> int:
        status = entry.get("status")
        if status == delegation_states.ENTRY_STARTING:
            return len(entry["plan"].get("items") or [])
        if status != delegation_states.ENTRY_RUNNING:
            return 0
        batch_path_raw = entry.get("batch_path")
        batch = _read_json_dict(Path(batch_path_raw)) if batch_path_raw else None
        if batch is None:
            return len(entry["plan"].get("items") or [])
        if delegation_states.is_batch_terminal(batch):
            return 0
        return sum(1 for i in batch.get("items") or [] if delegation_states.is_item_running(i))

    def _enqueue_chat_delegation(self, request: dict, message: dict | None):
        if not isinstance(message, dict) or message.get("status") != "completed":
            return None
        requests = message.get("delegation_requests")
        if not isinstance(requests, list) or not requests:
            return None
        slot = self.core.slot(self.core.root, create=True)
        room_id, req_id, agent_id = str(request.get("room_id") or ""), str(request.get("id") or ""), str(request.get("agent_id") or "")
        runtime_dir = self.core.store.runtime_dir(Path(slot.root), agent_id, req_id)
        seq = getattr(slot, "_chat_delegation_seq", 0) + 1
        slot._chat_delegation_seq = seq
        entry_id = f"{req_id}:{message.get('id') or seq}"
        limit = self._chat_delegation_setting("delegation_max_running", 5, slot)
        plan, bodies = self._build_chat_delegation_plan(request, message, requests, max_parallel=limit)
        slot.chat_delegations[entry_id] = delegation_states.transition_entry({
            "id": entry_id, "seq": seq, "root": slot.root, "room_id": room_id, "request_id": req_id,
            "request": dict(request), "message_id": str(message.get("id") or ""), "runtime_dir": str(runtime_dir),
            "plan": plan, "bodies": bodies, "batch_path": None, "task": None,
        }, delegation_states.ENTRY_QUEUED)
        pool = getattr(self.core.runner, "connections", None)
        if pool:
            pool.reserve(slot.root, room_id, entry_id, request_id=req_id,
                         session_id=(message.get("chat_session") or {}).get("session_id"))
        self.parts.cli_runs.emit_cli_runs()
        self._drain_chat_delegation_queue(slot.root, room_id)
        return entry_id

    def _drain_chat_delegation_queue(self, root, room_id: str) -> None:
        slot = self.core.slot(root, create=False)
        if slot is None or not slot.chat_delegations:
            return
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return
        limit = self._chat_delegation_setting("delegation_max_running", 5, slot)
        queued, running = [], []
        reserved = 0
        for entry in slot.chat_delegations.values():
            if entry.get("room_id") != room_id:
                continue
            if entry.get("status") == delegation_states.ENTRY_QUEUED:
                queued.append(entry)
            elif delegation_states.is_entry_running(entry):
                running.append(entry)
            elif entry.get("status") == delegation_states.ENTRY_STARTING:
                reserved += self._entry_active_item_count(entry)
        running_active = sum(self._entry_active_item_count(e) for e in running) if queued else 0
        for entry in sorted(queued, key=lambda e: e["seq"]):
            active = reserved + running_active
            if active >= limit:
                break
            entry["plan"]["max_parallel"] = max(1, limit - active)
            delegation_states.transition_entry(entry, delegation_states.ENTRY_STARTING)
            reserved += self._entry_active_item_count(entry)
            entry["task"] = self.core.create_project_task(self._run_chat_delegation_entry(entry), root=slot.root)
        self.parts.cli_runs.emit_cli_runs()

    def spawn_delegate_batch_start(self, cmd: list[str], cwd: Path, env: dict[str, str]):
        return subprocess.run(
            cmd, cwd=str(cwd), env=env, capture_output=True, text=True,
            encoding="utf-8", errors="replace", check=False, creationflags=_WINDOWS_NO_WINDOW,
        )

    def _rebuild_entry_plan(self, entry: dict) -> None:
        items = entry["plan"]["items"]
        bodies, item_ids = {}, {}
        for index, item in enumerate(items, 1):
            local_id, original_id = f"d{index}", item["id"]
            item_ids[local_id] = original_id
            item["id"] = local_id
            bodies[local_id] = entry["bodies"].get(original_id, item["assignment"])
        entry["item_ids"] = item_ids
        entry["plan"]["groups"] = [list(item_ids)]
        entry["bodies"] = bodies

    def delegation_script_env(self, runtime_dir: Path, state: dict) -> dict[str, str]:
        env = os.environ.copy()
        set_app_scope(env, is_test_enabled(state))
        env.pop("ADESK_DELEGATION_PLAN", None)
        env["ADESK_DATA_DIR"] = str(self.core.store.data_dir)
        env["ADESK_DELEGATION_DIR"] = str(Path(runtime_dir) / "delegations")
        env["PYTHONIOENCODING"] = "utf-8"
        return env

    async def run_delegation_start(self, cmd: list[str], cwd: Path, env: dict[str, str], batch_to_terminate):
        start = asyncio.create_task(asyncio.to_thread(self.spawn_delegate_batch_start, cmd, Path(cwd), env))
        try:
            await asyncio.wait({start})
        except asyncio.CancelledError:
            while not start.done():
                try:
                    await asyncio.wait({start})
                except asyncio.CancelledError:
                    continue
            result = None if start.cancelled() or start.exception() else start.result()
            batch_path = batch_to_terminate(result)
            if batch_path is not None:
                await self.terminate_delegation_batch_async(batch_path)
            raise
        return start.result()

    async def start_delegation_batch(self, plan: dict, bodies: dict, *, root, runtime_dir: Path, prefix: str, tag: str,
                                     state=None):
        runtime_dir = Path(runtime_dir)
        plan_path, bodies_dir = runtime_dir / f"{prefix}_plan_{tag}.json", runtime_dir / f"{prefix}_bodies_{tag}"
        bodies_dir.mkdir(parents=True, exist_ok=True)
        atomic_json(plan_path, plan)
        for item_id, body in bodies.items():
            (bodies_dir / f"{item_id}.md").write_text(body, encoding="utf-8")
        if state is None:
            state = getattr(self.core, "state", {})
        env = self.delegation_script_env(runtime_dir, state)
        cmd = [
            delegate_python(), str(self._delegate_batch_script()), "start",
            "--plan", str(plan_path), "--cd", str(root),
            "--bodies", str(bodies_dir), "--scripts-dir", str(self.delegate_scripts_dir()),
        ]

        def started_batch(result) -> Path | None:
            match = _BATCH_ID_RE.search(getattr(result, "stdout", None) or "")
            return runtime_dir / "delegation_batches" / f"{match.group(1)}.json" if match else None

        def existing_batch(result) -> Path | None:
            batch_path = started_batch(result)
            return batch_path if batch_path is not None and batch_path.exists() else None

        result = await self.run_delegation_start(cmd, root, env, existing_batch)
        return started_batch(result), result

    async def _stop_items_requested_while_starting(self, entry: dict, batch_path: Path) -> None:
        for item_id in entry.get("stop_items") or []:
            result = await self.stop_batch_item(batch_path, item_id)
            if not result.get("ok"):
                await self._record_chat_delegation_notice(
                    entry, server_text(None, "chat_delegation_item_stop_failed",
                                       item=item_id, detail=str(result.get("error") or "")))

    async def _run_chat_delegation_entry(self, entry: dict) -> None:
        slot = self.core.slot(entry["root"], create=False)
        runtime_dir, room_id = Path(entry["runtime_dir"]), entry["room_id"]
        try:
            if entry.get("status") == delegation_states.ENTRY_CANCELLED or not entry["plan"]["items"]:
                return
            tag = re.sub(r"[^a-zA-Z0-9_-]", "_", str(entry.get("message_id") or entry["seq"]))[:24]
            state = slot.state if slot is not None and isinstance(slot.state, dict) else self.core.state
            entry["plan"]["executor_usage"] = await self.parts.task_execution.read_executor_usage(state_settings(state))
            entry["plan"]["agents"] = deepcopy(state_settings(state)["agents"])
            self._rebuild_entry_plan(entry)
            entry["plan_written"] = True
            batch_path, result = await self.start_delegation_batch(
                entry["plan"], entry["bodies"], root=entry["root"], runtime_dir=runtime_dir, prefix="chat", tag=tag,
                state=state)
            if entry.get("status") == delegation_states.ENTRY_CANCELLED:
                if batch_path and batch_path.exists():
                    await self.terminate_delegation_batch_async(batch_path)
                return
            output = (result.stderr or ("" if batch_path else result.stdout) or "").strip()
            exit_text = server_text(None, "chat_delegation_exit", returncode=result.returncode)
            if batch_path is None or not batch_path.exists():
                missing = server_text(None, "chat_delegation_batch_missing", path=batch_path) if batch_path else ""
                error = server_text(None, "chat_delegation_start_failed",
                                    detail="\n".join(filter(None, (output, missing, exit_text))))
                await self._record_chat_delegation_notice(entry, error)
                self.core.events.put({"type": "ERROR", "error": error})
                return
            if result.returncode != 0:
                await self._record_chat_delegation_notice(entry, "\n".join(filter(None, (
                    server_text(None, "chat_delegation_start_exit_ignored", exit=exit_text), output))))
            delegation_states.transition_entry(entry, delegation_states.ENTRY_RUNNING, batch_path=str(batch_path))
            self.start_chat_delegation_review(slot, entry)
            self.parts.cli_runs.emit_cli_runs()
            await self._stop_items_requested_while_starting(entry, batch_path)
            final_batch = await self.watch_delegation_batch(
                runtime_dir, batch_path, request=entry["request"],
                emit=lambda event: self.emit_chat_delegation_activity(entry, event),
                keep_watching=lambda: delegation_states.is_entry_running(entry),
                on_items_finished=lambda: self._drain_chat_delegation_queue(entry["root"], room_id),
                on_poll=lambda batch, watcher: self.poll_chat_delegation_review(slot, entry, batch, watcher),
            )
            if entry.get("status") != delegation_states.ENTRY_CANCELLED:
                stopped = entry.get("stop_reason") == "user_stop" or (
                    isinstance(final_batch, dict) and final_batch.get("status") == delegation_states.BATCH_CANCELLED
                )
                await self._finalize_chat_delegation_entry(
                    slot, entry, batch_path=batch_path, batch=final_batch, stopped=stopped,
                )
        except asyncio.CancelledError:
            if entry.get("batch_path") and entry.get("status") != delegation_states.ENTRY_CANCELLED:
                await self.terminate_delegation_batch_async(Path(entry["batch_path"]))
            if entry.get("stop_reason") == "user_stop" and slot is not None:
                b_path = Path(entry["batch_path"]) if entry.get("batch_path") else None
                await self._finalize_chat_delegation_entry(slot, entry, batch_path=b_path, stopped=True)
            raise
        finally:
            if slot is not None:
                self._remove_delegation(slot, entry)
                self.finish_chat_delegation_review(slot, room_id)
            self.parts.cli_runs.emit_cli_runs()
            self._drain_chat_delegation_queue(entry["root"], room_id)

    def queued_chat_delegations_by_request(self, root) -> dict[str, list[dict]]:
        slot = self.core.slot(root, create=False)
        if slot is None:
            return {}
        grouped = {}
        pending = (e for e in slot.chat_delegations.values() if delegation_states.is_entry_pending(e))
        for entry in sorted(pending, key=lambda e: e["seq"]):
            children = grouped.setdefault(entry["request_id"], [])
            for item in entry["plan"].get("items") or []:
                if item["id"] in (entry.get("stop_items") or ()):
                    continue
                children.append({
                    "item_id": f"{entry['id']}#{entry.get('item_ids', {}).get(item['id'], item['id'])}",
                    "cli": str(item.get("cli") or ""),
                    "model": str(item.get("model") or ""), "effort": str(item.get("effort") or ""),
                    "class": delegation_states.ITEM_PENDING, "pid": None,
                    "status": delegation_states.DISPLAY_QUEUED,
                    **({"summary": str(item["assignment"])} if item.get("assignment") else {}),
                })
        return grouped

    async def _cancel_chat_delegation_entry(self, slot, entry: dict) -> list[str]:
        delegation_states.transition_entry(entry, delegation_states.ENTRY_CANCELLED)
        batch_path = entry.get("batch_path")
        errors = await self.terminate_delegation_batch_async(Path(batch_path)) if batch_path else []
        task = entry.get("task")
        if task is not None and not task.done():
            task.cancel()
        else:
            self._remove_delegation(slot, entry)
        return errors

    def _remove_delegation(self, slot, entry):
        slot.chat_delegations.pop(entry["id"], None)
        pool = getattr(self.core.runner, "connections", None)
        if pool and not entry.get("followup"):
            pool.release(entry["id"])

    async def _drop_pending_entry_item(self, slot, entry: dict, target_local: str, *, ai_stop=False) -> bool:
        plan = entry["plan"]
        stopped = entry.setdefault("stop_items", [])
        item_ids = entry.get("item_ids", {})
        item = next((i for i in plan["items"] if item_ids.get(i["id"], i["id"]) == target_local), None)
        if item is None or item["id"] in stopped:
            return False
        if ai_stop:
            entry.setdefault("ai_stop_items", set()).add(target_local)
        if entry.get("plan_written"):
            stopped.append(item["id"])
            remaining = [i for i in plan["items"] if i["id"] not in stopped]
        else:
            if ai_stop:
                entry.setdefault("ai_stopped_before_start", []).append(dict(item, **{"class": delegation_states.ITEM_CANCELLED}))
            plan["items"] = remaining = [i for i in plan["items"] if i["id"] != target_local]
            groups = [[i for i in group if i != target_local] for group in plan.get("groups") or []]
            plan["groups"] = [group for group in groups if group]
            entry["bodies"].pop(target_local, None)
        if not remaining:
            await self._cancel_chat_delegation_entry(slot, entry)
        return True

    async def stop_chat_delegations_for_request(self, request_id: str, item_id: str | None = None, *, root=None,
                                         ai_stop=False) -> dict | None:
        slots = [self.core.slot(root, create=False)] if root is not None else self.core.open_slots()
        matched_any, errors, handled_paths = False, [], set()
        for slot in slots:
            if slot is None:
                continue
            for entry_id, entry in list(slot.chat_delegations.items()):
                if entry.get("request_id") != request_id:
                    continue
                if item_id is not None:
                    if delegation_states.is_entry_pending(entry) and item_id.startswith(f"{entry_id}#"):
                        target_local = item_id[len(entry_id) + 1:]
                        if await self._drop_pending_entry_item(slot, entry, target_local, ai_stop=ai_stop):
                            self.parts.cli_runs.emit_cli_runs()
                            return {"ok": True}
                    continue
                matched_any = True
                entry["stop_reason"] = "user_stop"
                b_path = Path(entry["batch_path"]) if entry.get("batch_path") else None
                if b_path:
                    handled_paths.add(b_path.resolve())
                errors.extend(await self._cancel_chat_delegation_entry(slot, entry))
                await self._finalize_chat_delegation_entry(slot, entry, batch_path=b_path, stopped=True)
            if item_id is None and slot.root:
                req = next((r for r in slot.state.get("requests", []) if r.get("id") == request_id), None)
                if req is not None:
                    for runtime_dir in self.parts.cli_runs.request_runtime_dirs(slot.root, req):
                        batch_dir = Path(runtime_dir) / "delegation_batches"
                        for path in (batch_dir.glob("*.json") if batch_dir.is_dir() else ()):
                            if path.resolve() in handled_paths:
                                continue
                            data = _read_json_dict(path)
                            if data is not None and not delegation_states.is_batch_terminal(data):
                                matched_any = True
                                errors.extend(await self.terminate_delegation_batch_async(path))
        if item_id is not None or not matched_any:
            return None
        self.parts.cli_runs.emit_cli_runs()
        return {"ok": not errors, "error": "; ".join(errors)} if errors else {"ok": True}

    async def _cancel_slot_delegations(self, slot, *, room_id: str | None = None) -> tuple[list[str], list]:
        if slot is None:
            return [], []
        errors, tasks = [], []
        for entry in list(slot.chat_delegations.values()):
            if room_id is not None and entry.get("room_id") != room_id:
                continue
            entry["stop_reason"] = "shutdown"
            task = entry.get("task")
            errors.extend(await self._cancel_chat_delegation_entry(slot, entry))
            if task is not None and not task.done():
                tasks.append(task)
        return errors, tasks

    async def stop_chat_delegations_for_room(self, root, room_id: str) -> list[str]:
        errors, tasks = await self._cancel_slot_delegations(self.core.slot(root, create=False), room_id=room_id)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        return errors

    async def cancel_chat_delegations(self) -> list[asyncio.Task]:
        tasks = []
        for slot in self.core.open_slots():
            _, cancelled = await self._cancel_slot_delegations(slot)
            tasks.extend(cancelled)
        return tasks
