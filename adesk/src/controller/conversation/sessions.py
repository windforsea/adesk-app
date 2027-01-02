# -*- coding: utf-8 -*-
from __future__ import annotations

from ...conversation import request_states
import asyncio
import uuid
from pathlib import Path

from ...texts import server_text

from ...plan import board_files as plan_board_files
from ...cli_runner import DEFAULT_ENGINE_EFFORTS, DEFAULT_ENGINE_MODELS
from ...conversation import session_resume
from ...conversation.ai_messages import incoming_round
from ...conversation.basics import all_requests, all_runs, append_run, find_run
from ...conversation.routing import new_run
from ...conversation.mentions import agent_profiles
from ...conversation.guide_ledger import select_call
from ...conversation.completion import reply_marker_options
from ...storage.chat_record import deliveries
from ...storage.store_settings import state_settings
from ...identity import canonical_ai
from .. import state_edit
from .. import core
from ..core import now_iso
from ...project.room_recipient import room_toggle
from ...project.rooms_state import find_room, require_room


def _recommendation_item(state, collection, item_id, indexes):
    def key(item):
        return item.get("request_id") if collection == "messages" else item["id"]

    if indexes is None:
        return next((item for item in state[collection] if key(item) == item_id), None)
    if collection not in indexes:
        index = {}
        for item in state[collection]:
            index.setdefault(key(item), item)
        indexes[collection] = index
    return indexes[collection].get(item_id)


class ChatSessionMixin:
    def session_slot(self, request, model=None):
        profile = self.core.profiles.get(request["agent_id"]) or {}
        return session_resume.session_slot(
            request["agent_id"], model or request.get("model") or profile.get("model"))

    def recommendation_call(self, state, message, indexes=None):
        request_id = message.get("relay_request_id") or message.get("request_id")
        request = _recommendation_item(state, "requests", request_id, indexes)
        if request is None:
            source = (_recommendation_item(state, "messages", request_id, indexes) if request_id else None)
            if source is None:
                source = message
            call = source.get("call") or {}
            request = dict(call, agent_id=source["sender"], model=call.get("model") or source.get("model"))
        return self.session_slot(request), request.get("model")

    def recommendation_slot(self, state, message):
        return self.recommendation_call(state, message)[0]

    def _handoff_matches(self, message, slot, model):
        found = message.get("model") or (message.get("call") or {}).get("model")
        return self.session_slot(dict(agent_id=message["sender"]), found) == slot and found in (None, model)

    def _participant_slot(self, run, agent):
        profile = (run.get("agent_profiles") or {}).get(agent) or {}
        return self.session_slot(dict(profile, agent_id=agent))

    def recommendation_slots(self, state, message, indexes=None):
        if (message.get("session_recommendation") or {}).get("kind") != "discussion":
            return [self.recommendation_call(state, message, indexes)[0]]
        run = _recommendation_item(state, "runs", message.get("run_id"), indexes) or {}
        return [self._participant_slot(run, agent) for agent in run.get("participants", [])]

    def reset_sessions(self, state, room_id, slots, *, automatic=False):
        room = require_room(state, room_id)
        targets = set(slots)
        for slot in targets:
            session_resume.clear_record(room, slot)
        indexes = {}
        for message in state["messages"]:
            recommendation = message.get("session_recommendation") or {}
            if message.get("room_id") != room_id or recommendation.get("state") != "pending":
                continue
            covered = self.recommendation_slots(state, message, indexes)
            if covered and set(covered) <= targets:
                recommendation["state"] = "auto_reset" if automatic else "new"

    def respond_session_recommendation(self, message_id, choice):
        return self.core.call(self._respond_session_recommendation(message_id, choice))

    async def _respond_session_recommendation(self, message_id, choice):
        self.core.assert_ready()
        if choice != "new":
            raise ValueError(server_text(None, "chat_session_choice_invalid"))
        current = next((m for m in self.core.state["messages"] if m["id"] == message_id), None)
        if ((current or {}).get("session_recommendation") or {}).get("state") != "pending":
            raise ValueError(server_text(None, "chat_session_suggestion_missing"))
        room_id = current["room_id"]

        def respond(candidate):
            message = next((m for m in candidate["messages"] if m["id"] == message_id), None)
            recommendation = (message or {}).get("session_recommendation") or {}
            if recommendation.get("state") != "pending":
                raise ValueError(server_text(None, "chat_session_suggestion_missing"))
            slots = self.recommendation_slots(candidate, message)
            if any(self._slot_has_active_run(candidate, message["room_id"], slot) for slot in slots):
                raise ValueError(server_text(None, "chat_session_reset_running"))
            self.reset_sessions(candidate, message["room_id"], slots)
            recommendation["state"] = "new"

        await state_edit.edit_async(self.core, respond, rooms=[room_id])
        return {"ok": True}

    def plan_chat(self, state, request, run, structure, shared_blocks=None, *, markers=None, busy_sessions=()):
        if not session_resume.eligible(run, request):
            return None
        engine = canonical_ai(request["agent_id"])
        profile = self.core.profiles.get(request["agent_id"]) or {}
        model = request.get("model") or profile.get("model") or DEFAULT_ENGINE_MODELS.get(engine)
        effort = request.get("effort") or profile.get("effort") or DEFAULT_ENGINE_EFFORTS.get(engine)
        room_id = request.get("room_id")
        proposal = plan_board_files.active_proposal(state, room_id)
        board_path = (plan_board_files.board_relative(proposal["plan_path"]) if proposal else None)
        blocks = {"board": {"key": board_path}}
        room_messages = [m for m in state["messages"] if m.get("room_id") == request["room_id"]]
        discussion = run.get("kind") == "discussion"
        slot = self.session_slot(request, model)
        stage = request.get("stage") if discussion else None
        if stage == 3:
            draft = (run.get("draft_sessions") or {}).get(request["agent_id"])
            plan = session_resume.plan_call(state, request, model, effort, blocks, execution=draft) if draft else None
            if not plan or plan["mode"] != "resume":
                return None
        elif stage == 1:
            plan = {"mode": "new", "reason": "discussion_draft"}
        elif discussion:
            plan = {"mode": "new", "reason": "discussion"}
        elif run.get("queue_check_new_session"):
            plan = {"mode": "new", "reason": "queue_check_switch"}
        else:
            plan = session_resume.plan_call(state, request, model, effort, blocks, slot=slot)
        options = None
        if not discussion:
            if plan.get("session_id") in busy_sessions:
                plan = {"mode": "new", "reason": "implementation_session_busy"}
            options = markers or reply_marker_options(state, request)
            selected = select_call(state, request, *options, structure=structure, shared_blocks=shared_blocks,
                                   record=plan.get("record") if plan["mode"] == "resume" else None)
            plan["guide_rules"] = selected.chat_header(state, request)
            blocks.update(selected.blocks)
        if plan["mode"] == "new" and not discussion:
            plan["handoff_message_ids"] = [m["id"] for m in room_messages if not m.get("remote")
                                           and "ai_message" not in m and m.get("sender") == request["agent_id"]
                                           and self._handoff_matches(m, slot, model)]
        return dict(plan=plan, blocks=blocks, discussion=discussion, draft_stage=stage in (1, 3), slot=slot,
                    model=model, effort=effort, cursor=room_messages[-1]["id"] if room_messages else None,
                    structure=structure, shared_blocks=shared_blocks,
                    markers=(options[0], frozenset(options[1])) if options is not None else None)

    def chat_args(self, request, mode, session_id=None):
        engine = canonical_ai(request["agent_id"])
        if mode == "new" and engine == "Claude":
            session_id = str(uuid.uuid4())
        root = request.get("work_root") or self.core.root
        cwd = Path(root).as_posix() if root and (engine == "Claude" or request.get("work_root")) else None
        return {"mode": mode, "session_id": session_id, "cwd": cwd}

    async def _drop_chat_session(self, request, slot, model):
        def drop(candidate):
            room = require_room(candidate, request["room_id"])
            session_resume.drop_record(room, slot, model)

        await state_edit.edit_async(self.core, drop, rooms=[request["room_id"]])

    async def _save_chat_session_reason(self, request, chat):
        if not chat or chat["plan"]["mode"] != "new":
            return
        def save(candidate):
            for message in candidate["messages"]:
                for item in deliveries(message, run_id=request["run_id"], agent_id=request["agent_id"]):
                    if item.get("request_id") == request["id"] and item.get("kind") in ("new", "scheduled"):
                        item["reason"] = chat["plan"]["reason"]
            room = find_room(candidate, request["room_id"])
            if chat["plan"]["reason"] == "boundary" and room is not None:
                session_resume.unmark_cleared(room, chat["slot"])
            return None if candidate != self.core.state else state_edit.SKIP

        await state_edit.edit_async(self.core, save, rooms=[request["room_id"]])

    def _chat_outcome(self, request, chat, result):
        mode = chat["plan"]["mode"]
        info = result.get("session") or {}
        room = require_room(self.core.state, request["room_id"])
        message = dict(mode=mode, context_tokens=0, estimated=True)
        if mode == "new":
            message["reason"] = chat["plan"]["reason"]
        if info.get("session_id"):
            message["session_id"] = info["session_id"]
        if chat.get("draft_stage"):
            draft = (dict(session_id=info["session_id"], agent_id=request["agent_id"], model=chat["model"],
                          session_pc_id=self.core.store.records.pc_id(),
                          session_cwd=request.get("work_root") or request.get("project_root"))
                     if info.get("session_id") and request.get("stage") == 1 else None)
            return dict(room_id=room["id"], agent_id=chat["slot"], record=None, message=message, draft=draft)
        if not info.get("session_id") or not chat["cursor"]:
            return dict(room_id=room["id"], agent_id=chat["slot"], model=chat["model"], record=None, message=message)
        record = session_resume.record_after_call(
            previous=chat["plan"].get("record") if mode == "resume" else None,
            session_id=info["session_id"], model=result.get("model") or chat["model"],
            effort=result.get("effort") or chat["effort"],
            blocks=chat["blocks"], cursor_message_id=chat["cursor"], request_id=request["id"],
            measured_tokens=info.get("context_tokens"), now=now_iso(),
            context_usage=info.get("context_usage"),
            cwd=(Path(request.get("work_root") or self.core.root).as_posix()
                 if request.get("work_root") or canonical_ai(request["agent_id"]) == "Claude" and self.core.root else None),
            pc_id=self.core.store.records.pc_id(),
            compacted=bool(info.get("compacted")))
        if chat.get("discussion"):
            record["origin"] = "discussion"
        message.update(session_resume.message_session(mode, record))
        return dict(room_id=room["id"], agent_id=chat["slot"], record=record,
                    message=message)

    def apply_chat_outcome(self, state, message, chat):
        room = find_room(state, chat["room_id"])
        if room is None:
            return
        request = next(r for r in state["requests"] if r["id"] == message["request_id"])
        run = next((r for r in state["runs"] if r["id"] == request["run_id"]), {})
        if "draft" in chat:
            if chat["draft"] and message.get("status") == "completed":
                run.setdefault("draft_sessions", {})[request["agent_id"]] = chat["draft"]
            if chat["message"]:
                message["chat_session"] = chat["message"]
            return
        if chat["record"] is None:
            session_resume.drop_record(room, chat["agent_id"], chat.get("model"))
        else:
            session_resume.store_record(room, chat["agent_id"], chat["record"])
        if chat["message"]:
            message["chat_session"] = chat["message"]
        if run.get("kind") == "discussion" and message.get("status") == "completed":
            for agent in run.get("participants", []):
                if agent != request["agent_id"]:
                    session_resume.drop_record(room, self._participant_slot(run, agent))
        recommendation = message.get("session_recommendation") or {}
        if (recommendation.get("kind") in ("chat", "discussion") and message.get("status") == "completed"
                and recommendation.get("state") == "pending"
                and room_toggle(room, state_settings(state), "task_session_auto_reset")):
            self.reset_sessions(state, room["id"], self.recommendation_slots(state, message), automatic=True)

    def _room_is_busy_for_followup(self, state: dict, room_id: str) -> bool:
        if any(r.get("room_id") == room_id and r.get("status") in request_states.ACTIVE
               for r in all_requests(state)):
            return True
        return any(r.get("room_id") == room_id and r.get("kind") != "task"
                   and r.get("status") in request_states.ACTIVE for r in all_runs(state))

    async def enqueue_chat_followup(
        self,
        slot,
        *,
        room_id: str,
        agent_id: str,
        model: str | None = None,
        effort: str | None = None,
        text: str,
        run_extra: dict | None = None,
        reservation=None,
        source_run_id: str | None = None,
        schedule_id: str | None = None,
    ) -> None:
        if slot is None or not agent_id:
            return
        extra = dict(run_extra) if isinstance(run_extra, dict) else {}
        if source_run_id:
            origin = find_run(slot.state, source_run_id) or {"id": source_run_id, "room_id": room_id}
            round_number = incoming_round(slot.state, origin)
            if round_number > 0:
                current = extra.get("ai_message_round")
                if type(current) is not int or round_number > current:
                    extra["ai_message_round"] = round_number
        queue = slot.__dict__.setdefault("chat_followups", [])
        queue.append({
            "reservation": reservation,
            "schedule_id": schedule_id,
            "room_id": room_id,
            "agent_id": agent_id,
            "model": model,
            "effort": effort,
            "text": text,
            "run_extra": extra or None,
        })
        await self.flush_chat_followups(room_id, root=slot.root)

    async def flush_chat_followups(self, room_id: str, *, root=None, advance_queue=True) -> None:
        slot = self.core.slot(root if root is not None else self.core.root, create=False)
        if slot is None:
            return
        queue = slot.__dict__.get("chat_followups")
        if not queue or not any(entry["room_id"] == room_id for entry in queue):
            if await self.fire_due_schedules(room_id, root=slot.root):
                return
            if advance_queue and not getattr(self.core, "closed", False):
                await self.parts.plan_queue.advance(slot.root)
            return
        async with self.core.project_save_lock(slot.root):
            idx = next((i for i, item in enumerate(queue) if item.get("room_id") == room_id), None)
            if idx is None:
                started = False
            elif self._room_is_busy_for_followup(slot.state, room_id):
                return
            else:
                item = queue.pop(idx)
                created = []

                def add_run(candidate):
                    room = find_room(candidate, room_id)
                    if room is None or room.get("deleted_at") is not None:
                        return state_edit.SKIP
                    if item.get("schedule_id") and not self._consume_schedule(candidate, room, item["schedule_id"]):
                        return state_edit.SKIP
                    agent_id = item["agent_id"]
                    profile = {agent_id: {k: item[k] for k in ("model", "effort") if item.get(k)}}
                    if len(profile[agent_id]) < 2:
                        profile = {agent_id: agent_profiles(candidate, profile)[agent_id]}
                    run = new_run(room, item["text"], [agent_id], profile, agent_id, core.now_iso(), None)
                    if isinstance(item.get("run_extra"), dict):
                        run.update(item["run_extra"])
                    append_run(candidate, run)
                    created.append(run)

                pool = getattr(self.core.runner, "connections", None)
                token = item.get("reservation")
                task = None
                try:
                    await state_edit.edit_async(self.core, add_run, rooms=[room_id])
                    if not created:
                        return
                    run = created[0]
                    try:
                        asyncio.get_running_loop()
                    except RuntimeError:
                        return
                    task = self.core.create_project_task(self.drive(run["id"]), root=slot.root)
                    self.core.tasks[run["id"]] = task
                    started = True
                finally:
                    if pool and token:
                        if task:
                            task.add_done_callback(lambda _: pool.release(token))
                        else:
                            pool.release(token)
        if advance_queue and not started and not getattr(self.core, "closed", False):
            await self.parts.plan_queue.advance(slot.root)
