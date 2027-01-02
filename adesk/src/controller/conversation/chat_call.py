# -*- coding: utf-8 -*-
from __future__ import annotations

from ...conversation import request_states
from ...texts import server_text
from . import billing_request

import asyncio
import json
from copy import deepcopy

from ...cli_runner import SessionResumeError
from ...conversation.resume_prompt import build_resume_prompt
from ...conversation import session_resume
from ...conversation.completion import reply_marker_options
from ...conversation.guide_ledger import select_call
from ...message_rules import marker_list_line
from ...conversation.desk_guide import call_tools_guide, is_consultation, prepare_shared_blocks
from ...conversation.prompt_files import render_prompt
from ...conversation.basics import find_message, find_request, require_request
from ...conversation.delivery import bind_request
from ...plan.applicant import is_applicant_call
from ...plan.proposals_state import find_proposal
from ...project import project_map
from ...project.rooms_state import find_room
from ...storage.attachments import MAX_ATTACHMENTS, AttachmentStore
from ...storage.store_settings import setting_value, state_settings
from ...task.temporary import make_request_temporary
from .. import state_edit
from .reply_results import _same_turn_messages, exhaustion_notice, with_exhaustion_notice
from .call_close import CallHold


def collect_call_attachments(core, inputs, room_id, *, missing_error_key="chat_attachment_retention"):
    from ...conversation.prompting import quote_copies
    attached = [a for m in inputs for a in m.get("attachments", [])]
    quoted_sources = []
    quotes = {}
    for message in inputs:
        payload = message.get("input_payload") or {}
        copies = quote_copies(payload.get("quoted_messages"))
        for mid in [*payload.get("quoted_message_ids", []), *copies]:
            quotes.setdefault(mid, copies.get(mid))
    missing_live = {mid for mid, copy in quotes.items() if copy is None}
    live_quotes = {}
    if missing_live:
        for message in core.state["messages"]:
            if message["id"] in missing_live and not message.get("deleted_at") and message.get("attachments"):
                live_quotes[message["id"]] = message
                missing_live.remove(message["id"])
                if not missing_live:
                    break
    for mid, copy in quotes.items():
        if copy is not None:
            if copy.get("attachments"):
                quoted_sources.append((
                    copy.get("project_root") or core.root,
                    copy.get("room_id") or "",
                    copy["attachments"],
                ))
        elif mid in live_quotes:
            live = live_quotes[mid]
            quoted_sources.append((core.root, live["room_id"], live["attachments"]))
    if not (attached or quoted_sources):
        return None
    storage = AttachmentStore(core.store.state_path(core.root).parent)
    stores = {core.root: storage}

    def store_for(project_root):
        root = project_root or core.root
        if root not in stores:
            stores[root] = AttachmentStore(core.store.state_path(root).parent)
        return stores[root]

    attachment_dirs = []

    def add_dir(folder):
        folder_str = str(folder)
        if folder_str not in attachment_dirs:
            attachment_dirs.append(folder_str)

    attachments = []
    for item in attached:
        path = storage.path(room_id, item)
        if not path.is_file() or path.stat().st_size != item["size"]:
            raise ValueError(server_text(None, missing_error_key))
        attachments.append(dict(item, path=str(path)))
        add_dir(path.parent.parent)
    seen = {item["id"] for item in attachments}
    missing, overflow = [], []
    for source_root, source_room_id, items in quoted_sources:
        quote_store = store_for(source_root)
        for item in items:
            if item["id"] in seen:
                continue
            seen.add(item["id"])
            try:
                path = quote_store.path(source_room_id, item)
                valid = path.is_file() and path.stat().st_size == item["size"]
            except (OSError, ValueError):
                valid = False
            if not valid:
                missing.append(item["name"])
            elif len(attachments) >= MAX_ATTACHMENTS:
                overflow.append(item["name"])
            else:
                attachments.append(dict(item, path=str(path)))
                add_dir(path.parent.parent)
    return dict(
        attachments=attachments,
        attachment_dirs=attachment_dirs,
        quoted_attachment_missing=missing,
        quoted_attachment_overflow=overflow,
    )


class _ChatCall:

    def __init__(self, run_id, request):
        self.run_id, self.request = run_id, request
        self.periodic_review = self.review_target = None
        self.chat, self.prompt, self.task_context = None, "", ""
        self.structure = self.prompt_state = self.shared_blocks = None
        self.hold = CallHold()


class RunsChatCallMixin:
    async def start_chat_request(self, run_id):
        self.core.assert_ready()
        room_id = self.find_run(run_id)["room_id"]
        started = {}

        def start(candidate):
            started.clear()
            request = self.core.engine.next_request(candidate, run_id)
            if request is None:
                if candidate == self.core.state:
                    return state_edit.SKIP
                return
            request_states.transition_request(request, request_states.RUNNING)
            request["input_started"] = False
            self.core.expect_chat_call(request["id"], run_id, request["room_id"],
                                       self._chat_review_target(_ChatCall(run_id, request)))
            started["request"] = deepcopy(request)

        await state_edit.edit_async(self.core, start, rooms=[room_id])
        request = started.get("request")
        if request is None:
            return None
        request["project_root"] = str(self.core.root)
        self.prepare_memory(request)
        return request

    def _chat_review_target(self, call):
        request = call.request
        call.periodic_review = self.find_run(call.run_id).get("task_review_request_id")
        linked_task = self.parts.task_review.implementation_for_chat(request) if self.find_run(call.run_id)["kind"] == "mention" else None
        call.review_target = call.periodic_review or (linked_task or {}).get("id")
        implementation = find_request(self.core.state, call.review_target) or {}
        key = self.core.session_call_key(request["agent_id"], request.get("model"))
        if implementation and self.core.session_call_key(implementation["agent_id"], implementation.get("model")) == key:
            return key + ("task_review",)
        return key

    async def _prepare_chat_call(self, call):
        request, run_id = call.request, call.run_id
        call.structure = await asyncio.to_thread(project_map.index_block, self.core.root)
        call.shared_blocks = await prepare_shared_blocks(
            self.core.state, self.core.store.data_dir, self.core.root, room_id=request["room_id"],
            work_root=request.get("work_root"), discussion=self.find_run(run_id)["kind"] == "discussion")
        worktree_fields = await asyncio.to_thread(
            self.parts.worktrees.call_fields,
            self.core.root,
            room=find_room(self.core.state, request["room_id"]),
            computer=bool(request.get("work_root")),
            include_offer=self.find_run(run_id)["kind"] == "mention",
        )
        prepared = {}

        def prepare(candidate):
            saved_request = prepared["request"] = require_request(candidate, request["id"])
            bind_request(candidate, saved_request)
            user = find_message(candidate, saved_request.get("user_message_id")) or {}
            context = user.get("task_resume")
            if context:
                proposal = find_proposal(candidate, (context.get("task_response") or {}).get("proposal_id"))
                if is_applicant_call(candidate, proposal, request):
                    saved_request["task_resume"] = deepcopy(context)
            else:
                from ...plan.resume import waiting_task_context
                live_context = waiting_task_context(candidate, request["room_id"], request=request)
                if live_context:
                    saved_request["task_resume"] = deepcopy(live_context)
            if "worktree" in worktree_fields:
                saved_request["worktree"] = deepcopy(worktree_fields["worktree"])
            if "worktree_offer" in worktree_fields:
                saved_request["worktree_offer"] = bool(worktree_fields["worktree_offer"]) and not (
                    find_room(candidate, request["room_id"]) or {}).get("hub")
            if self.find_run(run_id)["kind"] == "mention":
                if is_consultation(candidate, request):
                    saved_request["consultation"] = True
                active_tasks = [r for r in candidate["requests"] if r.get("kind") == "task"
                                and r["room_id"] == request["room_id"] and r["status"] == request_states.RUNNING]
                target = next((r for r in active_tasks
                               if is_applicant_call(candidate, r, request)), None)
                saved_request["implementation_task_request_id"] = (target or {}).get("id")
            saved_request["input_started"] = True

        await state_edit.edit_async(self.core, prepare, rooms=[request["room_id"]])
        request.update(prepared["request"])

    def chat_prompt_state(self, call):
        from ...conversation.prompting import run_user_messages, pending_messages
        request, run_id = call.request, call.run_id
        run = self.find_run(run_id)
        users, _, _ = run_user_messages(self.core.state, run, request)
        current_user = users[-1] if users else {}
        inputs = pending_messages(users, request, after_stop=run.get("after_user_stop")) + [current_user]
        collected = collect_call_attachments(self.core, inputs, request["room_id"])
        if collected is not None:
            request.update(collected)
        call.prompt_state = self.parts.hub.prompt_state(
            self._live_prompt_state(self.core.state, run_id, request), request["room_id"])
        if request.get("attachments") or request.get("quoted_attachment_missing") or request.get("quoted_attachment_overflow"):
            updates = {key: request[key] for key in ("attachments", "attachment_dirs", "quoted_attachment_missing",
                                                     "quoted_attachment_overflow")}
            requests = [dict(r, **updates) if r["id"] == request["id"] else r
                        for r in call.prompt_state["requests"]]
            call.prompt_state = dict(call.prompt_state, requests=requests)

    def _fresh_chat_prompt(self, call):
        return self.core.engine.build_prompt(call.prompt_state, call.request["id"], structure_block=call.structure,
                                         desk_memory=call.request.get("desk_memory_dir", ""),
                                         session_plan=call.chat["plan"] if call.chat else None,
                                         shared_blocks=call.shared_blocks) + call.task_context

    def temporary_line(self, request):
        try:
            run_dir = self.core.store.runtime_dir(self.core.root, request["agent_id"], request["id"])
            folder = make_request_temporary(self.core.root, run_dir, settings=state_settings(self.core.state))
        except (ValueError, OSError):
            return ""
        return render_prompt("2_chat.md", "temporary", value_0=str(folder))

    def _chat_markers(self, request):
        return reply_marker_options(self.core.state, request,
                                    has_chat_delegations=self.has_stoppable_chat_delegations(request["room_id"]))

    def _call_tail(self, request, options):
        line = "" if request.get("kind") == "discussion" else self.temporary_line(request)
        markers = marker_list_line(*options)
        return "\n" + (line + "\n" if line else "") + markers

    async def _build_chat_prompt(self, call):
        from ..task.relay import waiting_task_prompt
        request = call.request
        call.task_context = ("\n\n대기 작업 맥락:\n" + json.dumps(waiting_task_prompt(request["task_resume"]), ensure_ascii=False, separators=(",", ":"))
                             if request.get("task_resume") else "")
        options = self._chat_markers(request)
        call.chat = chat = self.plan_chat(call.prompt_state, request, self.find_run(call.run_id), call.structure,
                                          call.shared_blocks, markers=options,
                                          busy_sessions=self.active_session_ids if call.review_target else ())
        if chat and chat["plan"]["mode"] == "resume":
            call.prompt = (self._fresh_chat_prompt(call) if chat["discussion"] else
                           build_resume_prompt(call.prompt_state, request["id"], chat["plan"],
                                               desk_memory=request.get("desk_memory_dir", ""),
                                               structure_block=call.structure,
                                               shared_blocks=call.shared_blocks) + call.task_context)
            request["chat_session"] = self.chat_args(request, "resume", chat["plan"]["session_id"])
        else:
            call.prompt = self._fresh_chat_prompt(call)
            if chat:
                request["chat_session"] = self.chat_args(request, "new")
                if chat["plan"].get("reason") == "boundary":
                    request["chat_session"]["reset"] = True
        if call.review_target:
            call.prompt += "\n\n" + self.parts.task_review.task_review_prompt(call.review_target, call.request["id"])
        call.prompt += self._call_tail(request, options)
        await self._save_chat_session_reason(request, chat)

    def _with_program_line(self, prompt, line):
        return f"{prompt}\n{line}" if line else prompt

    async def _call_chat(self, call):
        request, chat = call.request, call.chat
        await billing_request.prepare_request(self.core, request, state_settings(self.core.state))
        await billing_request.publish_request(self, request)
        run_dir = self.core.store.runtime_dir(self.core.root, request["agent_id"], request["id"])
        run_args = (self.core.profiles.get(request["agent_id"]), run_dir)
        self.core.runner.task_no_output_alert_seconds = setting_value(self.core.state, "task_no_output_alert_seconds", 900)
        channel = None
        if request.get("kind") != "discussion" and not (find_room(call.prompt_state, request["room_id"]) or {}).get("hub"):
            channel = self.parts.cli_runs.open_request_program_channel(request, run_dir)
        try:
            program_line = call_tools_guide(self.core.state, channel)
            resume_id = chat["plan"]["session_id"] if chat and chat["plan"]["mode"] == "resume" else None
            with call.hold.session(self, resume_id):
                return await self._run_with_live_input(
                    request, self._with_program_line(call.prompt, program_line), run_args, chat, hold=call.hold,
                )
        except SessionResumeError:
            if self.find_run(call.run_id).get("stopped_by_user"):
                raise
            options = self._chat_markers(request)
            if chat["discussion"]:
                call.chat = None
                request.pop("chat_session", None)
                call.prompt = self._fresh_chat_prompt(call) + self._call_tail(request, options)
                return await self._run_with_live_input(
                    request, self._with_program_line(call.prompt, program_line), run_args, None, hold=call.hold,
                )
            with self.using_session(resume_id):
                await self._drop_chat_session(request, chat["slot"], chat["model"])
            self.clear_request_output(request["id"])
            selected = select_call(call.prompt_state, request, *options, structure=call.structure,
                                   shared_blocks=call.shared_blocks)
            chat["blocks"] = {"board": chat["blocks"]["board"], **selected.blocks}
            chat["markers"] = (options[0], frozenset(options[1]))
            chat["plan"] = {"mode": "new", "reason": "resume_failed",
                            "guide_rules": selected.chat_header(call.prompt_state, request)}
            call.prompt = self._fresh_chat_prompt(call)
            if call.review_target:
                if self.parts.task_review.active_implementation_task(call.review_target, allow_interrupted=True):
                    call.prompt += "\n\n" + self.parts.task_review.task_review_prompt(call.review_target, call.request["id"])
                elif call.periodic_review:
                    raise RuntimeError(server_text(None, "chat_task_finished"))
            call.prompt += self._call_tail(request, options)
            request["chat_session"] = self.chat_args(request, "new")
            await self._save_chat_session_reason(request, chat)
            return await self._run_with_live_input(
                request, self._with_program_line(call.prompt, program_line), run_args, chat, hold=call.hold,
            )
        finally:
            if channel is not None:
                self.parts.cli_runs.close_program_request_channel(channel.channel_id)

    async def _finish_failed_chat(self, call, err):
        request, chat = call.request, call.chat
        err_usage = (deepcopy(getattr(err, "usage", None))
                     if isinstance(getattr(err, "usage", None), dict) else None)
        chat_outcome = None
        err_session = getattr(err, "session", None)
        req_session = request.get("chat_session") if isinstance(request.get("chat_session"), dict) else {}
        err_session_id = (
            (err_session.get("session_id") if isinstance(err_session, dict) else None)
            or getattr(err, "session_id", None)
            or (req_session.get("session_id") if isinstance(err, TimeoutError) else None)
        )
        if chat is not None and err_session_id:
            delivered = _same_turn_messages(self.core.state, request)
            chat_copy = deepcopy(chat)
            if delivered:
                chat_copy["cursor"] = delivered[-1]["id"]
            session_dict = dict(err_session) if isinstance(err_session, dict) else {}
            session_dict["session_id"] = err_session_id
            has_output = (self.has_request_output(request["id"])
                          or bool(getattr(err, "partial_text", None) or getattr(err, "last_progress", None)))
            previous_blocks = ((chat["plan"].get("record") or {}).get("blocks")
                               if chat["plan"]["mode"] == "resume" else None)
            chat_copy["blocks"] = session_resume.blocks_for_failed_call(
                previous_blocks, chat_copy["blocks"], has_output=has_output)
            partial_text = (getattr(err, "partial_text", None)
                            or getattr(err, "last_progress", None)
                            or str(err))
            chat_outcome = self._chat_outcome(
                request, chat_copy,
                dict(text=partial_text, model=request.get("model"),
                     effort=request.get("effort"), session=session_dict),
            )
        exhaustion = None
        if request.get("task_resume") or self.find_run(call.run_id).get("queue_check_proposal_id"):
            from ..task.relay import call_relay_exhaustion
            exhaustion = await asyncio.to_thread(call_relay_exhaustion, self.core, request, err)
        notice = await asyncio.to_thread(exhaustion_notice, self.core, request, err)
        await self._finish(request, with_exhaustion_notice(notice, str(err) or server_text(None, "chat_run_cancelled")), failed=True,
                           usage=err_usage, chat=chat_outcome, relay_exhaustion=exhaustion)
        self.parts.task_execution.record_model_failure(request, {"execution_error": str(err)}, "chat_run")
