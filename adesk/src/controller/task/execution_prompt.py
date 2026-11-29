# -*- coding: utf-8 -*-
from __future__ import annotations

from ...texts import server_text
import asyncio
import json
from copy import deepcopy

from ...cli_runner.agy_conversations import conversation_exists
from ...conversation import desk_guide, session_resume
from ...conversation.basics import all_messages, all_requests
from ...conversation.desk_guide import (
    chat_usage_set, marker_format_block, select_usage_sets, stage_chat_set,
    step_usage_set, task_usage_set,
)
from ...conversation.prompt_files import render_prompt
from ...conversation.prompt_items import APPROVAL_NOTE_PRIORITY_RULE
from ...git import host_commit, host_staging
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
from .report import board_unchanged, task_answer_context as _render_answer_context
from .step_return import prompt as step_return_prompt
from ...cli_runner import session_cleanup

MAP_TASK_GUIDE = (
    f"추가·이동·삭제하거나 책임이 바뀐 파일은 {project_map.MAP_NAME}의 행을 현재 상태로 갱신하세요. "
    f"{project_map.MAP_ROW_RULE}"
)
BOARD_AI_PROMPT_LIMIT = 1500
BOARD_EDIT_RULE = "AI용 보드 파일만 직접 고치세요. 사람용 보드 파일은 고치지 마세요."


def format_task_footer(map_rows, task_temporary, git_summary=None, settings=None, *, include_start=True) -> str:
    lines = [render_prompt("4_step.md", "footer", value_0=map_rows,
                           value_1=f"{MAP_TASK_GUIDE} {project_map.map_language_rule(settings)}",
                           value_2=task_temporary)] if include_start else []
    if git_summary is not None:
        lines.append(f"프로젝트 Git 요약(앱이 읽은 값):\n{git_summary}")
    return "\n".join(lines) + "\n"


def _board_ai_prompt_block(current_board, board_path="", limit=BOARD_AI_PROMPT_LIMIT, *, step=None, later=None):
    ai_text = (current_board or {}).get("ai_text", "")
    if not ai_text.strip():
        return ""
    notice = (f"[보드 AI층] 지금 단계는 {step}입니다. 보드 AI층에는 단계 {later}까지 끝난 뒤의 기록이 있습니다. "
              f"단계 {step} 범위만 구현하고, AI용 보드 파일은 다른 단계 기록을 지우지 말고 단계 {step}에 관한 줄만 고치세요.\n"
              if step and later else "")
    body_text = ai_text
    if len(body_text) > limit:
        path = board_path or (current_board or {}).get("ai_path", "")
        return notice + f"[보드 AI층] {path} — 작업 전에 AI층을 읽으세요. 갱신할 때는 기존 내용을 이어서 쓰세요. {BOARD_EDIT_RULE}"
    return notice + f"[보드 AI층] 갱신할 때는 기존 내용을 이어서 쓰세요. {BOARD_EDIT_RULE}\n" + body_text


class TaskExecutionPromptMixin:
    async def prepare_task_prompt(self, request, run):
        self.core.runner.task_no_output_alert_seconds = setting_value(self.core.state, "task_no_output_alert_seconds", 600)
        self.parts.chat.prepare_memory(request)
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
        structure_text = await asyncio.to_thread(project_map.index_block, self.core.root)
        document = plan_document.load(proposal)
        target = next((step for step in document.get("steps", [])
                       if step.get("key") == request.get("target_step")), None)
        steps = [target] if target else document.get("steps", [])
        map_paths = list(dict.fromkeys(path for step in steps for path in step.get("files", [])))
        read_paths = list(dict.fromkeys(path for step in steps for path in step.get("read_files", [])
                                       if path not in map_paths))
        map_rows = await asyncio.to_thread(project_map.task_rows_block, self.core.root, map_paths,
                                          other_paths=read_paths)
        git_summary = (await asyncio.to_thread(host_commit.status_summary, self.core.root)
                       if canonical_ai(request["agent_id"]) == "Antigravity" else None)
        run.session_blocks = {
            "board": {"key": board_path}, "git": {"key": git_summary}, "marker_format": marker_format_block(),
        }
        request["delegation_data_dir"] = str(self.core.store.data_dir)
        request["delegation_git_scope"] = self.task_scope(proposal, request)
        approval_note = proposal.get("approval_note", "")
        has_approval_note = bool(isinstance(approval_note, str) and approval_note.strip())
        reading_range = plan_document.reading_range_guide(proposal, step=target["number"] if target else None)
        test_refs_line = await asyncio.to_thread(plan_test_refs.prompt_line, self.core.root, steps)
        board_ai_block = _board_ai_prompt_block(current_board, board_path, step=target and target["number"],
            later=target and plan_progress.later_done(document, proposal.get("plan_progress"), target["key"]))
        plan_range_line = f"{reading_range}\n" if reading_range else ""
        test_refs_section = f"{test_refs_line}\n" if test_refs_line else ""
        note_priority_section = f"{APPROVAL_NOTE_PRIORITY_RULE}\n" if has_approval_note else ""
        board_ai_section = f"{board_ai_block}\n" if board_ai_block else ""
        answer_context = (await self.task_answer_context(request, proposal) if request.get("task_answer") else "")
        executions = [request_for_message(self.core.state, m) for m in all_messages(self.core.state)
                      if (m.get("call") or {}).get("kind") == "task"]
        executions.extend(all_requests(self.core.state))
        previous = next((r for r in reversed(executions)
                         if r and r["id"] != request["id"] and r.get("agent_id") == request["agent_id"]
                         and (run.continued and r.get("session_id") == run.continue_session_id
                              or request.get("retry_of") and r.get("run_id") == request["retry_of"])), {})
        direct = bool(request.get("continue_applicant_session") or
                      previous.get("continue_applicant_session") and
                      (run.continued or request.get("retry_choice") == "previous"))
        if direct:
            request["continue_applicant_session"] = True
        room = require_room(self.core.state, request["room_id"])
        record = session_resume.get_record(room, self.parts.chat.session_slot(request), request["model"]) if direct and run.continued else None
        if not record or record.get("session_id") != run.continue_session_id:
            record = dict(blocks=previous.get("usage_blocks", {}))
        options = dict(desk_memory=request.get("desk_memory_dir", ""))
        chat = chat_usage_set(self.core.state, request=request, structure_block=structure_text,
                              room_id=request["room_id"], **options) if direct else ""
        applicant = ""
        task = task_usage_set(self.core.state, room_id=request["room_id"], chat_received=direct, **options)
        preexisting = [path for path in host_staging.unstaged_preexisting(request.get("git_baseline"))
                       if path != proposal["plan_path"]]
        preexisting_section = (render_prompt("4_step.md", "preexisting_files",
                                             value_0="\n".join(f"- {path}" for path in preexisting)) + "\n"
                               if preexisting else "")

        def step_start(board_section):
            body = render_prompt("4_step.md", "plan", plan_path=proposal["plan_path"],
                value_0=plan_range_line, value_1=test_refs_section, value_2=approval_note,
                value_3=note_priority_section, step_start=board_section)
            body = desk_guide.task_step_rules(self.core.state, proposal.get("executor"), request.get("report_context") or {}) + "\n" + body
            body += preexisting_section
            body += format_task_footer(map_rows, task_temporary, settings=get_settings(self.core.state))
            return step_usage_set(start=body, state=self.core.state, plan_path=proposal["plan_path"],
                step=target["number"] if target else "전체", task_id=proposal["id"], room_id=request["room_id"])

        start = step_start(board_ai_section)
        board_same = bool(request.get("task_answer")) and board_unchanged(request["task_answer"], current_board)
        resume = step_usage_set(include_start=False, git_summary=git_summary,
            resume=request.get("retry_context", "")
                   + answer_context + step_return_prompt(request))
        identity = json.dumps([proposal["id"], proposal.get("plan_path"), request["approval_id"],
                               request.get("target_step"),
                               plan_document.step_section(proposal, target["number"]) if target else ""],
                              ensure_ascii=False)
        structure = structure_text if direct and not request.get("work_root") else ""
        if structure:
            run.session_blocks["structure"] = {"key": structure}
        options = dict(chat=chat, structure=structure, applicant=applicant, task=task, implementing=True, direct=direct, step_start=start,
                       step_identity=identity, resume=resume, working=direct,
                       stage_state=stage_chat_set(self.core.state, request["room_id"], include_state=True, include_board=False,
                                                  call="task"))
        fresh = select_usage_sets(**options)
        if run.continued and board_same:
            options["step_start"] = step_start("")
        selected = select_usage_sets(record=record if run.continued else None, **options)
        if request.get("task_answer") and "step_start" not in selected:
            board_resume = "" if board_same else render_prompt("4_step.md", "question", board_path=board_path)
            selected["step_resume"] = step_usage_set(include_start=False, git_summary=git_summary,
                resume="\n".join(filter(None, [request.get("retry_context", "")
                    + answer_context + step_return_prompt(request), board_resume])))
        retry_block = request.get("retry_instruction_block", "")
        order = ("chat", "structure", "applicant", "stage_chat", "task", "step_start", "step_resume")
        run.new_prompt = retry_block + "\n".join(fresh[key] for key in order if key in fresh)
        run.prompt = retry_block + "\n".join(selected[key] for key in order if key in selected)
        for name, body in (("chat_guide", chat), ("applicant_guide", applicant), ("task_guide", task), ("step_start", identity)):
            if body:
                run.session_blocks[name] = dict(key=body)
        await self._choose_task_session(request, run, answer_context)

    async def _choose_task_session(self, request, run, answer_context):
        if request.get("task_answer"):
            run.answer_context = await self.task_answer_context(request, run.proposal, with_diff=True)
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
        run.prompt = run.new_prompt

    def task_answer_context(self, request, proposal, *, with_diff=False):
        return asyncio.to_thread(_render_answer_context, self.core.root, deepcopy(self.core.state), deepcopy(request),
                                 with_diff=with_diff, scope=self.task_scope(proposal, request))

    async def _answer_prompt_with_diff(self, request, run):
        return run.new_prompt.replace(run.answer_context,
            await self.task_answer_context(request, run.proposal, with_diff=True), 1)
