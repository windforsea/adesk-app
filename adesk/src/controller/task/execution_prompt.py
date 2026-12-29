# -*- coding: utf-8 -*-
from __future__ import annotations

from ...texts import server_text
import asyncio
import json
from copy import deepcopy
from itertools import chain

from ...cli_runner.agy_conversations import conversation_exists
from ...conversation import desk_guide, session_resume
from ...conversation.basics import all_messages, all_requests
from ...conversation.desk_guide import (
    usage_text_and_key, marker_format_block, select_usage_sets,
    step_usage_set, prepare_shared_blocks,
)
from ...conversation.prompt_files import read_section, render_prompt
from ...conversation.prompt_items import APPROVAL_NOTE_PRIORITY_RULE
from ...git import host_staging
from ...identity import canonical_ai
from ...plan import (
    board_files as plan_board_files, document as plan_document,
    progress as plan_progress, referenced_tests as plan_test_refs,
)
from ...plan.proposals_state import require_proposal
from ...project import project_map
from ...project.rooms_state import require_room
from ...storage.chat_storage import request_for_message
from ...storage.store_settings import get_settings, setting_value
from ...task.temporary import make_temporary
from .report import (
    board_unchanged,
    task_answer_context as _render_answer_context,
    task_answer_contexts as _render_answer_contexts,
)
from .step_return import prompt as step_return_prompt
from ..core import copy_state
from ...cli_runner import session_cleanup

MAP_TASK_GUIDE = render_prompt("2_chat.md", "map_update", value_0=project_map.MAP_ROW_RULE)
BOARD_AI_PROMPT_LIMIT = 1500


def format_task_footer(map_rows, task_temporary, settings=None, *, include_start=True, direct=False) -> str:
    lines = [render_prompt("4_step.md", "footer", value_0=map_rows,
                           value_1="" if direct else f"{MAP_TASK_GUIDE} {project_map.map_language_rule(settings)}",
                           value_2=task_temporary)] if include_start else []
    return "\n".join(lines) + "\n"


def _board_ai_prompt_block(current_board, board_path="", limit=BOARD_AI_PROMPT_LIMIT, *, step=None, later=None):
    ai_text = (current_board or {}).get("ai_text", "")
    if not ai_text.strip():
        return ""
    notice = (render_prompt("4_step.md", "board_other_step", value_0=step, value_1=later) + "\n"
              if step and later else "")
    body_text = ai_text
    if len(body_text) > limit:
        path = board_path or (current_board or {}).get("ai_path", "")
        return notice + render_prompt("4_step.md", "board_read", value_0=path)
    return notice + read_section("4_step.md", "board_continue") + "\n" + body_text


class TaskExecutionPromptMixin:
    async def prepare_task_prompt(self, request, run):
        self.core.runner.task_no_output_alert_seconds = setting_value(self.core.state, "task_no_output_alert_seconds", 900)
        self.parts.chat.prepare_memory(request)
        await desk_guide.prepare_memory_guide(request)
        run.proposal = require_proposal(self.core.state, request["proposal_id"])
        if (run.proposal.get("approval_id") != request["approval_id"] or run.proposal.get("run_id") != run.run_id
                or request.get("project_root") != self.core.root):
            raise ValueError(server_text(None, "task_launch_binding_changed"))
        proposal = run.proposal = dict(run.proposal, executor=request["executor"])
        runtime_dir = run.runtime_dir = self.core.store.runtime_dir(self.core.root, request["agent_id"], request["id"])
        run.delegation_progress = self.parts.plan_steps.make_delegation_watcher(
            request, runtime_dir, lambda event: self.parts.chat.on_request_event(request, event))
        task_temporary = run.task_temporary = make_temporary(self.core.root, proposal["id"])
        current_board = run.current_board = plan_board_files.load(self.core.root, proposal["plan_path"])
        board_path = plan_board_files.ai_relative(proposal["plan_path"])
        document, sections = plan_document.load_for_execution(proposal)
        target = next((step for step in document.get("steps", [])
                       if step.get("key") == request.get("target_step")), None)
        wave = [step for step in document.get("steps", []) if step["key"] in (request.get("wave_steps") or ())]
        wave = wave if len(wave) > 1 else []
        steps = wave or ([target] if target else document.get("steps", []))
        reading_range = plan_document.reading_range_guide(
            proposal, step=[step["number"] for step in wave] if wave else target["number"] if target else None,
            sections=sections)
        step_bodies = [plan_document.step_section(proposal, step["number"], sections=sections)
                       for step in steps] if target else [""]
        step_label = "·".join(str(step["number"]) for step in wave) if wave else target["number"] if target else "전체"
        map_paths = list(dict.fromkeys(path for step in steps for path in step.get("files", [])))
        read_paths = list(dict.fromkeys(path for step in steps for path in step.get("read_files", [])
                                       if path not in map_paths))
        map_rows = await asyncio.to_thread(project_map.task_rows_block, self.core.root, map_paths,
                                          other_paths=read_paths)
        run.session_blocks = {
            "board": {"key": board_path}, "marker_format": marker_format_block(),
        }
        request["delegation_data_dir"] = str(self.core.store.data_dir)
        request["delegation_git_scope"] = self.task_scope(proposal, request)
        approval_note = proposal.get("approval_note", "")
        has_approval_note = bool(isinstance(approval_note, str) and approval_note.strip())
        test_refs_line = await asyncio.to_thread(plan_test_refs.prompt_line, self.core.root, steps)
        board_ai_block = _board_ai_prompt_block(current_board, board_path, step=not wave and target and target["number"],
            later=not wave and target and plan_progress.later_done(document, proposal.get("plan_progress"), target["key"]))
        plan_range_line = f"{reading_range}\n" if reading_range else ""
        test_refs_section = f"{test_refs_line}\n" if test_refs_line else ""
        note_priority_section = f"{APPROVAL_NOTE_PRIORITY_RULE}\n" if has_approval_note else ""
        board_ai_section = f"{board_ai_block}\n" if board_ai_block else ""
        if request.get("task_answer"):
            rendered = await self.task_answer_context(request, proposal, both=True)
            answer_context, full_answer_context = rendered if isinstance(rendered, tuple) else (rendered, rendered)
        else:
            answer_context = full_answer_context = ""
        state = self.core.state
        if run.continued or request.get("retry_of"):
            executions = chain(reversed(all_requests(state)), (
                request_for_message(state, m) for m in reversed(all_messages(state))
                if (m.get("call") or {}).get("kind") == "task"))
            previous = next((r for r in executions
                             if r and r["id"] != request["id"] and r.get("agent_id") == request["agent_id"]
                             and (run.continued and r.get("session_id") == run.continue_session_id
                                  or request.get("retry_of") and r.get("run_id") == request["retry_of"])), {})
        else:
            previous = {}
        direct = bool(request.get("continue_applicant_session") or
                      previous.get("continue_applicant_session") and
                      (run.continued or request.get("retry_choice") == "previous"))
        if direct:
            request["continue_applicant_session"] = True
        structure = ""
        if direct and not request.get("work_root"):
            structure = await asyncio.to_thread(project_map.index_block, self.core.root)
        shared = await prepare_shared_blocks(self.core.state, self.core.store.data_dir, self.core.root,
                                             room_id=request["room_id"], work_root=request.get("work_root"))
        room = require_room(self.core.state, request["room_id"])
        record = session_resume.get_record(room, self.parts.chat.session_slot(request), request["model"]) if direct and run.continued else None
        if not record or record.get("session_id") != run.continue_session_id:
            record = dict(blocks=previous.get("usage_blocks", {}))
        options = dict(desk_memory=request.get("desk_memory_dir", ""), room_id=request["room_id"])
        chat, chat_key = usage_text_and_key(self.core.state, request=request, **options) if direct else ("", "")
        applicant = ""
        report_context = request.get("report_context") or {}
        task, task_key = usage_text_and_key(self.core.state, task=True, chat_received=direct,
                                            executor=proposal.get("executor"), report_context=report_context, **options)
        preexisting = [path for path in host_staging.unstaged_preexisting(request.get("git_baseline"))
                       if path != proposal["plan_path"]]
        preexisting_section = (render_prompt("4_step.md", "preexisting_files",
                                             value_0="\n".join(f"- {path}" for path in preexisting)) + "\n"
                               if preexisting else "")

        def step_start(board_section):
            body = render_prompt("4_step.md", "plan", plan_path=proposal["plan_path"],
                value_0=plan_range_line, value_1=test_refs_section, value_2=approval_note,
                value_3=note_priority_section, step_start=board_section)
            body = desk_guide.task_step_rules(self.core.state, proposal.get("executor"), report_context) + "\n" + body
            body += preexisting_section
            body += format_task_footer(map_rows, task_temporary, direct=direct, settings=get_settings(self.core.state))
            return step_usage_set(start=body, state=self.core.state, plan_path=proposal["plan_path"],
                step=step_label, task_id=proposal["id"], room_id=request["room_id"], wave=bool(wave), direct=direct)

        start = step_start(board_ai_section)
        board_same = bool(request.get("task_answer")) and board_unchanged(request["task_answer"], current_board)
        resume = step_usage_set(include_start=False,
            resume=request.get("retry_context", "")
                   + answer_context + step_return_prompt(request))
        identity = json.dumps([proposal["id"], proposal.get("plan_path"), request["approval_id"],
                               request.get("target_step"), *step_bodies],
                              ensure_ascii=False)
        if structure:
            run.session_blocks["structure"] = {"key": structure}
        run.session_blocks.update({name: {"key": text} for name, text in shared.items() if text})
        options = dict(chat=chat, structure=structure, applicant=applicant, task=task, implementing=True, direct=direct, step_start=start,
                       chat_key=chat_key, task_key=task_key, step_identity=identity, resume=resume, working=direct,
                       shared_blocks=shared)
        fresh = select_usage_sets(**options)
        if run.continued and board_same:
            options["step_start"] = step_start("")
        selected = select_usage_sets(record=record, **options) if run.continued else fresh.copy()
        if request.get("task_answer") and "step_start" not in selected:
            board_resume = "" if board_same else render_prompt("4_step.md", "question", board_path=board_path)
            selected["step_resume"] = step_usage_set(include_start=False,
                resume="\n".join(filter(None, [request.get("retry_context", "")
                    + answer_context + step_return_prompt(request), board_resume])))
        retry_block = request.get("retry_instruction_block", "")
        order = (("chat", "structure", "common_rules", "skills", "applicant", "stage_chat", "task") if direct
                 else ("task", "common_rules", "skills")) + ("step_start", "step_resume")
        run.new_prompt = retry_block + "\n".join(fresh[key] for key in order if key in fresh)
        run.prompt = retry_block + "\n".join(selected[key] for key in order if key in selected)
        for name, body in (("chat_guide", chat_key), ("applicant_guide", applicant), ("task_guide", task_key), ("step_start", identity)):
            if body:
                run.session_blocks[name] = dict(key=body)
        await self._choose_task_session(request, run, answer_context, full_answer_context)

    async def _choose_task_session(self, request, run, answer_context, full_answer_context=None):
        if request.get("task_answer"):
            run.answer_context = (await self.task_answer_context(request, run.proposal, with_diff=True)
                                  if full_answer_context is None else full_answer_context)
            run.new_prompt = run.new_prompt.replace(answer_context, run.answer_context, 1)
            if not run.continued:
                run.prompt = run.new_prompt
            elif not await asyncio.to_thread(session_cleanup.task_session_exists, canonical_ai(request["agent_id"]), run.continue_session_id):
                self.fall_back_to_new_session(request, run)
                run.prompt = run.new_prompt
        if (run.continued and canonical_ai(request["agent_id"]) == "Antigravity"
                and not conversation_exists(run.continue_session_id)):
            if request.get("strict_resume"):
                raise ValueError(server_text(None, "task_launch_session_missing"))
            self.fall_back_to_new_session(request, run)
            run.prompt = run.new_prompt

    def fall_back_to_new_session(self, request, run):
        run.continued = False
        run.report_fields.setdefault("session_continue", dict(session_id=run.continue_session_id))["fallback"] = "new"
        request.pop("continue_session_id", None)
        run.continue_session_id = None
        run.prompt = run.new_prompt

    def task_answer_context(self, request, proposal, *, with_diff=False, both=False):
        scope = self.task_scope(proposal, request)
        if both:
            return asyncio.to_thread(_render_answer_contexts, self.core.root, copy_state(self.core.state),
                                     deepcopy(request), scope=scope)
        return asyncio.to_thread(_render_answer_context, self.core.root, copy_state(self.core.state), deepcopy(request),
                                 with_diff=with_diff, scope=scope)

    async def _answer_prompt_with_diff(self, request, run):
        return run.new_prompt.replace(run.answer_context,
            await self.task_answer_context(request, run.proposal, with_diff=True), 1)
