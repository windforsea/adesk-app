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
    find_request, require_message, require_request, require_run,
)
from ...conversation import completion
from ...conversation.prompt_files import read_section
from ...conversation.routing import new_run
from ...plan.applicant import is_applicant_call, relay_effort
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
        request = find_request(self.core.state, request_id)
        if request and (request.get("kind") != "task" or request["status"] != request_states.RUNNING):
            request = None
        if request and request.get("wave_delegated"):
            run = self.parts.chat.find_run(request["run_id"])
            return request if run["status"] == request_states.RUNNING and not run.get("stopped_by_user") else None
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
            await self._save_implementation_control(message_id, "ignored", server_text(None, "task_control_ended_or_stopping"))
            return
        request = find_request(self.core.state, request_id)
        if not is_applicant_call(self.core.state, target, request):
            await self._save_implementation_control(message_id, "ignored", server_text(None, "task_control_wrong_ai"))
            return
        if control["action"] == "instruct" and target.get("wave_delegated"):
            await self._save_implementation_control(message_id, "ignored", server_text(None, "task_control_wave_unsupported"),
                                                    unbind=True)
            return
        await self._save_implementation_control(message_id, "processing")
        if control["action"] == "stop":
            await self.parts.chat.stop_run_async(target["run_id"])
            await self._save_implementation_control(message_id, "stopped", control["text"])
            return
        wake = self.parts.task_execution.task_stop_waiting.get(target["id"])
        if wake is not None:
            await self._save_implementation_control(message_id, "queued", "stop_wait")
            wake.set()
            return
        def queue(candidate):
            saved = require_message(candidate, message_id)
            item = dict(agent_id=target["agent_id"], run_id=target["run_id"], request_id=target["id"],
                        kind="task", status="queued", reason="unsupported", delivery_id=None)
            saved.setdefault("deliveries", []).append(item)

        await state_edit.edit_async(self.core, queue, rooms=[message["room_id"]])
        await self._deliver_control(message_id, target["id"])

    async def _deliver_control(self, message_id, request_id):
        await self.parts.chat.deliver_live_message(message_id)
        saved = require_message(self.core.state, message_id)
        delivery = next(d for d in saved["deliveries"] if d["request_id"] == request_id)
        status = "ignored" if delivery["reason"] == "task_ended" else delivery["status"]
        await self._save_implementation_control(message_id, status, delivery["reason"])

    async def _expire_held(self, room_id):
        def has_held(state):
            return any(message.get("room_id") == room_id
                       and (message.get("implementation_control") or {}).get("status") == "held"
                       for message in all_messages(state))

        await state_edit.edit_async(self.core, lambda candidate: None if completion.expire_held_controls(candidate, room_id)
                                    else state_edit.SKIP, rooms=[room_id], needed=has_held)

    def _held_instructions(self, request, steps):
        return [m["id"] for m in all_messages(self.core.state)
                if m.get("room_id") == request["room_id"] and not m.get("deleted_at")
                and (m.get("implementation_control") or {}).get("action") == "instruct"
                and m["implementation_control"].get("proposal_id") == request["proposal_id"]
                and m["implementation_control"].get("step_key") in steps
                and m["implementation_control"]["status"] not in (
                    "cancelled", "expired", "processing", "same_turn", "next_turn")
                and not completion.held_control_reason(self.core.state, m["implementation_control"])]

    async def _claim_held(self, request, message_id):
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

        await state_edit.edit_async(self.core, hand_over, rooms=[request["room_id"]])
        return bool(handed)

    async def take_wave_instructions(self, request):
        await self._expire_held(request["room_id"])
        taken = {}
        for message_id in self._held_instructions(request, request["wave_steps"]):
            if await self._claim_held(request, message_id):
                taken[message_id] = require_message(self.core.state, message_id)["implementation_control"]["text"]
        return taken

    async def finish_wave_instructions(self, request, taken, error=None):
        if not taken:
            return
        reason = ""
        if error is not None:
            detail = server_text(None, "task_execution_cancelled") if isinstance(error, asyncio.CancelledError) else error
            reason = server_text(None, "task_control_wave_not_attached", detail=detail)

        def settle(candidate):
            messages = {}
            for message in all_messages(candidate):
                if message.get("id") in taken:
                    messages.setdefault(message["id"], message)
            for message_id in taken:
                saved = messages.get(message_id) or require_message(candidate, message_id)
                if reason:
                    saved["deliveries"] = [d for d in saved["deliveries"] if d.get("request_id") != request["id"]]
                else:
                    next(d for d in saved["deliveries"] if d.get("request_id") == request["id"]).update(
                        status="same_turn", reason="", delivery_id=uuid.uuid4().hex)
                saved["implementation_control"].update(status="ignored" if reason else "same_turn", reason=reason)
            if reason:
                notice_id, created_at = chat_record.new_stamp()
                append_message_item(candidate, dict(id=notice_id, room_id=request["room_id"], sender="ADesk",
                    request_id=None, text=reason, status="completed", created_at=created_at))

        await state_edit.edit_async(self.core, settle, rooms=[request["room_id"]])

    async def deliver_held_controls(self, request):
        try:
            request = require_request(self.core.state, request["id"])
            await self._expire_held(request["room_id"])
            step = request.get("target_step")
            if not request.get("proposal_id") or not step:
                return
            for message_id in self._held_instructions(request, [step]):
                if not self.active_implementation_task(request["id"]):
                    return
                if not await self._claim_held(request, message_id):
                    continue
                await self._deliver_control(message_id, request["id"])
        except Exception as err:
            self.core.events.put(dict(type="ERROR", error=server_text(None, "task_control_held_deliver_failed", detail=err)))

    async def take_task_stop_controls(self, request):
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

        await state_edit.edit_async(self.core, take, rooms=[request["room_id"]])
        return texts

    async def set_task_stop_waiting(self, request, waiting, *, resumed=False):
        def mark(candidate):
            run = require_run(candidate, request["run_id"])
            if waiting:
                run["task_stop_waiting"] = True
            else:
                run.pop("task_stop_waiting", None)
            if resumed:
                run.pop("stopped_by_user", None)

        async with self.core.project_save_lock():
            owner = waiting and request.get("process_owner")
            if owner:
                self.core.pending_owners[request["id"]] = owner
            await state_edit.edit_async(self.core, mark, rooms=[request["room_id"]])
            if owner and self.core.pending_owners.get(request["id"]) is owner:
                self.core.pending_owners.pop(request["id"], None)

    async def _save_implementation_control(self, message_id, status, reason="", *, unbind=False):
        def save(candidate):
            control = require_message(candidate, message_id)["implementation_control"]
            control.update(status=status, reason=reason)
            if unbind:
                control.pop("step_key", None)

        room_id = require_message(self.core.state, message_id)["room_id"]
        await state_edit.edit_async(self.core, save, rooms=[room_id])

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
                    entry["review_run_id"] = await self.start_task_review(request)
        except Exception as err:
            self.core.events.put(dict(type="ERROR", error=server_text(None, "task_control_check_failed", detail=err)))

    async def start_task_review(self, task):
        started = {}

        def start(candidate):
            room = require_room(candidate, task["room_id"])
            proposal = require_proposal(candidate, task["proposal_id"])
            applicant = task["applicant_agent_id"]
            profile = {applicant: dict(model=proposal["model"], effort=relay_effort(candidate, proposal))}
            text = "구현 작업의 진행을 확인하세요."
            notice = chat_record.notice_message(room["id"], text, "task_review", request_id=None, target=applicant)
            run = new_run(room, text, [applicant], profile, applicant, notice["created_at"], None)
            run["task_review_request_id"] = task["id"]
            append_run(candidate, run)
            notice.update(run_id=run["id"], deliveries=[dict(agent_id=applicant, run_id=run["id"], request_id=None,
                                                         kind="new", status="queued", reason="", delivery_id=None)])
            append_message_item(candidate, notice)
            started["run_id"] = run["id"]

        await state_edit.edit_async(self.core, start, rooms=[task["room_id"]])
        run_id = started["run_id"]
        self.core.tasks[run_id] = asyncio.create_task(self.parts.chat.drive(run_id))
        return run_id

    def task_review_prompt(self, request_id, review_id=None):
        task = require_request(self.core.state, request_id)
        entry = getattr(self.core, 'live_inputs', {}).get(request_id)
        recent = self._progress_since_review(request_id, review_id)
        step = "·".join(task.get("wave_steps") or ()) or task.get("target_step")
        scope = f"실행 중 단계: {step}\n" if step else ""
        if task.get("wave_delegated"):
            status = read_section("5_relay.md", "review_wave") + "\n"
        elif entry is None:
            status = read_section("5_relay.md", "review_stopped") + "\n"
        else:
            record = self.core.runner._active_processes.get(request_id, {})
            now = time.monotonic()
            silent = max(0, now - record.get("last_output_at", entry["last_output_at"]))
            elapsed = max(0, now - entry["started_at"])
            status = f"작업 경과 시간: {elapsed / 60:.1f}분\n현재 무출력 시간: {silent:.1f}초\n"
            if entry.get("command_wait"):
                status += self._task_wait_line(entry)
        return (f"[구현 진행 확인]\n대상 작업: {task['id']}\n{scope}{status}"
                "지난 확인 이후 진행 메시지:\n" + "\n".join(recent or ["진행 메시지가 없다."]))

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

        await state_edit.edit_async(self.core, stop, rooms=[self.parts.chat.find_run(run_id)["room_id"]])
        try:
            for request in requests:
                if request["id"] in self.core.runner._active_processes:
                    await self.core.runner.cancel(request["id"])
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
