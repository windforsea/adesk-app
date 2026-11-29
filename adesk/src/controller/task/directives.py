from __future__ import annotations

from ...conversation import request_states
from ...texts import server_text
import asyncio
from datetime import datetime, timezone
import time
import uuid

from ...storage import chat_record
from ...conversation.basics import (
    all_messages, all_requests, append_message_item, append_run,
    require_message, require_request, require_run,
)
from ...conversation import completion
from ...conversation.routing import new_run
from ...plan.applicant import is_applicant_call
from ...plan.proposals_state import require_proposal
from ...project.rooms_state import require_room
from ...storage.store_settings import setting_value
from .. import state_edit


class TaskReviewPart:
    PART_DEPENDENCIES = ("chat", "task_execution")

    def __init__(self, core, parts):
        self.core = core
        self.parts = parts
        self._task_review_cursors = {}

    def _active_implementations(self, room_id):
        return (r for r in reversed(all_requests(self.core.state))
                if r.get("kind") == "task" and r.get("status") == request_states.RUNNING
                and r.get("room_id") == room_id
                and self.active_implementation_task(r["id"], allow_interrupted=True))

    def implementation_for_chat(self, request):
        return next((r for r in self._active_implementations(request["room_id"])
                     if is_applicant_call(self.core.state, r, request)), None)

    def active_implementation_task(self, request_id, *, allow_interrupted=False):
        request = next((r for r in all_requests(self.core.state) if r["id"] == request_id
                        and r.get("kind") == "task" and r["status"] == request_states.RUNNING), None)
        entry = getattr(self.core, 'live_inputs', {}).get(request_id)
        if (request and request_id in self.parts.task_execution.task_stop_waiting
                and self.parts.chat.find_run(request["run_id"])["status"] == request_states.RUNNING
                and not request.get("stopped_by_user")):
            return request
        if (request and entry and (allow_interrupted or not entry.get("interrupted"))
                and not entry["task"].done() and self.parts.chat.find_run(request["run_id"])["status"] == request_states.RUNNING):
            return request
        return None

    async def apply_implementation_controls(self, request_id):
        message = next((m for m in reversed(all_messages(self.core.state))
                        if m.get("request_id") == request_id and not m.get("progress")), None)
        control = (message or {}).get("implementation_control")
        if not control or control["status"] != "pending":
            return
        message_id = message["id"]
        target = self.active_implementation_task(control["request_id"], allow_interrupted=control["action"] == "instruct")
        if target is None:
            self._save_implementation_control(message_id, "ignored", server_text(None, "task_control_ended_or_stopping"))
            return
        request = next((r for r in all_requests(self.core.state) if r["id"] == request_id), None)
        if not is_applicant_call(self.core.state, target, request):
            self._save_implementation_control(message_id, "ignored", server_text(None, "task_control_wrong_ai"))
            return
        self._save_implementation_control(message_id, "processing")
        if control["action"] == "stop":
            await self.parts.chat.stop_run_async(target["run_id"])
            self._save_implementation_control(message_id, "stopped", control["text"])
            return
        wake = self.parts.task_execution.task_stop_waiting.get(target["id"])
        if wake is not None:
            self._save_implementation_control(message_id, "queued", "stop_wait")
            wake.set()
            return
        def queue(candidate):
            saved = require_message(candidate, message_id)
            item = dict(agent_id=target["agent_id"], run_id=target["run_id"], request_id=target["id"],
                        kind="task", status="queued", reason="unsupported", delivery_id=None)
            saved.setdefault("deliveries", []).append(item)

        state_edit.edit(self.core, queue, rooms=[message["room_id"]])
        await self.parts.chat.deliver_live_message(message_id)
        saved = require_message(self.core.state, message_id)
        delivery = next(d for d in saved["deliveries"] if d["request_id"] == target["id"])
        status = "ignored" if delivery["reason"] == "task_ended" else delivery["status"]
        self._save_implementation_control(message_id, status, delivery["reason"])

    async def deliver_held_controls(self, request):
        try:
            request = require_request(self.core.state, request["id"])
            state_edit.edit(self.core, lambda candidate: None if completion.expire_held_controls(candidate, request["room_id"])
                            else state_edit.SKIP, rooms=[request["room_id"]])
            step = request.get("target_step")
            if not request.get("proposal_id") or not step:
                return
            held = [m["id"] for m in all_messages(self.core.state)
                    if m.get("room_id") == request["room_id"] and not m.get("deleted_at")
                    and (m.get("implementation_control") or {}).get("action") == "instruct"
                    and m["implementation_control"].get("proposal_id") == request["proposal_id"]
                    and m["implementation_control"].get("step_key") == step
                    and m["implementation_control"]["status"] not in (
                        "cancelled", "expired", "processing", "same_turn", "next_turn")
                    and not completion.held_control_reason(self.core.state, m["implementation_control"])]
            for message_id in held:
                if not self.active_implementation_task(request["id"]):
                    return
                handed = []

                def hand_over(candidate):
                    saved = require_message(candidate, message_id)
                    if saved["implementation_control"]["status"] in ("cancelled", "expired"):
                        return state_edit.SKIP
                    saved["implementation_control"].update(status="processing", reason="",
                                                           request_id=request["id"], run_id=request["run_id"])
                    saved["deliveries"] = [d for d in saved.get("deliveries", []) if d.get("kind") != "task"]
                    saved["deliveries"].append(dict(agent_id=request["agent_id"], run_id=request["run_id"],
                                                    request_id=request["id"], kind="task", status="queued",
                                                    reason="unsupported", delivery_id=None))
                    handed.append(message_id)

                state_edit.edit(self.core, hand_over, rooms=[request["room_id"]])
                if not handed:
                    continue
                await self.parts.chat.deliver_live_message(message_id)
                saved = require_message(self.core.state, message_id)
                delivery = next(d for d in saved["deliveries"] if d["request_id"] == request["id"])
                status = "ignored" if delivery["reason"] == "task_ended" else delivery["status"]
                self._save_implementation_control(message_id, status, delivery["reason"])
        except Exception as err:
            self.core.events.put(dict(type="ERROR", error=server_text(None, "task_control_held_deliver_failed", detail=err)))

    def take_task_stop_controls(self, request):
        texts = []

        def take(candidate):
            for message in all_messages(candidate):
                control = message.get("implementation_control") or {}
                if (message.get("deleted_at") or message.get("room_id") != request["room_id"]
                        or control.get("action") != "instruct" or control.get("request_id") != request["id"]
                        or control.get("status") not in ("pending", "queued")
                        or control.get("proposal_id") != request.get("proposal_id")
                        or control.get("step_key") != request.get("target_step")):
                    continue
                texts.append(control["text"])
                control.update(status="next_turn", reason="stop_resume")
                message["deliveries"] = [d for d in message.get("deliveries", [])
                                         if d.get("request_id") != request["id"]]
                message["deliveries"].append(dict(agent_id=request["agent_id"], run_id=request["run_id"],
                    request_id=request["id"], kind="task", status="next_turn", reason="stop_resume",
                    delivery_id=uuid.uuid4().hex))
            return None if texts else state_edit.SKIP

        state_edit.edit(self.core, take, rooms=[request["room_id"]])
        return texts

    def set_task_stop_waiting(self, request, waiting, *, resumed=False):
        owner = waiting and request.get("process_owner")
        if owner:
            self.core.pending_owners[request["id"]] = owner
        def mark(candidate):
            run = require_run(candidate, request["run_id"])
            if waiting:
                run["task_stop_waiting"] = True
            else:
                run.pop("task_stop_waiting", None)
            if resumed:
                run.pop("stopped_by_user", None)

        state_edit.edit(self.core, mark, rooms=[request["room_id"]])
        if owner:
            self.core.pending_owners.pop(request["id"], None)

    def _save_implementation_control(self, message_id, status, reason=""):
        def save(candidate):
            message = require_message(candidate, message_id)
            message["implementation_control"].update(status=status, reason=reason)

        room_id = require_message(self.core.state, message_id)["room_id"]
        state_edit.edit(self.core, save, rooms=[room_id])

    async def monitor_task_review(self, request, entry):
        last_review_at = time.monotonic()
        try:
            while self.active_implementation_task(request["id"], allow_interrupted=True):
                seconds = setting_value(self.core.state, "task_review_interval_seconds", 1800)
                await asyncio.sleep(min(1, seconds) if seconds else 1)
                if not self.active_implementation_task(request["id"], allow_interrupted=True):
                    return
                if entry.get("interrupted"):
                    continue
                seconds = setting_value(self.core.state, "task_review_interval_seconds", 1800)
                if not seconds or time.monotonic() - last_review_at < seconds:
                    continue
                previous = entry.get("review_run_id")
                if previous is None or previous not in self.core.tasks:
                    last_review_at = time.monotonic()
                    entry["review_run_id"] = self.start_task_review(request)
        except Exception as err:
            self.core.events.put(dict(type="ERROR", error=server_text(None, "task_control_check_failed", detail=err)))

    def start_task_review(self, task):
        started = {}

        def start(candidate):
            room = require_room(candidate, task["room_id"])
            proposal = require_proposal(candidate, task["proposal_id"])
            applicant = task["applicant_agent_id"]
            profile = {applicant: {key: proposal[key] for key in ("model", "effort")}}
            message_id, now = chat_record.new_stamp()
            text = "구현 작업의 진행을 확인하세요."
            run = new_run(room, text, [applicant], profile, applicant, now, None)
            run["task_review_request_id"] = task["id"]
            append_run(candidate, run)
            append_message_item(candidate, dict(
                id=message_id, room_id=room["id"], run_id=run["id"], request_id=None,
                sender="ADesk", text=text, target=applicant, status="completed", created_at=now,
                purpose="task_review", system_notice=True,
                deliveries=[dict(agent_id=applicant, run_id=run["id"], request_id=None,
                                 kind="new", status="queued", reason="", delivery_id=None)]))
            started["run_id"] = run["id"]

        state_edit.edit(self.core, start, rooms=[task["room_id"]])
        run_id = started["run_id"]
        self.core.tasks[run_id] = asyncio.create_task(self.parts.chat.drive(run_id))
        return run_id

    def task_review_prompt(self, request_id, review_id=None):
        task = require_request(self.core.state, request_id)
        entry = getattr(self.core, 'live_inputs', {}).get(request_id)
        recent = self._progress_since_review(request_id, review_id)
        step = task.get("target_step")
        scope = f"실행 중 단계: {step}\n" if step else ""
        if entry is None:
            status = "현재 상태: 사용자가 단계를 중지했습니다. 구현 지시를 보내면 같은 세션으로 이어서 진행합니다.\n"
        else:
            record = self.core.runner._active_processes.get(request_id, {})
            now = time.monotonic()
            silent = max(0, now - record.get("last_output_at", entry["last_output_at"]))
            elapsed = max(0, now - entry["started_at"])
            status = f"작업 경과 시간: {elapsed / 60:.1f}분\n현재 무출력 시간: {silent:.1f}초\n"
            if entry.get("command_wait"):
                status += self._task_wait_line(entry)
        return (f"[구현 진행 확인]\n대상 작업: {task['id']}\n{scope}{status}"
                "지난 확인 이후 진행 메시지:\n" + "\n".join(recent or ["진행 메시지가 없습니다."]))

    def _task_wait_line(self, entry):
        parts = []
        try:
            started = datetime.fromisoformat(str(entry.get("wait_started_at") or ""))
            parts.append(f"{int(max(0, (datetime.now(timezone.utc) - started).total_seconds()) // 60)}분")
        except ValueError:
            pass
        names = ", ".join(entry.get("wait_processes") or [])
        if names:
            parts.append(names)
        return "구현 AI 상태: " + " · ".join(["턴을 끝내고 남은 명령 대기 중", *parts]) + "\n"

    def _progress_since_review(self, request_id, review_id=None, limit=5):
        items = [m for m in self.core.progress_buffer.get(request_id, []) if not m.get("system_notice")]
        cursors = self.__dict__.setdefault("_task_review_cursors", {})
        for key in [k for k in cursors if k not in self.core.progress_buffer]:
            cursors.pop(key)
        cursor = cursors.get(request_id) or {}
        seen = cursor.get("before") if review_id and cursor.get("review_id") == review_id else cursor.get("seen")
        start = next((i + 1 for i, m in enumerate(items) if m["id"] == seen), 0)
        cursors[request_id] = dict(review_id=review_id, before=seen, seen=items[-1]["id"] if items else seen)
        lines = []
        for item in items[start:]:
            if lines and lines[-1][0] == item["text"]:
                lines[-1][1] += 1
            else:
                lines.append([item["text"], 1])
        texts = [text if count == 1 else f"{text} ({count}회 반복)" for text, count in lines]
        omitted = len(texts) - limit
        return ([f"(앞선 {omitted}줄 생략)"] if omitted > 0 else []) + texts[-limit:]

    async def close_task_review(self, entry):
        run_id = entry.get("review_run_id")
        task = self.core.tasks.get(run_id)
        if task is None:
            return
        requests = [r for r in all_requests(self.core.state) if r["run_id"] == run_id]
        if requests and all(r["status"] not in request_states.ACTIVE for r in requests):
            return
        def stop(candidate):
            self.core.engine.stop(candidate, run_id)
            require_run(candidate, run_id)["stopped_by_user"] = True

        state_edit.edit(self.core, stop, rooms=[self.parts.chat.find_run(run_id)["room_id"]])
        try:
            for request in requests:
                if request["id"] in self.core.runner._active_processes:
                    await self.core.runner.cancel(request["id"])
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
