# -*- coding: utf-8 -*-
from __future__ import annotations

from ...conversation import request_states
import asyncio
from copy import deepcopy
import inspect
import traceback
import weakref

from ...texts import server_text

from ...conversation import is_human_message
from ...conversation.basics import find_request, find_run, require_run
from ...storage.chat_record import deliveries
from ...storage.store_settings import get_settings, state_settings
from ...cli_runner.live_input import DEFAULT_INTERRUPT_TIMEOUT_SECONDS
from ...conversation.desk_memory import prepare_memory_dir
from ...conversation.desk_guide import prepare_memory_guide
from ...identity import CLI_NAMES, canonical_ai
from ...project.room_recipient import card_group, card_profile
from ...project.rooms_state import find_room, require_room, set_active_room_id
from ...executor.model_availability import AvailabilityCache
from .. import state_edit
from ..core import now_iso
from .background_notice import RunsBackgroundMixin
from .call_close import ChatCloseMixin
from .chat_call import RunsChatCallMixin, _ChatCall
from .delegation import ChatDelegationMixin
from .delegation_batch import ChatDelegationBatchMixin
from .delegation_review import ChatDelegationReviewMixin
from .input_bridge import LiveInputControllerMixin
from .process_restore import ProcessRestoreMixin
from .progress_buffer import ProgressBufferMixin
from .quote_sources import reuse_or_resolve_quotes
from .reply_results import RunsResultsMixin
from .session_discard import SessionDiscardMixin
from .sessions import ChatSessionMixin
from .worktree_requests import ChatWorktreeRequestsMixin


class ChatPart(
    RunsChatCallMixin,
    RunsResultsMixin,
    RunsBackgroundMixin,
    LiveInputControllerMixin,
    ChatCloseMixin,
    ProcessRestoreMixin,
    ChatDelegationMixin,
    ChatDelegationBatchMixin,
    ChatDelegationReviewMixin,
    ChatSessionMixin,
    SessionDiscardMixin,
    ProgressBufferMixin,
    ChatWorktreeRequestsMixin,
):
    PART_DEPENDENCIES = (
        "chat_discussion", "cli_runs", "plan_records", "plan_review", "plan_steps",
        "hub", "rooms", "task_execution", "task_review", "usage", "worktrees",
    )

    def __init__(self, core, parts):
        self.core = core
        self.parts = parts
        self.init_session_usage()
        self._slot_indexes = weakref.WeakKeyDictionary()
    def prepare_memory(self, request):
        memory_dir = prepare_memory_dir(self.core.store.data_dir, get_settings(self.core.state))
        request["desk_memory_dir"] = str(memory_dir) if memory_dir else ""

    def _assert_run_allowed(self):
        blocked = self.parts.worktrees.run_blocked(self.core.root)
        if blocked:
            raise ValueError(blocked)

    def send_message(self, payload):
        return self.core.call(self._send_message(payload))

    async def _send_message(self, payload):
        self.core.assert_ready()
        payload = dict(payload)
        payload.setdefault("mode", "mention")
        room = find_room(self.core.state, payload.get("room_id"))
        if room is None:
            raise ValueError(server_text(None, "chat_room_missing"))
        if room.get("deleted_at") is not None:
            raise ValueError(server_text(None, "chat_send_room_deleted"))
        self.parts.hub.assert_input_allowed(room)
        self._assert_run_allowed()
        attachment_ids = payload.get("attachment_ids", [])
        existing = next((m for m in self.core.state["messages"] if payload.get("client_message_id")
                         and m.get("client_message_id") == payload["client_message_id"]), None)
        self.check_plan_reference(payload, room["id"], existing)
        if "quoted_message_ids" in payload:
            payload["quoted_messages"] = await reuse_or_resolve_quotes(
                self.core, payload, existing, self.parts.hub.prompt_state)
        room_id = room["id"]
        target = payload.get("target")
        latest_room = find_room(self.core.state, room_id) or room
        recipient = latest_room.get("recipient") or {}
        if "card" in payload:
            card = payload["card"]
            if not isinstance(card, str) or card and (not isinstance(target, str)
                                                      or not card_group(target.split("(", 1)[0], card)):
                raise ValueError(server_text(None, "project_recipient_card_unsupported"))
        else:
            card = recipient.get("card", "") if target == recipient.get("target") else ""
        card_profiles = {}
        if card and target not in (payload.get("agent_profiles") or {}):
            agent = next((a for a in state_settings(self.core.state)["agents"] if a["identity"] == target), None)
            profile = card_profile(agent, card) if agent else None
            cli = CLI_NAMES[canonical_ai(target)]
            if profile and AvailabilityCache(self.core.store.data_dir / "model-availability.json").judge(
                    cli, profile["model"], profile["effort"]) is not False:
                card_profiles[target] = profile
        saved_info = {}

        def apply(candidate):
            saved_info.clear()
            current_room = find_room(candidate, room_id)
            if current_room is None:
                raise ValueError(server_text(None, "chat_room_missing"))
            if current_room.get("deleted_at") is not None:
                raise ValueError(server_text(None, "chat_send_room_deleted"))
            self.parts.hub.assert_input_allowed(current_room)
            self._assert_run_allowed()
            current_existing = next((m for m in candidate["messages"] if payload.get("client_message_id")
                                     and m.get("client_message_id") == payload["client_message_id"]), None)
            resolved_attachments = []
            if current_existing is not None:
                if attachment_ids and current_existing.get("deleted_at"):
                    raise ValueError(server_text(None, "chat_attachment_deleted"))
                if attachment_ids != [a["id"] for a in current_existing.get("attachments", [])]:
                    raise ValueError(server_text(None, "chat_message_attachment_conflict"))
            elif attachment_ids or "attachment_ids" in payload:
                resolved_attachments = self.parts.rooms.attachment_store().resolve_pending(candidate, room_id, attachment_ids)
            send_payload = dict(payload)
            if "agent_profiles" not in send_payload:
                if current_existing is not None and current_existing.get("input_payload", {}).get("agent_profiles") is not None:
                    send_payload["agent_profiles"] = deepcopy(current_existing["input_payload"]["agent_profiles"])
            previous_message_ids = {m["id"] for m in candidate["messages"]}
            set_active_room_id(candidate, room_id)
            run = self.core.engine.start(candidate, send_payload, profile_overrides=card_profiles)
            if current_existing is None:
                from ..task.relay import waiting_task_context
                context = waiting_task_context(candidate, room_id)
                if context:
                    candidate["messages"][-1]["task_resume"] = context
            if run is not None and run.get("kind") != "task" and current_existing is None:
                saved_room = require_room(candidate, room_id)
                conversations = [r for r in candidate["runs"] if r["room_id"] == room_id
                                 and r.get("kind") != "task" and r["status"] in request_states.ACTIVE]
                saved_room["participants"] = list(dict.fromkeys(
                    agent for active in conversations for agent in active.get("participants", [])))
                for active in conversations:
                    for agent in active.get("participants", []):
                        if agent in (active.get("agent_profiles") or {}):
                            saved_room.setdefault("agent_profiles", {})[agent] = deepcopy(active["agent_profiles"][agent])
            new_humans = [m for m in candidate["messages"]
                          if m["id"] not in previous_message_ids and is_human_message(m)]
            if new_humans:
                calls = set()
                for human in new_humans:
                    for delivery in deliveries(human):
                        request = find_request(candidate, delivery.get("request_id"))
                        if request is None:
                            linked = require_run(candidate, delivery["run_id"])
                            request = dict(linked.get("agent_profiles", {}).get(delivery["agent_id"], {}),
                                           agent_id=delivery["agent_id"])
                        if request:
                            calls.add(self.core.session_call_key(request["agent_id"], request.get("model")))
                for message in candidate["messages"]:
                    recommendation = message.get("session_recommendation") or {}
                    if message.get("room_id") != room_id or recommendation.get("state") != "pending":
                        continue
                    slot, model = self.recommendation_call(candidate, message)
                    if any(slot == sent_slot and model in (None, sent_model) for sent_slot, sent_model in calls):
                        recommendation["state"] = "continue"
            new_message = new_humans[0] if new_humans else None
            if resolved_attachments and new_message is not None:
                new_message["attachments"] = deepcopy(resolved_attachments)
            saved_info.update(
                run=deepcopy(run) if run else None,
                existing=deepcopy(current_existing) if current_existing else None,
                message=deepcopy(new_message) if new_message else None,
                attachments=resolved_attachments,
            )
            if candidate == self.core.state:
                return state_edit.SKIP

        await state_edit.edit_async(self.core, apply, project=True, rooms=[room_id])
        run = saved_info.get("run")
        existing = saved_info.get("existing")
        message = saved_info.get("message")
        attachments = saved_info.get("attachments", [])
        if attachments and message is not None and message.get("created_at"):
            self.parts.rooms.attachment_store().mark_sent(
                room_id, [a["id"] for a in attachments], message["created_at"])
        if existing is None:
            new_run_ids = {d["run_id"] for d in deliveries(message or {}) if d.get("kind") == "new"}
            for created in self.core.state["runs"]:
                if created["id"] in new_run_ids and created["id"] not in self.core.tasks:
                    self.core.tasks[created["id"]] = self.core.create_project_task(self.drive(created["id"]))
        if message is not None:
            await self.deliver_live_message(message["id"])
        saved = next((m for m in self.core.state["messages"] if m["id"] == (message or existing or {}).get("id")), {})
        return {"ok": True, "run_id": run["id"] if run else saved.get("run_id"),
                "message_id": saved.get("id"), "deliveries": deepcopy(deliveries(saved))}

    send_message_async = _send_message

    def check_plan_reference(self, payload, room_id, existing):
        if "plan_reference" in payload and existing is None:
            from ...plan.references import validate
            payload["plan_reference"] = validate(self.core.root, self.core.state, room_id, payload["plan_reference"])

    def clear_context(self, room_id, agent_id):
        return self.core.call(self._clear_context(room_id, agent_id))

    async def _clear_context(self, room_id, agent_id):
        self.core.assert_ready()
        if not isinstance(agent_id, str) or not agent_id:
            raise ValueError(server_text(None, "chat_reset_ai_required"))

        def clear(candidate):
            room = find_room(candidate, room_id)
            if room is None:
                raise ValueError(server_text(None, "chat_room_missing"))
            if room.get("deleted_at") is not None:
                raise ValueError(server_text(None, "chat_reset_room_deleted"))
            if self._slot_has_active_run(candidate, room_id, agent_id):
                raise ValueError(server_text(None, "chat_reset_running_ai"))
            self.reset_sessions(candidate, room_id, [agent_id])

        await state_edit.edit_async(self.core, clear, rooms=[room_id])
        return {"ok": True}

    def _find_slot_item(self, collection, item_id):
        if item_id is None:
            return None
        state = self.core.state
        items = state.get(collection) if isinstance(state, dict) else None
        if not isinstance(items, list):
            return None
        slot = self.core.current_slot() if hasattr(self.core, "current_slot") else self.core
        try:
            cache = self._slot_indexes.get(slot)
            if cache is None:
                cache = self._slot_indexes[slot] = {}
        except TypeError:
            cache = None
        items_len = len(items)
        last_id = items[-1].get("id") if items and isinstance(items[-1], dict) else None
        entry = cache.get(collection) if cache is not None else None
        if entry is not None and entry[0] is items and entry[1] == items_len and entry[2] == last_id:
            by_id = entry[3]
            found = by_id.get(item_id)
            if found is not None and found.get("id") == item_id:
                return found
            if found is None:
                return None
        by_id = {}
        for item in items:
            if isinstance(item, dict):
                key = item.get("id")
                if key is not None and key not in by_id:
                    by_id[key] = item
        if cache is not None:
            cache[collection] = (items, items_len, last_id, by_id)
        return by_id.get(item_id)

    def find_run(self, run_id):
        run = self._find_slot_item("runs", run_id)
        if run is None:
            raise ValueError(server_text(None, "chat_run_missing"))
        return run

    def on_request_event(self, request, event, *, on_save=None):
        target_root = request.get("project_root") or self.core.root
        with self.core.project_context(target_root):
            entry = getattr(self.core, 'live_inputs', {}).get(request["id"])
            if event["type"] in ("PROCESS_STARTED", "TEXT_DELTA", "TOOL_ACTIVITY", "PROGRESS_TEXT"):
                self.parts.cli_runs.note_output(request["id"])
                if entry is not None:
                    from time import monotonic
                    entry["last_output_at"] = monotonic()
            if event["type"] == "PROCESS_STARTED":
                owner = event["owner"]
                owner["pc_id"] = self.core.store.records.pc_id()
                self.core.finish_pending_save()
                saved = self._find_slot_item("requests", request["id"])
                if (saved and saved.get("process_owner") == owner and saved.get("pid") == owner["pid"]
                        and not self.core.pending_owners and not self.core.pending_results):
                    if on_save is not None:
                        self.core.flush_owners(on_save, rooms=(request["room_id"],))
                    return
                self.core.pending_owners[request["id"]] = owner
                self.core.flush_owners(on_save, rooms=(request["room_id"],))
            elif event["type"] == "TOOL_ACTIVITY":
                if not self.core.is_active_slot(target_root):
                    return
                saved = self._find_slot_item("requests", request["id"])
                if saved is None:
                    return
                if saved.get("kind") == "task_relay":
                    live = saved["status"] == request_states.RUNNING
                else:
                    live = ((saved["status"] == request_states.RUNNING or request["id"] in getattr(self.core, 'live_inputs', {}))
                            and self.find_run(request["run_id"])["status"] == request_states.RUNNING)
                if live:
                    shown = deepcopy(event)
                    if saved["status"] == request_states.COMPLETED and (entry or {}).get("turn_request_id"):
                        shown["request_id"] = entry["turn_request_id"]
                    self.core.events.put(shown)
            elif event["type"] in ("PROGRESS_TEXT", "TASK_NO_OUTPUT"):
                saved = self._find_slot_item("requests", request["id"])
                if (saved is None
                        or (saved["status"] != request_states.RUNNING and request["id"] not in getattr(self.core, 'live_inputs', {}))
                        or self.find_run(request["run_id"])["status"] != request_states.RUNNING):
                    return
                item = self.append_progress(request, saved, event)
                if self.core.is_active_slot(target_root):
                    self.core.events.put(dict(type="PROGRESS_TEXT", item=deepcopy(item)))

    def _record_drive_failure(self, run_id, err, root):
        try:
            detail = "".join(traceback.format_exception(err))[-1500:]
            self.core.store.records.error("chat_drive_failed", f"run_id={run_id} {type(err).__name__}: {err}\n{detail}",
                                      project_root=root)
        except Exception:
            pass

    async def drive(self, run_id):
        target_root = self.core.root
        failure = None
        with self.core.project_context(target_root):
            try:
                while (self.find_run(run_id)["status"] in request_states.ACTIVE
                       and not self.find_run(run_id).get("stopped_by_user")):
                    request = await self.start_chat_request(run_id)
                    if request is None:
                        break
                    call = _ChatCall(run_id, request)
                    await call.hold.enter(self.core.chat_call(request["room_id"], self._chat_review_target(call),
                                                              request_id=request["id"]))
                    try:
                        if call.periodic_review and not self.parts.task_review.active_implementation_task(call.periodic_review):
                            await state_edit.edit_async(self.core, lambda candidate: self.core.engine.stop(candidate, run_id),
                                                        rooms=[request["room_id"]])
                            return
                        if call.review_target and not self.parts.task_review.active_implementation_task(call.review_target,
                                                                                       allow_interrupted=True):
                            call.review_target = None
                        try:
                            await self._prepare_chat_call(call)
                            await prepare_memory_guide(call.request)
                            self.chat_prompt_state(call)
                            if call.request.get("attachments"):
                                self.parts.rooms.run_attachments().hold_run(run_id, call.request["attachments"])
                            await self._build_chat_prompt(call)
                            result = await self._call_chat(call)
                        except BaseException as err:
                            await self._finish_failed_chat(call, err)
                            return
                        if result is not None:
                            await self.record_conversation_result(call.request, result, call.chat)
                    finally:
                        self._finish_chat_trace(call.request)
                        await call.hold.aclose()
                await asyncio.sleep(0)
            except Exception as err:
                failure = err
                self.core.events.put({"type": "ERROR", "error": str(err)})
                self._record_drive_failure(run_id, err, target_root)
                await self._fail_driven_run(run_id, err)
            finally:
                self.core.drop_session_waits(run_id)
                try:
                    if self._find_slot_item("runs", run_id) is not None:
                        await self.resend_queued_inputs_async(run_id, after_failure=failure is not None)
                except Exception as err:
                    self._record_drive_failure(run_id, err, target_root)
                self.core.tasks.pop(run_id, None)
                self.parts.rooms.run_attachments().finish_run(self.core.state, run_id)
                finished_run = self._find_slot_item("runs", run_id)
                room_id = finished_run.get("room_id") if finished_run is not None else None
                flush_followups = getattr(self, "flush_chat_followups", None)
                if room_id and callable(flush_followups):
                    flushed = flush_followups(room_id, root=target_root)
                    if inspect.isawaitable(flushed):
                        await flushed

    def stop_run(self, run_id):
        return self.core.call(self._stop_run(run_id))

    async def _stop_run(self, run_id):
        return await self.stop_run_async(run_id)

    async def stop_run_async(self, run_id, request_id=None):
        room_id = self.find_run(run_id)["room_id"]
        await state_edit.edit_async(self.core, lambda candidate: require_run(candidate, run_id).update(
            stopped_by_user=True, live_input_interrupting=True), rooms=[room_id])
        try:
            return await self._stop_run_process(run_id, request_id)
        finally:
            await state_edit.edit_async(self.core, lambda candidate: require_run(candidate, run_id)
                                        .pop("live_input_interrupting", None), rooms=[room_id])

    async def _stop_run_process(self, run_id, request_id=None):
        if self.find_run(run_id).get("kind") == "task":
            state, request = await self._interrupt_task_run(run_id, request_id)
            if state == "waiting":
                await self.reclaim_stopped_run(run_id, request_id)
                return self._confirm_run_reaped(run_id, request_id)
            interrupted = state == "ended"
        else:
            interrupted, request = await self._interrupt_live_run(run_id)
        if interrupted:
            task = self.core.tasks.get(run_id)
            if task is not None:
                try:
                    await asyncio.wait_for(asyncio.shield(task), DEFAULT_INTERRUPT_TIMEOUT_SECONDS)
                except asyncio.TimeoutError:
                    interrupted = False
        def stop(candidate):
            self.core.engine.stop(candidate, run_id)
            require_run(candidate, run_id)["stopped_by_user"] = True

        await state_edit.edit_async(self.core, stop, rooms=[self.find_run(run_id)["room_id"]])
        task = self.core.tasks.get(run_id)
        if task is not None and not interrupted:
            try:
                if request is not None and request["id"] in self.core.runner._active_processes:
                    await self.core.runner.cancel(request["id"])
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        else:
            await self.reclaim_stopped_run(run_id)
        return self._confirm_run_reaped(run_id)

    def _confirm_run_reaped(self, run_id, request_id=None):
        self.core.assert_ready()
        for saved in self.core.snapshot()["requests"]:
            if saved["run_id"] == run_id and request_id in (None, saved["id"]) and saved.get("process_owner", {}).get("cleanup_status") in (
                "running", "unresolved", "unverified",
            ):
                raise RuntimeError(server_text(None, "chat_run_reap_unconfirmed"))
        return {"ok": True}

    def resume_run(self, run_id):
        return self.core.call(self._resume_run(run_id))

    async def _resume_run(self, run_id):
        await self.core.flush_owners_async()
        self.core.assert_ready()
        room_id = self.find_run(run_id)["room_id"]

        def resume(candidate):
            self._assert_run_allowed()
            resumed = find_run(candidate, run_id)
            if resumed is None:
                raise ValueError(server_text(None, "chat_run_missing"))
            if run_id in self.core.tasks:
                raise RuntimeError(server_text(None, "chat_run_pending"))
            if resumed.get("kind") == "task":
                raise ValueError(server_text(None, "chat_task_resume"))
            if any(q["run_id"] == run_id and q.get("process_owner", {}).get("cleanup_status") in (
                    "running", "unresolved", "unverified") for q in candidate["requests"]):
                raise RuntimeError(server_text(None, "chat_run_recovery_pending"))
            if resumed["status"] not in request_states.CHAT_RESUMABLE or resumed["turn"] >= resumed["max_turns"]:
                raise ValueError(server_text(None, "chat_run_not_resumable"))
            room = require_room(candidate, resumed["room_id"])
            if room.get("deleted_at") is not None:
                raise ValueError(server_text(None, "chat_resume_room_deleted"))
            run_messages = [m for m in candidate["messages"] if m.get("run_id") == run_id
                            or deliveries(m, run_id=run_id)]
            if any(m.get("deleted_at") is not None for m in run_messages):
                raise ValueError(server_text(None, "chat_resume_message_deleted"))
            self.parts.chat_discussion.validate_participants(resumed["participants"])
            for message in run_messages:
                assignment = message.get("title_assignment")
                for item in deliveries(message, run_id=run_id):
                    if item.get("kind") in ("new", "scheduled") and item.get("status") != "completed":
                        if (assignment and assignment.get("run_id") == run_id
                                and assignment.get("agent_id") == item.get("agent_id")
                                and assignment.get("request_id") == item.get("request_id")):
                            assignment["request_id"] = None
                        item["request_id"] = None
            request_states.transition_run(resumed, request_states.QUEUED, error=None, updated_at=now_iso())
            resumed.pop("stopped_by_user", None)

        await state_edit.edit_async(self.core, resume, rooms=[room_id])
        self.core.tasks[run_id] = self.core.create_project_task(self.drive(run_id))
        return {"ok": True, "run_id": run_id}
