from __future__ import annotations

from ...conversation import request_states
import asyncio
from copy import deepcopy

from ...texts import server_text

from ... import finish_trace
from ...storage.attachments import AttachmentStore
from ...cli_runner.live_input import DEFAULT_INTERRUPT_TIMEOUT_SECONDS
from ...conversation import session_resume
from ...storage.chat_record import deliveries
from ...conversation.delivery import link_live_reply, refresh_followup, requeue_unanswered
from ...conversation.routing import new_run
from ...project.rooms_state import require_room
from .. import state_edit
from ..core import now_iso

HELD_DELIVERY_EVENTS = ("TEXT_DELTA", "TOOL_ACTIVITY", "PROGRESS_TEXT")

class LiveInputControllerMixin:
    def _slot_has_active_run(self, state, room_id, slot):
        runs = {r["id"]: r for r in state["runs"] if r.get("room_id") == room_id}
        entries = getattr(self.core, 'live_inputs', {})
        for request in [*state["requests"], *(e["request"] for e in entries.values())]:
            run = runs.get(request.get("run_id"), {})
            if (request.get("room_id") == room_id and self.session_slot(request) == slot
                    and (request.get("status") in request_states.ACTIVE
                         or run.get("status") in request_states.ACTIVE
                         or run.get("live_input_active") or run.get("live_input_interrupting")
                         or request["id"] in entries)):
                return True
        return any((r.get("status") in request_states.ACTIVE or r.get("live_input_active")
                    or r.get("live_input_interrupting")) and any(
                        self.session_slot(dict((r.get("agent_profiles") or {}).get(agent) or {}, agent_id=agent)) == slot
                        for agent in r.get("participants", [])) for r in runs.values())

    def _live_prompt_state(self, state, run_id, request=None):
        delivered = [(m, d) for m in state["messages"]
                     for d in deliveries(m, run_id=run_id, agent_id=request["agent_id"] if request else None)
                     if d.get("status") in ("same_turn", "next_turn")]
        if not delivered:
            return state
        state = deepcopy(state)
        delivered_ids = {m["id"]: d for m, d in delivered}
        for message in state["messages"]:
            if message["id"] in delivered_ids:
                message["request_id"] = delivered_ids[message["id"]]["request_id"]
        return state

    async def deliver_live_message(self, message_id):
        message = next(m for m in self.core.state["messages"] if m["id"] == message_id)
        for item in deliveries(message):
            if item.get("kind", "live") in ("live", "task"):
                await self.deliver_live_target(message_id, item)

    async def deliver_live_target(self, message_id, item):
        message = next(m for m in self.core.state["messages"] if m["id"] == message_id)
        entries = getattr(self.core, 'live_inputs', {})
        entry = entries.get(item.get("request_id"))
        lock = entry["lock"] if entry else asyncio.Lock()
        async with lock:
            request = next((r for r in self.core.state["requests"]
                            if r["id"] == item.get("request_id")), None)
            run = self.find_run(item.get("run_id", message.get("run_id")))
            open_after_turn = (entry is not None and request is not None
                               and request["status"] == request_states.COMPLETED and self._live_input_open(request["id"]))
            if (request is None or request["status"] != request_states.RUNNING and not open_after_turn
                    or run.get("stopped_by_user") or run.get("live_input_interrupting")):
                ended = (request is not None and request["status"] == request_states.COMPLETED and not run.get("stopped_by_user")
                         and not run.get("live_input_interrupting") and not self._live_input_open(request["id"]))
                self.resend_queued_inputs(run["id"], message_id=message_id if ended else None)
                return
            result = dict(status="queued", reason="unsupported", delivery_id=None)
            deliver = getattr(self.core.runner, "deliver", None)
            if deliver is not None and (request.get("kind") != "task_relay" or self._live_input_open(request["id"])):
                try:
                    attachments = []
                    storage = AttachmentStore(self.core.store.state_path(self.core.root).parent)
                    for item in message.get("attachments", []):
                        path = storage.path(message["room_id"], item)
                        if not path.is_file() or path.stat().st_size != item["size"]:
                            raise ValueError(server_text(None, "chat_attachment_missing"))
                        attachments.append(dict(item, path=str(path)))
                    from ...plan.references import prompt_block
                    from ...conversation.prompting import history_line
                    quoted = message.get("input_payload", {}).get("quoted_message_ids", [])
                    references = [history_line(m, self.core.state) for m in self.core.state["messages"]
                                  if m["id"] in quoted and not m.get("deleted_at")]
                    reference = prompt_block(message) if message.get("input_payload", {}).get("plan_reference") else ""
                    text = "\n\n".join(filter(None, [reference, *references, message["text"]]))
                    control = message.get("implementation_control") or {}
                    if control.get("request_id") == request["id"] and control.get("action") == "instruct":
                        text = control["text"]
                        if not self.parts.task_review.active_implementation_task(request["id"], allow_interrupted=True):
                            result = dict(status="queued", reason="task_ended", delivery_id=None)
                        else:
                            result = await deliver(request["id"], text, attachments)
                    else:
                        result = await deliver(request["id"], text, attachments)
                except Exception as err:
                    result = dict(status="queued", reason=str(err) or type(err).__name__, delivery_id=None)
            current = next(m for m in self.core.state["messages"] if m["id"] == message_id)
            if not any(d.get("run_id", current.get("run_id")) == request["run_id"] and d.get("kind", "live") in ("live", "task")
                       for d in deliveries(current, agent_id=request["agent_id"])):
                return
            state_edit.edit(self.core, lambda candidate: self.core.engine.update_delivery(
                candidate, message_id, dict(result, request_id=request["id"]), agent_id=request["agent_id"]),
                rooms=[current["room_id"]])
            if entry and result["status"] in ("same_turn", "next_turn"):
                entry["interrupted"] = False
                finish_trace.pause(request["id"])
        if result["status"] == "queued":
            self.resend_queued_inputs(request["run_id"])

    def resend_queued_inputs(self, run_id, message_id=None, after_failure=False):
        run = self.find_run(run_id)
        room = require_room(self.core.state, run["room_id"])
        if room.get("deleted_at") is not None:
            return
        closed = ((request_states.COMPLETED, request_states.FAILED) if after_failure
                  else (request_states.COMPLETED,))
        relays = {}
        if run.get("kind") == "task":
            relays = {q["id"]: q for q in self.core.state["requests"] if q.get("run_id") == run_id
                      and q.get("kind") == "task_relay" and q.get("status") not in request_states.ACTIVE}
            if not relays:
                return
        elif ((message_id is None and run["status"] not in closed) or run.get("stopped_by_user")
                or run.get("kind") != "mention"):
            return
        created = {}

        def resend(candidate):
            for message in candidate["messages"]:
                if (message.get("room_id") != run["room_id"] or message.get("deleted_at")
                        or message_id is not None and message["id"] != message_id):
                    continue
                for item in deliveries(message, run_id=run_id):
                    agent = item.get("agent_id")
                    relay = relays.get(item.get("request_id"))
                    if (item.get("kind", "live") != "live" or item.get("status") != "queued"
                            or relays and relay is None or any(
                            q["run_id"] == run_id and q["agent_id"] == agent and q["created_at"] > message["created_at"]
                            and not q.get("process_request_id") for q in candidate["requests"])):
                        continue
                    if agent not in created:
                        profiles = ({agent: {key: relay[key] for key in ("model", "effort")}} if relay else
                                    {a: deepcopy(p) for a, p in (run.get("agent_profiles") or {}).items() if a == agent})
                        created[agent] = new_run(room, message["text"], [agent], profiles or None,
                                                 message.get("target"), now_iso(), None)
                    item.pop("reply_request_id", None)
                    item.update(run_id=created[agent]["id"], kind="new", request_id=None,
                                status="queued", reason="", delivery_id=None)
            if not created:
                return state_edit.SKIP
            candidate["runs"].extend(created.values())
            refresh_followup(candidate, next(r for r in candidate["runs"] if r["id"] == run_id))

        state_edit.edit(self.core, resend, rooms=[run["room_id"]])
        for resent in created.values():
            self.core.tasks[resent["id"]] = self.core.create_project_task(self.drive(resent["id"]))

    def _update_live_delivery(self, request, event):
        message = next((m for m in self.core.state["messages"]
                        if any(d.get("request_id") == request["id"] and d.get("delivery_id") == event["delivery_id"]
                               for d in deliveries(m, agent_id=request["agent_id"]))), None)
        if message is None:
            raise ValueError(server_text(None, "chat_delivery_message_missing"))
        state_edit.edit(self.core, lambda candidate: self.core.engine.update_delivery(candidate, message["id"], dict(
            status=event["status"], reason=event.get("reason", ""), delivery_id=event["delivery_id"]),
            agent_id=request["agent_id"]), rooms=[message["room_id"]])

    async def _record_live_turn(self, request, event, chat):
        entry = getattr(self.core, 'live_inputs', {}).get(request["id"])
        if entry is not None:
            entry["live"] = True
        turn = {}

        def record(candidate):
            run = next(r for r in candidate["runs"] if r["id"] == request["run_id"])
            if entry is None or not entry.get("input_closed"):
                run.update(live_input_active=True, live_input_request_id=request["id"])
            delivery_id = event.get("delivery_id")
            if delivery_id is not None and any(
                    d.get("request_id") == request["id"] and d.get("delivery_id") == delivery_id
                    and d.get("status") == "same_turn" for m in candidate["messages"]
                    for d in deliveries(m, agent_id=request["agent_id"])):
                delivery_id = None
            source = next(r for r in candidate["requests"] if r["id"] == request["id"])
            after_wait = delivery_id is None and event.get("after_wait") and source["status"] == request_states.COMPLETED
            if delivery_id is not None:
                turn_request = self.core.engine.continue_request(candidate, request["id"], delivery_id)
            elif after_wait:
                turn_request = self.core.engine.continue_after_wait(candidate, request["id"])
            else:
                turn_request = source
            turn.update(request=turn_request, delivery_id=delivery_id, after_wait=after_wait)

        state_edit.edit(self.core, record, rooms=[request["room_id"]])
        turn_request, delivery_id, after_wait = turn["request"], turn["delivery_id"], turn["after_wait"]
        if entry is not None:
            entry["turn_request_id"] = turn_request["id"]
            if any(d.get("request_id") == request["id"] and d.get("status") == "next_turn"
                   and not d.get("reply_request_id") for m in self.core.state["messages"] for d in deliveries(m)):
                entry["turn_started_at"] = now_iso()
            elif delivery_id is not None or after_wait:
                entry["turn_started_at"] = None
        turn_request = dict(request, **turn_request)
        if delivery_id is not None or after_wait:
            turn_request.pop("process_owner", None)
        current = next((m for m in self.core.state["messages"] if m["id"] == turn_request.get("user_message_id")), None)
        if current is None:
            delivered = [m for m in self.core.state["messages"]
                         if any(d.get("request_id") == request["id"] and d.get("status") == "same_turn"
                                for d in deliveries(m, agent_id=request["agent_id"]))]
            current = delivered[-1] if delivered else None
        if chat and current:
            chat = deepcopy(chat)
            chat["cursor"] = current["id"]
            room = require_room(self.core.state, request["room_id"])
            previous = session_resume.get_record(room, chat["slot"], chat["model"])
            if previous:
                chat["plan"].update(mode="resume", record=previous)
        await self.record_conversation_result(turn_request, event["result"], chat)

    def _chat_stall_reporter(self, request):
        root = request.get("project_root") or self.core.root

        def report(stage, idle, stack):
            self.core.store.records.error(
                "chat_finish_stall",
                f"request_id={request['id']} run_id={request.get('run_id')} 마지막 단계: {stage} "
                f"· {round(idle)}초 동안 다음 단계 없음\n루프 스택:\n{stack}",
                project_root=root)
        return report

    async def _save_live_turn(self, request, entry, event, chat):
        entry["saving"] = True
        try:
            await self._record_live_turn(request, event, chat)
        finally:
            self._live_turn_saved(request, entry)

    async def _run_with_live_input(self, request, prompt, run_args, chat, hold=None):
        queue = asyncio.Queue()
        entry = dict(request=request, lock=asyncio.Lock(), hold=hold, unsaved=0, saved=0)
        if not hasattr(self.core, 'live_inputs'):
            self.core.live_inputs = {}
        self.core.live_inputs[request["id"]] = entry
        finish_trace.start_chat(request["id"], run_args[1] if len(run_args) > 1 else None,
                                self._chat_stall_reporter(request))

        def on_event(event):
            retry = entry.get("marker_retry")
            if retry is not None and event["type"] in ("LIVE_INPUT_DELIVERY", "TURN_COMPLETED"):
                if event["type"] == "TURN_COMPLETED" and not retry.done():
                    retry.set_result(event["result"])
                return
            if event["type"] == "LIVE_INPUT_CLOSED":
                self._live_input_closed(request, entry, event.get("reason"))
                return
            if event["type"] == "BACKGROUND_WAIT":
                self._command_wait_changed(request, entry, bool(event.get("active")),
                                           event.get("processes") or (), event.get("commands") or ())
                return
            if event["type"] == "TURN_COMPLETED":
                finish_trace.mark(request["id"], "turn_completed")
                entry["unsaved"] += 1
            if event["type"] == "PROCESS_STARTED":
                mode = getattr(self.core.runner, "live_input_mode", lambda request_id: "")(request["id"])
                state_edit.edit(self.core, lambda candidate: next(r for r in candidate["runs"] if r["id"] == request["run_id"])
                                .update(live_input_mode=mode if mode in ("same_turn", "next_turn") else ""),
                                rooms=[request["room_id"]])
            if event["type"] in ("LIVE_INPUT_DELIVERY", "TURN_COMPLETED"):
                queue.put_nowait(deepcopy(event))
            else:
                self.on_request_event(request, event)

        task = asyncio.create_task(self.core.runner.run(request, prompt, *run_args, on_event))
        entry["task"] = task
        task.add_done_callback(lambda completed: queue.put_nowait(None))
        seen = set()
        failed = True
        deferred = False
        result = None
        try:
            while True:
                event = await queue.get()
                async with entry["lock"]:
                    if event is None:
                        if queue.empty():
                            break
                        queue.put_nowait(None)
                        continue
                    if event.get("request_id", request["id"]) != request["id"]:
                        raise ValueError(server_text(None, "chat_input_request_mismatch"))
                    if event["type"] == "LIVE_INPUT_DELIVERY":
                        if event["status"] == "next_turn":
                            entry["turn_started_at"] = now_iso()
                            finish_trace.pause(request["id"])
                        self._update_live_delivery(request, event)
                    elif event.get("after_wait") or event.get("delivery_id") not in seen:
                        await self._save_live_turn(request, entry, event, chat)
                        seen.add(event.get("delivery_id"))
                    else:
                        self._skip_live_turn(request, entry)
            result = await task
            entry.update(input_closed=True, process_ended=True)
            if not seen and any(d.get("request_id") == request["id"] and d["status"] == "next_turn"
                                for m in self.core.state["messages"] for d in deliveries(m)):
                await self._save_live_turn(request, entry, dict(result=result), chat)
                seen.add(None)
            failed = False
            deferred = not seen
            return None if seen else result
        finally:
            try:
                if not task.done():
                    task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                self.core.live_inputs.pop(request["id"], None)
                entry.update(input_closed=True, process_ended=True)
                self._close_live_input(request, failed, entry)
                state_edit.edit(self.core, lambda candidate: next(r for r in candidate["runs"] if r["id"] == request["run_id"])
                                .pop("live_input_mode", None), rooms=[request["room_id"]])
            finally:
                if not deferred:
                    self._finish_chat_trace(request)
            if seen and not failed and isinstance(result, dict) and result.get("terminated_processes"):
                self._record_background_terminated(request, result.get("terminated_processes"))

    async def run_relay_with_live_input(self, request, prompt, profile, runtime_dir, on_turn):
        queue = asyncio.Queue()
        entry = dict(request=request, lock=asyncio.Lock(), unsaved=0, saved=0, relay=True)
        if not hasattr(self.core, "live_inputs"):
            self.core.live_inputs = {}
        self.core.live_inputs[request["id"]] = entry

        def on_event(event):
            retry = entry.get("marker_retry")
            if retry is not None and event["type"] in ("LIVE_INPUT_DELIVERY", "TURN_COMPLETED"):
                if event["type"] == "TURN_COMPLETED" and not retry.done():
                    retry.set_result(event["result"])
                return
            if event["type"] == "LIVE_INPUT_CLOSED":
                self._live_input_closed(request, entry, event.get("reason"))
                return
            if event["type"] == "BACKGROUND_WAIT":
                self._command_wait_changed(request, entry, bool(event.get("active")),
                                           event.get("processes") or (), event.get("commands") or ())
                return
            if event["type"] == "TURN_COMPLETED":
                queued = deepcopy(event)
                queued["command_wait"] = bool(entry.get("command_wait"))
                queue.put_nowait(queued)
                return
            if event["type"] == "LIVE_INPUT_DELIVERY":
                queue.put_nowait(deepcopy(event))
                return
            if event["type"] == "PROCESS_STARTED":
                mode = getattr(self.core.runner, "live_input_mode", lambda request_id: "")(request["id"])
                self._set_live_mode(request, mode if mode in ("same_turn", "next_turn") else "")
            self.on_request_event(request, event)

        task = asyncio.create_task(self.core.runner.run(request, prompt, profile, runtime_dir, on_event))
        entry["task"] = task
        task.add_done_callback(lambda completed: queue.put_nowait(None))
        decision_done = False
        try:
            while True:
                event = await queue.get()
                if event is None:
                    if queue.empty():
                        break
                    queue.put_nowait(None)
                    continue
                if event.get("request_id", request["id"]) != request["id"]:
                    raise ValueError(server_text(None, "chat_input_request_mismatch"))
                if event["type"] == "LIVE_INPUT_DELIVERY":
                    async with entry["lock"]:
                        self._update_live_delivery(request, event)
                elif event["type"] == "TURN_COMPLETED":
                    if decision_done:
                        continue
                    async with entry["lock"]:
                        action = await on_turn(event["result"], bool(event.get("command_wait")))
                        if action != "ignored":
                            state_edit.edit(self.core, lambda candidate: None if link_live_reply(
                                candidate, request, event.get("delivery_id")) else state_edit.SKIP,
                                rooms=[request["room_id"]])
                        if action == "decision":
                            decision_done = True
                            close_input = getattr(self.core.runner, "close_input", None)
                            if callable(close_input):
                                await close_input(request["id"])
                            entry["input_closed"] = True
                            self._end_relay_input(request)
            result = await task
            entry.update(input_closed=True, process_ended=True)
            return result
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            self.core.live_inputs.pop(request["id"], None)
            entry.update(input_closed=True, process_ended=True)
            self._end_relay_input(request)

    def _set_live_mode(self, request, mode):
        def change(candidate):
            run = next((r for r in candidate["runs"] if r["id"] == request["run_id"]), None)
            if run is None:
                return state_edit.SKIP
            if mode:
                run["live_input_mode"] = mode
            elif run.pop("live_input_mode", None) is None:
                return state_edit.SKIP
        state_edit.edit(self.core, change, rooms=[request["room_id"]])

    def _end_relay_input(self, request):
        self._set_live_mode(request, "")
        state_edit.edit(self.core, lambda candidate: None if requeue_unanswered(candidate, request)
                        else state_edit.SKIP, rooms=[request["room_id"]])

    async def run_task_with_live_input(self, request, prompt, profile, runtime_dir, root, delegation_watcher=None):
        queue = asyncio.Queue()
        entry = dict(request=request, lock=asyncio.Lock(), interrupted=False)
        if not hasattr(self.core, 'live_inputs'):
            self.core.live_inputs = {}
        self.core.live_inputs[request["id"]] = entry
        loop = asyncio.get_running_loop()

        def start_held():
            entry["held"] = asyncio.ensure_future(self.parts.task_review.deliver_held_controls(request))

        def on_event(event):
            if event["type"] == "LIVE_INPUT_DELIVERY":
                queue.put_nowait(deepcopy(event))
                return
            if event["type"] == "BACKGROUND_WAIT":
                loop.call_soon_threadsafe(self._command_wait_changed, request, entry, bool(event.get("active")),
                                          event.get("processes") or (), event.get("commands") or ())
                return
            self.on_request_event(request, event)
            if event["type"] in HELD_DELIVERY_EVENTS and not entry.get("held_started"):
                entry["held_started"] = True
                loop.call_soon_threadsafe(start_held)

        task = asyncio.create_task(self.parts.plan_steps.run_task_progress(
            request, prompt, profile, runtime_dir, on_event, root, delegation_watcher))
        from time import monotonic
        entry.update(task=task, started_at=monotonic(), last_output_at=monotonic())
        review = asyncio.create_task(self.parts.task_review.monitor_task_review(request, entry))
        task.add_done_callback(lambda completed: queue.put_nowait(None))
        failure = None
        result = None
        try:
            while True:
                event = await queue.get()
                async with entry["lock"]:
                    if event is None:
                        if queue.empty():
                            break
                        queue.put_nowait(None)
                        continue
                    if event.get("request_id", request["id"]) != request["id"]:
                        raise ValueError(server_text(None, "chat_input_request_mismatch"))
                    self._update_live_delivery(request, event)
            result = await task
            if entry["interrupted"]:
                error = asyncio.CancelledError()
                error.task_result = result
                error.user_stop = True
                raise error
            if isinstance(result, dict) and result.get("terminated_processes"):
                self._record_background_terminated(request, result.pop("terminated_processes"))
            return result
        except BaseException as err:
            failure = err
            raise
        finally:
            if not task.done():
                task.cancel()
            try:
                await task
            except BaseException as err:
                if failure is not None and getattr(err, "session_id", None):
                    failure.session_id = err.session_id
            self.core.live_inputs.pop(request["id"], None)
            review.cancel()
            held = entry.get("held")
            if held is not None:
                held.cancel()
            await asyncio.gather(review, *([held] if held is not None else []), return_exceptions=True)
            await self.parts.task_review.close_task_review(entry)

    async def _interrupt_task_run(self, run_id, request_id=None):
        stop_waiting = self.parts.task_execution.task_stop_waiting
        waiting = next((r for r in self.core.state["requests"] if r["id"] in stop_waiting
                        and r.get("run_id") == run_id and request_id in (None, r["id"])), None)
        if waiting is not None:
            return "cancel", waiting
        interrupted, request = await self._interrupt_live_run(run_id, request_id)
        if not interrupted:
            return "cancel", request
        task = self.core.tasks.get(run_id)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + DEFAULT_INTERRUPT_TIMEOUT_SECONDS
        while task is not None and not task.done():
            if request["id"] in self.parts.task_execution.task_stop_waiting:
                return "waiting", request
            if loop.time() >= deadline:
                return "cancel", request
            await asyncio.sleep(0.02)
        return "ended", request

    async def _interrupt_live_run(self, run_id, request_id=None):
        entry = next((e for e in getattr(self.core, 'live_inputs', {}).values()
                      if e["request"]["run_id"] == run_id and request_id in (None, e["request"]["id"])), None)
        request = entry["request"] if entry else next((r for r in self.core.state["requests"]
            if r["run_id"] == run_id and r["status"] == request_states.RUNNING and request_id in (None, r["id"])), None)
        interrupt = getattr(self.core.runner, "interrupt", None)
        if request is None or interrupt is None:
            return False, request
        request["stopped_by_user"] = True
        async with (entry["lock"] if entry and request.get("kind") == "task" else asyncio.Lock()):
            state_edit.edit(self.core, lambda candidate: next(r for r in candidate["runs"] if r["id"] == run_id)
                            .update(live_input_interrupting=True), rooms=[request["room_id"]])
            try:
                result = await asyncio.wait_for(interrupt(request["id"], stop=True), timeout=getattr(
                    self.core.runner, "interrupt_timeout", DEFAULT_INTERRUPT_TIMEOUT_SECONDS))
                if result["interrupted"]:
                    if entry:
                        entry["interrupted"] = True
                    state_edit.edit(self.core, lambda candidate: next(r for r in candidate["runs"] if r["id"] == run_id)
                                    .update(stopped_by_user=True), rooms=[request["room_id"]])
                    return True, request
            except Exception:
                pass
        return False, request
