from __future__ import annotations

from ...conversation import request_states
import asyncio
from copy import deepcopy

from ...texts import server_text

from ... import finish_trace
from ...conversation import session_resume
from ...conversation.completion import reply_marker_options
from ...conversation.guide_ledger import select_call
from ...message_rules import marker_list_line
from ...conversation.ai_messages import can_queue, is_incoming_ai_message
from ...conversation.basics import find_message, find_request, find_run, require_message, require_request, require_run
from ...storage.chat_record import deliveries
from ...storage.store import OlderStateDetected
from ...storage.store_settings import get_settings
from ...conversation.delivery import refresh_followup
from ...conversation.routing import new_run
from ...project.rooms_state import find_room, require_room
from .. import state_edit
from ..core import now_iso
from .message_delivery import incoming_target_profile
from .reply_results import _same_turn_messages

HELD_DELIVERY_EVENTS = ("TEXT_DELTA", "TOOL_ACTIVITY", "PROGRESS_TEXT")

class LiveInputControllerMixin:
    def _slot_has_active_run(self, state, room_id, slot):
        runs = {r["id"]: r for r in state["runs"] if r.get("room_id") == room_id}
        entries = getattr(self.core, 'live_inputs', {})
        requests = [*state["requests"], *(e["request"] for e in entries.values())]
        relayed = {q.get("run_id") for q in requests
                   if q.get("room_id") == room_id and q.get("kind") == "task" and q.get("task_relay")}
        for request in requests:
            if (request.get("room_id") != room_id or self.session_slot(request) != slot
                    or request.get("kind") == "task" and request.get("task_relay")):
                continue
            if request.get("status") in request_states.ACTIVE or request["id"] in entries:
                return True
            if request.get("kind") == "task_relay":
                continue
            run = runs.get(request.get("run_id"), {})
            if (run.get("status") in request_states.ACTIVE
                    or run.get("live_input_active") or run.get("live_input_interrupting")):
                return True
        runs = {key: r for key, r in runs.items() if not (r.get("kind") == "task" and key in relayed)}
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
        delivered_ids = {m["id"]: d for m, d in delivered}
        messages = [dict(message, request_id=delivered_ids[message["id"]]["request_id"])
                    if message["id"] in delivered_ids else message
                    for message in state["messages"]]
        return dict(state, messages=messages)

    async def deliver_live_message(self, message_id):
        message = require_message(self.core.state, message_id)
        for item in deliveries(message):
            if item.get("kind", "live") in ("live", "task"):
                await self.deliver_live_target(message_id, item)

    def _live_guide_update(self, prompt_state, request, entry_request, chat):
        if not chat or chat.get("discussion") or request.get("kind") in ("task", "task_relay"):
            return "", None, None
        guide_request = dict(request)
        for key in ("desk_memory_dir", "project_root"):
            if key not in guide_request and key in (entry_request or {}):
                guide_request[key] = entry_request[key]
        options = reply_marker_options(
            prompt_state, guide_request,
            has_chat_delegations=self.has_stoppable_chat_delegations(request["room_id"]),
        )
        if options[0] not in ("chat", "review"):
            return "", None, None
        base_blocks = ((chat["plan"].get("record") or {}).get("blocks", {})
                       if chat["plan"].get("mode") == "resume" else {})
        effective_blocks = session_resume.usage_blocks(base_blocks, chat.get("blocks") or {})
        selected = select_call(
            prompt_state, guide_request, *options,
            structure=chat.get("structure") or "",
            shared_blocks=chat.get("shared_blocks"),
            record={"blocks": effective_blocks},
        )
        header = selected.chat_header(prompt_state, guide_request)
        current_markers = (options[0], frozenset(options[1]))
        marker_line = marker_list_line(*options) if current_markers != chat.get("markers") else ""
        return "\n".join(filter(None, (header, marker_line))), selected.blocks, current_markers

    async def deliver_live_target(self, message_id, item):
        message = require_message(self.core.state, message_id)
        entries = getattr(self.core, 'live_inputs', {})
        entry = entries.get(item.get("request_id"))
        lock = entry["lock"] if entry else asyncio.Lock()
        async with lock:
            request = find_request(self.core.state, item.get("request_id"))
            run = self.find_run(item.get("run_id", message.get("run_id")))
            open_after_turn = (entry is not None and request is not None
                               and request["status"] == request_states.COMPLETED and self._live_input_open(request["id"]))
            if (request is None or request["status"] != request_states.RUNNING and not open_after_turn
                    or run.get("stopped_by_user") or run.get("live_input_interrupting")):
                ended = (request is not None and request["status"] == request_states.COMPLETED and not run.get("stopped_by_user")
                         and not run.get("live_input_interrupting") and not self._live_input_open(request["id"]))
                await self.resend_queued_inputs_async(run["id"], message_id=message_id if ended else None)
                return
            result = dict(status="queued", reason="unsupported", delivery_id=None)
            deliver = getattr(self.core.runner, "deliver", None)
            if deliver is not None and request.get("kind") != "task_relay" and self._live_input_open(request["id"]):
                try:
                    from ...plan.references import prompt_block
                    from ...conversation.prompting import prompt_quotes
                    from ...storage.attachment_prompt import prompt_section
                    from .chat_call import collect_call_attachments
                    collected = collect_call_attachments(
                        self.core, [message], message["room_id"], missing_error_key="chat_attachment_missing")
                    attachments = collected["attachments"] if collected else []
                    attachment_notice = (
                        prompt_section([], request["agent_id"],
                                       collected["quoted_attachment_missing"],
                                       collected["quoted_attachment_overflow"])
                        if collected else ""
                    )
                    prompt_state = self.parts.hub.prompt_state(self.core.state, message["room_id"])
                    quotes, _ = prompt_quotes(prompt_state, message["room_id"], [], message)
                    quote_block = "\n".join(quotes)
                    reference = prompt_block(message) if message.get("input_payload", {}).get("plan_reference") else ""
                    text = "\n\n".join(filter(None, [reference, quote_block, message["text"], attachment_notice]))
                    chat = entry.get("chat") if entry else None
                    new_blocks = new_markers = None
                    if is_incoming_ai_message(message):
                        from ...conversation.prompting import format_incoming_ai_message
                        body = format_incoming_ai_message(
                            message,
                            task_reference=request.get("kind") == "task",
                        )
                        guide_prefix, new_blocks, new_markers = self._live_guide_update(
                            prompt_state, request, entry["request"] if entry else request, chat)
                        text = "\n\n".join(filter(None, [guide_prefix, body, attachment_notice]))
                        result = await deliver(request["id"], text, attachments)
                    else:
                        control = message.get("implementation_control") or {}
                        if control.get("request_id") == request["id"] and control.get("action") == "instruct":
                            text = control["text"]
                            if not self.parts.task_review.active_implementation_task(request["id"], allow_interrupted=True):
                                result = dict(status="queued", reason="task_ended", delivery_id=None)
                            else:
                                result = await deliver(request["id"], text, attachments)
                        else:
                            guide_prefix, new_blocks, new_markers = self._live_guide_update(
                                prompt_state, request, entry["request"] if entry else request, chat)
                            text = "\n\n".join(filter(None, [guide_prefix, text]))
                            result = await deliver(request["id"], text, attachments)
                    if chat and new_blocks is not None and result["status"] in ("same_turn", "next_turn"):
                        chat["blocks"] = dict(chat.get("blocks") or {}, **new_blocks)
                        chat["markers"] = new_markers
                except Exception as err:
                    result = dict(status="queued", reason=str(err) or type(err).__name__, delivery_id=None)
            updated = {}

            def apply_delivery(candidate):
                current = require_message(candidate, message_id)
                if not any(d.get("run_id", current.get("run_id")) == request["run_id"]
                           and d.get("reason") != "stopped_by_user" and d.get("kind", "live") in ("live", "task")
                           for d in deliveries(current, agent_id=request["agent_id"])):
                    return state_edit.SKIP
                self.core.engine.update_delivery(
                    candidate, message_id, dict(result, request_id=request["id"]), agent_id=request["agent_id"])
                updated["ok"] = True

            await state_edit.edit_async(self.core, apply_delivery, rooms=[message["room_id"]])
            if not updated.get("ok"):
                return
            if entry and result["status"] in ("same_turn", "next_turn"):
                entry["interrupted"] = False
                finish_trace.pause(request["id"])
        if updated.get("ok") and is_incoming_ai_message(message):
            saved_incoming = find_message(self.core.state, message_id)
            if saved_incoming:
                await self.sync_incoming_ai_message(saved_incoming)
        if result["status"] == "queued":
            await self.resend_queued_inputs_async(request["run_id"])

    def _resend_context(self, state, run, message_id, after_failure, after_stop=False):
        room = require_room(state, run["room_id"])
        if room.get("deleted_at") is not None:
            return None
        if after_stop:
            if run.get("kind") == "mention" and run.get("stopped_by_user") and run["status"] in (
                    request_states.CANCELLED, request_states.COMPLETED):
                return room, {}
            return None
        if run.get("kind") == "task":
            relays = {q["id"]: q for q in state["requests"] if q.get("run_id") == run["id"]
                      and q.get("kind") == "task_relay" and q.get("status") not in request_states.ACTIVE}
            return (room, relays) if relays else None
        closed = ((request_states.COMPLETED, request_states.FAILED) if after_failure
                  else (request_states.COMPLETED,))
        if ((message_id is None and run["status"] not in closed) or run.get("stopped_by_user")
                or run.get("kind") != "mention"):
            return None
        return room, {}

    def _resend_queued_change(self, run_id, message_id, after_failure, created, *, after_stop=False):
        def resend(candidate):
            created.clear()
            run = require_run(candidate, run_id)
            context = self._resend_context(candidate, run, message_id, after_failure, after_stop)
            if context is None:
                return state_edit.SKIP
            room, relays = context
            latest = {}
            for q in candidate["requests"]:
                if q["run_id"] == run_id and not q.get("process_request_id"):
                    agent = q["agent_id"]
                    if agent not in latest or q["created_at"] > latest[agent]:
                        latest[agent] = q["created_at"]
            for message in candidate["messages"]:
                if (message.get("room_id") != run["room_id"] or message.get("deleted_at") or not can_queue(message)
                        or message_id is not None and message["id"] != message_id):
                    continue
                for item in deliveries(message, run_id=run_id):
                    agent = item.get("agent_id")
                    relay = relays.get(item.get("request_id"))
                    if (item.get("kind", "live") != "live" or item.get("status") != "queued"
                            or relays and relay is None
                            or not after_stop and agent in latest and latest[agent] > message["created_at"]):
                        continue
                    if agent not in created:
                        profiles = ({agent: {key: relay[key] for key in ("model", "effort")}} if relay else
                                    {a: deepcopy(p) for a, p in (run.get("agent_profiles") or {}).items() if a == agent})
                        if is_incoming_ai_message(message):
                            profiles = {agent: incoming_target_profile(
                                candidate, room, message, agent, get_settings(candidate), self.core.profiles)}
                        created[agent] = new_run(room, message["text"], [agent], profiles or None,
                                                 message.get("target"), now_iso(), None)
                        if after_stop:
                            created[agent]["after_user_stop"] = True
                    item.pop("reply_request_id", None)
                    item.update(run_id=created[agent]["id"], kind="new", request_id=None,
                                status="queued", reason="", delivery_id=None)
            if not created:
                return state_edit.SKIP
            candidate["runs"].extend(created.values())
            refresh_followup(candidate, run)

        return resend

    def _start_resent_runs(self, created):
        for resent in created.values():
            self.core.tasks[resent["id"]] = self.core.create_project_task(self.drive(resent["id"]))

    def _has_resendable_input(self, state, run_id, message_id, after_failure):
        run = next((r for r in state["runs"] if r.get("id") == run_id), None)
        if run is None:
            return True
        if self._resend_context(state, run, message_id, after_failure) is None:
            return False
        return any(item.get("kind", "live") == "live" and item.get("status") == "queued"
                   for message in state["messages"]
                   if message.get("room_id") == run["room_id"] and not message.get("deleted_at") and can_queue(message)
                   and (message_id is None or message["id"] == message_id)
                   for item in deliveries(message, run_id=run_id))

    async def resend_queued_inputs_async(self, run_id, message_id=None, after_failure=False):
        run = self.find_run(run_id)
        if self._resend_context(self.core.state, run, message_id, after_failure) is None:
            return
        created = {}
        await state_edit.edit_async(self.core, self._resend_queued_change(run_id, message_id, after_failure, created),
                                    rooms=[run["room_id"]],
                                    needed=lambda state: self._has_resendable_input(state, run_id, message_id, after_failure))
        self._start_resent_runs(created)

    async def _update_live_delivery(self, request, event):
        synced = {}

        def update(candidate):
            message = next((m for m in candidate["messages"]
                            if any(d.get("request_id") == request["id"] and d.get("delivery_id") == event["delivery_id"]
                                   for d in deliveries(m, agent_id=request["agent_id"]))), None)
            if message is None:
                raise ValueError(server_text(None, "chat_delivery_message_missing"))
            if any(d.get("reason") == "stopped_by_user" for d in deliveries(message, agent_id=request["agent_id"])):
                return state_edit.SKIP
            self.core.engine.update_delivery(candidate, message["id"], dict(
                status=event["status"], reason=event.get("reason", ""), delivery_id=event["delivery_id"]),
                agent_id=request["agent_id"])
            if is_incoming_ai_message(message):
                synced["id"] = message["id"]

        await state_edit.edit_async(self.core, update, rooms=[request["room_id"]])
        if synced.get("id"):
            saved_incoming = find_message(self.core.state, synced["id"])
            if saved_incoming:
                await self.sync_incoming_ai_message(saved_incoming)

    async def _record_live_turn(self, request, event, chat):
        entry = getattr(self.core, 'live_inputs', {}).get(request["id"])
        if entry is not None:
            entry["live"] = True
        turn = {}

        def record(candidate):
            run = require_run(candidate, request["run_id"])
            if entry is None or not entry.get("input_closed"):
                run.update(live_input_active=True, live_input_request_id=request["id"])
            delivery_id = event.get("delivery_id")
            if delivery_id is not None and any(
                    d.get("request_id") == request["id"] and d.get("delivery_id") == delivery_id
                    and d.get("status") == "same_turn" for m in candidate["messages"]
                    for d in deliveries(m, agent_id=request["agent_id"])):
                delivery_id = None
            source = require_request(candidate, request["id"])
            after_wait = delivery_id is None and event.get("after_wait") and source["status"] == request_states.COMPLETED
            if delivery_id is not None:
                turn_request = self.core.engine.continue_request(candidate, request["id"], delivery_id)
            elif after_wait:
                turn_request = self.core.engine.continue_after_wait(candidate, request["id"])
            else:
                turn_request = source
            turn.update(request=deepcopy(turn_request), delivery_id=delivery_id, after_wait=after_wait)

        try:
            await state_edit.edit_async(self.core, record, rooms=[request["room_id"]])
        except OlderStateDetected:
            record(self.core.snapshot())
            if turn["request"]["id"] != request["id"]:
                raise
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
        current = find_message(self.core.state, turn_request.get("user_message_id"))
        if current is None:
            delivered = _same_turn_messages(self.core.state, request)
            current = delivered[-1] if delivered else None
        if chat and current:
            turn_chat = deepcopy(chat)
            turn_chat["cursor"] = current["id"]
            room = require_room(self.core.state, request["room_id"])
            previous = session_resume.get_record(room, turn_chat["slot"], turn_chat["model"])
            if previous:
                turn_chat["plan"].update(mode="resume", record=previous)
        else:
            turn_chat = chat
        await self.record_conversation_result(turn_request, event["result"], turn_chat)
        if chat and current:
            room = find_room(self.core.state, request["room_id"])
            saved_record = session_resume.get_record(room, chat["slot"], chat["model"]) if room else None
            if saved_record and saved_record.get("last_request_id") == turn_request["id"]:
                chat["plan"].update(mode="resume", record=deepcopy(saved_record))
                chat["blocks"] = {"board": (chat.get("blocks") or {}).get("board")}
        await self.sync_request_ai_messages(turn_request)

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
            await self._live_turn_saved(request, entry)

    def _register_live_input(self, request, **fields):
        queue = asyncio.Queue()
        entry = dict(request=request, lock=asyncio.Lock(), **fields)
        if not hasattr(self.core, "live_inputs"):
            self.core.live_inputs = {}
        self.core.live_inputs[request["id"]] = entry
        return queue, entry

    def _handle_common_live_event(self, request, entry, event, queue):
        retry = entry.get("marker_retry")
        if retry is not None and event["type"] in ("LIVE_INPUT_DELIVERY", "TURN_COMPLETED"):
            if event["type"] == "TURN_COMPLETED":
                if retry.done():
                    return False
                expected = entry.get("marker_retry_delivery")
                if expected is not None and event.get("delivery_id") != expected:
                    return False
                if expected is None and event.get("after_wait") and not entry.get("marker_retry_same_turn"):
                    return False
                retry.set_result(event["result"])
            return True
        if event["type"] == "LIVE_INPUT_CLOSED":
            reason = event.get("reason")
            if self._mark_live_input_closed(request, entry, reason):
                queue.put_nowait(dict(type="LIVE_INPUT_CLOSED", ended=reason == "process_ended"))
            return True
        if event["type"] == "BACKGROUND_WAIT":
            self._command_wait_changed(request, entry, bool(event.get("active")),
                                       event.get("processes") or (), event.get("commands") or (),
                                       event.get("details") or ())
            return True
        return False

    async def _step_live_queue(self, queue, request, event, handle_event):
        if event is None:
            if queue.empty():
                return True
            queue.put_nowait(None)
            return False
        if event.get("request_id", request["id"]) != request["id"]:
            raise ValueError(server_text(None, "chat_input_request_mismatch"))
        await handle_event(event)
        return False

    async def _consume_live_queue(self, queue, request, handle_event, *, lock=None):
        while True:
            event = await queue.get()
            if lock is not None:
                async with lock:
                    if await self._step_live_queue(queue, request, event, handle_event):
                        break
            elif await self._step_live_queue(queue, request, event, handle_event):
                break

    def _live_input_mode_change(self, request):
        mode = getattr(self.core.runner, "live_input_mode", lambda request_id: "")(request["id"])
        mode = mode if mode in ("same_turn", "next_turn") else ""

        def apply(candidate):
            run = require_run(candidate, request["run_id"])
            if run.get("live_input_mode") == mode:
                return state_edit.SKIP
            run["live_input_mode"] = mode

        return apply

    async def _finish_live_input(self, task, request, entry):
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        self.core.live_inputs.pop(request["id"], None)
        entry.update(input_closed=True, process_ended=True)

    async def _run_with_live_input(self, request, prompt, run_args, chat, hold=None):
        queue, entry = self._register_live_input(request, hold=hold, unsaved=0, saved=0, chat=chat)
        pool = getattr(self.core.runner, "connections", None)
        saving = ("saving", request["id"])
        finish_trace.start_chat(request["id"], run_args[1] if len(run_args) > 1 else None,
                                self._chat_stall_reporter(request))

        def on_event(event):
            if self._handle_common_live_event(request, entry, event, queue):
                return
            if event["type"] == "TURN_COMPLETED":
                if pool:
                    pool.reserve(self.core.root, request["room_id"], saving, request_id=request["id"])
                finish_trace.mark(request["id"], "turn_completed")
                entry["unsaved"] += 1
            if event["type"] in ("LIVE_INPUT_DELIVERY", "TURN_COMPLETED"):
                queue.put_nowait(deepcopy(event))
            elif event["type"] == "PROCESS_STARTED":
                self.on_request_event(request, event, on_save=self._live_input_mode_change(request))
            else:
                self.on_request_event(request, event)

        task = asyncio.create_task(self.core.runner.run(request, prompt, *run_args, on_event))
        entry["task"] = task
        task.add_done_callback(lambda completed: queue.put_nowait(None))
        seen = set()
        failed = True
        deferred = False
        result = None

        async def handle_event(event):
            if event["type"] == "LIVE_INPUT_CLOSED":
                await self._finish_live_input_closed(request, entry, event["ended"])
            elif event["type"] == "LIVE_INPUT_DELIVERY":
                if event["status"] == "next_turn":
                    entry["turn_started_at"] = now_iso()
                    finish_trace.pause(request["id"])
                await self._update_live_delivery(request, event)
            elif entry.get("user_stop"):
                await self._skip_live_turn(request, entry)
            elif event.get("after_wait") or event.get("delivery_id") not in seen:
                await self._save_live_turn(request, entry, event, chat)
                seen.add(event.get("delivery_id"))
            else:
                await self._skip_live_turn(request, entry)

        try:
            await self._consume_live_queue(queue, request, handle_event, lock=entry["lock"])
            result = await task
            entry.update(input_closed=True, process_ended=True)
            if entry.get("user_stop"):
                entry["live"] = True
                failed = False
                return None
            if not seen and any(d.get("request_id") == request["id"] and d["status"] == "next_turn"
                                for m in self.core.state["messages"] for d in deliveries(m)):
                await self._save_live_turn(request, entry, dict(result=result), chat)
                seen.add(None)
            failed = False
            deferred = not seen
            return None if seen else result
        finally:
            try:
                await self._finish_live_input(task, request, entry)
                await self._close_live_input(request, failed, entry, clear_mode=True)

                def clear_mode(candidate):
                    run = require_run(candidate, request["run_id"])
                    if "live_input_mode" not in run:
                        return state_edit.SKIP
                    run.pop("live_input_mode", None)

                def has_mode(state):
                    run = next((r for r in state["runs"] if r.get("id") == request["run_id"]), None)
                    return run is None or "live_input_mode" in run

                await state_edit.edit_async(self.core, clear_mode, rooms=[request["room_id"]], needed=has_mode)
            except OlderStateDetected:
                if failed:
                    raise
            finally:
                if pool:
                    pool.release(saving)
                if not deferred:
                    self._finish_chat_trace(request)
            stopped = bool(entry.get("user_stop"))
            if stopped:
                await self._save_stopped_session(request, chat, task)
            if stopped or (failed and (find_run(self.core.state, request["run_id"]) or {}).get("stopped_by_user")):
                self.parts.task_execution.start_usage_refresh(request)
            if not failed and isinstance(result, dict) and result.get("terminated_processes") and (seen or entry.get("live")):
                await self._record_background_terminated(request, result.get("terminated_processes"))

    async def run_relay_with_live_input(self, request, prompt, profile, runtime_dir, on_turn):
        queue, entry = self._register_live_input(request, unsaved=0, saved=0, relay=True)

        def on_event(event):
            if self._handle_common_live_event(request, entry, event, queue):
                return
            if event["type"] == "TURN_COMPLETED":
                queued = deepcopy(event)
                queued["command_wait"] = bool(entry.get("command_wait"))
                queue.put_nowait(queued)
                return
            self.on_request_event(request, event)

        task = asyncio.create_task(self.core.runner.run(request, prompt, profile, runtime_dir, on_event))
        entry["task"] = task
        task.add_done_callback(lambda completed: queue.put_nowait(None))
        decision_done = False

        async def handle_event(event):
            nonlocal decision_done
            if event["type"] == "LIVE_INPUT_CLOSED":
                await self._finish_live_input_closed(request, entry, event["ended"])
                return
            action = await on_turn(event["result"], bool(event.get("command_wait")))
            if not decision_done and action == "decision":
                decision_done = True
                close_input = getattr(self.core.runner, "close_input", None)
                if callable(close_input):
                    await close_input(request["id"])
                entry["input_closed"] = True

        try:
            await self._consume_live_queue(queue, request, handle_event)
            result = await task
            entry.update(input_closed=True, process_ended=True)
            return result
        finally:
            await self._finish_live_input(task, request, entry)

    async def run_task_with_live_input(self, request, prompt, profile, runtime_dir, root, delegation_watcher=None):
        queue, entry = self._register_live_input(request, interrupted=False)
        loop = asyncio.get_running_loop()

        def start_held():
            entry["held"] = asyncio.ensure_future(self.parts.task_review.deliver_held_controls(request))

        def on_event(event):
            if event["type"] == "LIVE_INPUT_DELIVERY":
                queue.put_nowait(deepcopy(event))
                return
            if event["type"] == "BACKGROUND_WAIT":
                loop.call_soon_threadsafe(self._command_wait_changed, request, entry, bool(event.get("active")),
                                          event.get("processes") or (), event.get("commands") or (),
                                          event.get("details") or ())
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

        async def handle_event(event):
            await self._update_live_delivery(request, event)

        try:
            await self._consume_live_queue(queue, request, handle_event, lock=entry["lock"])
            result = await task
            if entry["interrupted"]:
                error = asyncio.CancelledError()
                error.task_result = result
                error.user_stop = True
                raise error
            if isinstance(result, dict) and result.get("terminated_processes"):
                await self._record_background_terminated(request, result.pop("terminated_processes"))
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
            try:
                await self.sync_request_ai_messages(request)
            except Exception:
                pass
            review.cancel()
            held = entry.get("held")
            if held is not None:
                held.cancel()
            await asyncio.gather(review, *([held] if held is not None else []), return_exceptions=True)
            await self.parts.task_review.close_task_review(entry)
