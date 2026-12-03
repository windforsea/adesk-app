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
    source_items = (batch.get("items") or []) if isinstance(batch, dict) else list(plan_items.values())
    results = []
    for item in source_items:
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
        summary = server_text(None, "chat_delegation_user_stop") if user_stopped else ""
        results.append({
            "id": item_id,
            "cli": cli_name,
            "model": model,
            "class": item_class,
            "class_label": server_text(None, _CLASS_KEYS[item_class]) if item_class in _CLASS_KEYS else item_class,
            "report_path": _display_report_path(item.get("report_path") or "", root),
            "summary": summary,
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
            class_label += ", " + server_text({"ui_language": "ko"}, "chat_delegation_user_stop")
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


def _terminate_batch_sync(batch_path: Path) -> list[str]:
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
        if delegation_states.is_item_active(item):
            if item.get("pid"):
                item_created = item.get("pid_created_at")
                if item_created is None or _process_alive(item.get("pid"), item_created):
                    res = kill_verified_tree(item.get("pid"), item_created)
                    if not res.get("ok") and res.get("error"):
                        errors.append(str(res["error"]))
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


class ChatDelegationBatchMixin:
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

    async def _watch_chat_delegation_batch(self, entry: dict, runtime_dir: Path, batch_path: Path) -> dict | None:
        watcher = DelegationProgressWatcher(
            runtime_dir, entry["request"], lambda event: self.emit_chat_delegation_activity(entry, event),
            on_batch_change=self.parts.cli_runs.emit_cli_runs,
        )
        prev_active = None
        while delegation_states.is_entry_running(entry):
            await watcher.poll_off_loop()
            if not delegation_states.is_entry_running(entry):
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
                        _terminate_batch_sync(batch_path)
                        rechecked = _read_json_dict(batch_path)
                    return rechecked
                if prev_active is not None and active < prev_active:
                    self._drain_chat_delegation_queue(entry["root"], entry["room_id"])
                prev_active = active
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
            message_id, created_at = chat_record.new_stamp()
            candidate["messages"].append(dict(
                id=message_id,
                room_id=room_id,
                run_id=matched_req.get("run_id") if matched_req else None,
                request_id=matched_req.get("id") if matched_req else None,
                sender="ADesk",
                text=text,
                status="completed",
                created_at=created_at,
                purpose="delegation_result",
                system_notice=True,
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
