from __future__ import annotations

import asyncio
from pathlib import Path

import psutil

from ...texts import server_text

from ...cli_runner.process import kill_verified_tree, process_created_at, same_process_start
from ...fileio import atomic_json, read_json
from ...identity import canonical_ai
from ...project.rooms_state import find_room
from ...storage import chat_record
from ...task import delegation_states
from .. import state_edit
from ..cli_runs.listing import delegation_item_running
from ..task.delegation_progress import DelegationProgressWatcher, POLL_SECONDS

_CLASS_KEYS = {
    delegation_states.ITEM_DONE: "chat_delegation_done",
    delegation_states.ITEM_BOUNDARY_VIOLATION: "chat_delegation_boundary_violation",
    delegation_states.ITEM_RUN_ERROR: "chat_delegation_run_error",
    delegation_states.ITEM_SKIPPED: "chat_delegation_skipped",
    delegation_states.ITEM_CANCELLED: "chat_delegation_cancelled",
    delegation_states.RESULT_NOT_RUN: "chat_delegation_not_run",
}


def _display_report_path(raw_path: str, root: str | Path | None) -> str:
    text = str(raw_path or "").strip()
    if not text:
        return ""
    if root:
        try:
            rel = Path(text).resolve().relative_to(Path(root).resolve())
            return rel.as_posix()
        except (OSError, ValueError):
            pass
    return text.replace("\\", "/")


def _display_ai(raw_cli: str) -> str:
    try:
        return canonical_ai(raw_cli)
    except ValueError:
        return raw_cli or "AI"


def _collect_delegation_results(entry: dict, batch: dict | None, stop_requests=()) -> list[dict]:
    root = entry.get("root")
    plan_items = {item["id"]: item for item in (entry.get("plan") or {}).get("items") or [] if isinstance(item, dict)}
    batch_items = (batch.get("items") or []) if isinstance(batch, dict) else plan_items.values()
    source_items = [(item, False) for item in batch_items]
    source_items.extend((item, True) for item in entry.get("ai_stopped_before_start", ()))
    results = []
    for item, stopped_before_start in source_items:
        if not isinstance(item, dict):
            continue
        item_id = str(item.get("id") or "")
        fallback = plan_items.get(item_id, {})
        executor = item.get("executor") if isinstance(item.get("executor"), dict) else {}
        raw_cli = str(item.get("cli") or executor.get("cli") or fallback.get("cli") or "").strip()
        cli_name = _display_ai(raw_cli)
        model = str(item.get("model") or executor.get("model") or fallback.get("model") or "").strip()
        item_class = str(item.get("class") or (
            delegation_states.ITEM_CANCELLED if batch is None else delegation_states.RESULT_NOT_RUN
        ))
        user_stopped = batch is None or item_class == delegation_states.ITEM_CANCELLED and (
            entry.get("stop_reason") == "user_stop" or item_id in stop_requests)
        original_id = item_id if stopped_before_start else entry.get("item_ids", {}).get(item_id, item_id)
        ai_stopped = item_class == delegation_states.ITEM_CANCELLED and original_id in entry.get("ai_stop_items", ())
        stop_key = "chat_delegation_ai_stop" if ai_stopped else "chat_delegation_user_stop" if user_stopped else None
        results.append({
            "id": original_id,
            "cli": cli_name,
            "model": model,
            "class": item_class,
            "class_label": server_text(None, _CLASS_KEYS[item_class]) if item_class in _CLASS_KEYS else item_class,
            "report_path": _display_report_path(item.get("report_path") or "", root),
            "summary": server_text(None, stop_key) if stop_key else "",
            **({"ai_stopped": True} if ai_stopped else {}),
        })
    return results


def _format_delegation_result_text(results: list[dict], *, stopped: bool = False) -> str:
    count = len(results)
    header = server_text(None, "chat_delegation_stopped", count=count) if stopped else server_text(None, "chat_delegation_finished", count=count)
    lines = [header]
    for item in results:
        model_part = f" ({item['model']})" if item["model"] else ""
        parts = [f"- {item['id']} · {item['cli']}{model_part} · {item['class_label']}"]
        if item["summary"]:
            parts.append(item["summary"])
        if item["report_path"]:
            parts.append(f"`{item['report_path']}`")
        lines.append(" · ".join(parts))
    return "\n".join(lines)


def _format_followup_prompt(results: list[dict]) -> str:
    count = len(results)
    summaries = []
    for item in results:
        model_part = f" ({item['model']})" if item["model"] else ""
        path_text = item["report_path"] or "없음"
        class_label = (server_text({"ui_language": "ko"}, _CLASS_KEYS[item["class"]])
                       if item["class"] in _CLASS_KEYS else item["class"])
        if item["summary"]:
            stop_key = "chat_delegation_ai_stop" if item.get("ai_stopped") else "chat_delegation_user_stop"
            class_label += ", " + server_text({"ui_language": "ko"}, stop_key)
        summaries.append(f"{item['id']}({item['cli']}{model_part}, {class_label}, "
                         f"보고: {path_text})")
    joined = "; ".join(summaries)
    return f"[위임 결과] 요청한 위임 {count}건이 끝났습니다. 항목: {joined} 보고 파일을 읽고 결과를 사용자에게 보고하세요."


def _read_json_dict(path: Path) -> dict | None:
    data = read_json(path)
    return data if isinstance(data, dict) else None


def _process_alive(pid, expected_created_at=None) -> bool:
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return False
    actual = process_created_at(pid)
    if actual is None:
        return False
    return same_process_start(actual, expected_created_at) if expected_created_at is not None else True


class ChatDelegationBatchMixin:
    @staticmethod
    def terminate_delegation_batch(batch_path: Path) -> list[str]:
        errors = []
        runner = _read_json_dict(batch_path.with_suffix("") / "runner.pid.json")
        if runner and runner.get("pid"):
            runner_created = runner.get("pid_created_at") if runner.get("pid_created_at") is not None else runner.get("created_at")
            if runner_created is None or _process_alive(runner.get("pid"), runner_created):
                res = kill_verified_tree(runner.get("pid"), runner_created)
                if not res.get("ok") and res.get("error"):
                    errors.append(str(res["error"]))
        batch = _read_json_dict(batch_path)
        if batch is None:
            return errors
        changed = False
        for item in batch.get("items") or []:
            if item.get("pid"):
                item_created = item.get("pid_created_at")
                if item_created is None or _process_alive(item.get("pid"), item_created):
                    res = kill_verified_tree(item.get("pid"), item_created)
                    if not res.get("ok") and res.get("error"):
                        errors.append(str(res["error"]))
            if delegation_states.is_item_active(item):
                delegation_states.transition_item(item, delegation_states.ITEM_CANCELLED)
                changed = True
        if not delegation_states.is_batch_terminal(batch):
            delegation_states.transition_batch(batch, delegation_states.BATCH_CANCELLED)
            changed = True
        if changed:
            try:
                atomic_json(batch_path, batch)
            except OSError as err:
                errors.append(str(err))
        return errors

    async def terminate_delegation_batch_async(self, batch_path: Path) -> list[str]:
        pending = self.__dict__.setdefault("_batch_terminations", {})
        task = pending.get(batch_path)
        if task is None:
            task = asyncio.create_task(asyncio.to_thread(self.terminate_delegation_batch, batch_path))
            pending[batch_path] = task
            task.add_done_callback(lambda done: pending.pop(batch_path, None))
        return await asyncio.shield(task)

    def kill_delegation_item(self, pid, created_at) -> dict:
        return kill_verified_tree(pid, created_at)

    async def stop_batch_item(self, batch_path: Path, item_id: str) -> dict:
        request_path = batch_path.with_suffix("") / delegation_states.STOP_REQUESTS_FILENAME
        requests = read_json(request_path)
        if not isinstance(requests, list):
            requests = []
        if item_id not in requests:
            try:
                atomic_json(request_path, [*requests, item_id])
            except OSError as exc:
                return {"ok": False, "error": str(exc)}

        batch = _read_json_dict(batch_path) or {}
        item = next((i for i in batch.get("items") or [] if isinstance(i, dict)
                     and str(i.get("id") or i.get("item_id") or "") == item_id), None)
        if not delegation_states.is_batch_terminal(batch) and delegation_states.is_item_running(item):
            pid = item.get("pid")
            if pid:
                result = await asyncio.to_thread(self.kill_delegation_item, pid, item.get("pid_created_at"))
                if (result.get("error") in (
                    server_text(None, "cli_process_not_found", pid=pid),
                    server_text(None, "cli_created_at_mismatch"),
                ) and type(pid) is int and not psutil.pid_exists(pid)):
                    return {"ok": True}
                return result
        return {"ok": True}

    def emit_chat_delegation_activity(self, entry: dict, event: dict) -> None:
        if event.get("type") == "TOOL_ACTIVITY" and self.core.is_active_slot(entry["root"]):
            self.core.events.put(dict(event))

    async def watch_delegation_batch(self, runtime_dir: Path, batch_path: Path, *, request: dict, emit,
                                     keep_watching=lambda: True, on_items_finished=None, on_poll=None) -> dict | None:
        watcher = DelegationProgressWatcher(
            runtime_dir, request, emit, on_batch_change=self.parts.cli_runs.emit_cli_runs,
            review_batch=batch_path.with_suffix("") if on_poll is not None else None,
        )
        prev_active = None
        while keep_watching():
            await watcher.poll_off_loop()
            if not keep_watching():
                break
            batch = _read_json_dict(batch_path)
            if batch is not None:
                if delegation_states.is_batch_terminal(batch):
                    return batch
                active = sum(1 for i in batch.get("items") or [] if delegation_item_running(i))
                runner = _read_json_dict(batch_path.with_suffix("") / "runner.pid.json")
                runner_created = (
                    runner.get("pid_created_at") if runner.get("pid_created_at") is not None else runner.get("created_at")
                ) if runner else None
                if runner and runner.get("pid") and not _process_alive(runner.get("pid"), runner_created):
                    rechecked = _read_json_dict(batch_path)
                    if rechecked is not None and not delegation_states.is_batch_terminal(rechecked):
                        await self.terminate_delegation_batch_async(batch_path)
                        rechecked = _read_json_dict(batch_path)
                    return rechecked
                if on_items_finished is not None and prev_active is not None and active < prev_active:
                    on_items_finished()
                prev_active = active
            if on_poll is not None:
                on_poll(batch, watcher)
            await asyncio.sleep(POLL_SECONDS)
        return _read_json_dict(batch_path)

    def _record_chat_delegation_notice(self, entry: dict, text: str, **fields) -> bool:
        room_id = entry["room_id"]
        saved = []

        def record(candidate):
            room = find_room(candidate, room_id)
            if room is None or room.get("deleted_at") is not None:
                return state_edit.SKIP
            matched_req = next((r for r in candidate["requests"] if r.get("id") == entry["request_id"]), None)
            candidate["messages"].append(chat_record.notice_message(
                room_id, text, "delegation_result",
                run_id=matched_req.get("run_id") if matched_req else None,
                request_id=matched_req.get("id") if matched_req else None,
                **fields,
            ))
            saved.append(True)

        with self.core.project_context(entry["root"]):
            state_edit.edit(self.core, record, rooms=[room_id])
        return bool(saved)

    def _finalize_chat_delegation_entry(
        self,
        slot,
        entry: dict,
        *,
        batch_path: Path | None = None,
        batch: dict | None = None,
        stopped: bool = False,
    ) -> None:
        if slot is None or entry.get("result_emitted") or entry.get("stop_reason") == "shutdown":
            return
        entry["result_emitted"] = True
        if batch is None and batch_path is not None:
            batch = _read_json_dict(batch_path)
        requested = batch_path and read_json(batch_path.with_suffix("") / delegation_states.STOP_REQUESTS_FILENAME)
        results = _collect_delegation_results(entry, batch, requested if isinstance(requested, list) else ())
        if not results:
            return
        if not self._record_chat_delegation_notice(entry, _format_delegation_result_text(results, stopped=stopped),
                                                   delegation_results=results):
            return
        if stopped or (isinstance(batch, dict) and batch.get("status") == delegation_states.BATCH_CANCELLED):
            return
        req = entry.get("request") or {}
        agent_id = str(req.get("agent_id") or "").strip()
        if not agent_id:
            return
        self.enqueue_chat_followup(
            slot,
            room_id=entry["room_id"],
            agent_id=agent_id,
            model=req.get("model"),
            effort=req.get("effort"),
            text=_format_followup_prompt(results),
        )
