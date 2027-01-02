# -*- coding: utf-8 -*-
from __future__ import annotations

from ...conversation import request_states
from ...texts import server_text
import asyncio
import os
import re
from pathlib import Path

from ... import finish_trace
from ...cli_runner import SessionResumeError, claude_api_billing
from ...cli_runner.call_usage import merge_call_usage
from ...conversation import session_resume
from ...conversation.desk_guide import call_tools_guide
from ...fileio import read_json
from ...identity import CLI_PROVIDERS, canonical_ai
from ...storage.store_settings import state_settings
from ...task import delegation_pick as task_delegation_pick
from ..conversation import billing_request
from .report import task_scope_ended as _task_scope_ended
from . import stop_wait
from .stop_wait import run_with_stop_resume


_RECORD_NAME = re.compile(rf"\d{{8}}T\d{{6}}Z-(?:{'|'.join(re.escape(cli) for cli in CLI_PROVIDERS)})-[0-9a-f]{{8}}\.json")


def _record_paths(root):
    try:
        with os.scandir(root) as scan:
            entries = list(scan)
    except OSError:
        return []
    found = [root / entry.name for entry in entries if _RECORD_NAME.fullmatch(entry.name)]
    for entry in entries:
        if entry.name not in ("temporary", "verification") and entry.is_dir(follow_symlinks=False):
            found.extend(path for path in (root / entry.name).rglob("*.json") if _RECORD_NAME.fullmatch(path.name))
    return found


def _collect_delegations(runtime_dir):
    records, unreadable = [], 0
    root = Path(runtime_dir)
    paths = set((root / "delegations").glob("*.json"))
    paths.update(_record_paths(root))
    for path in sorted(paths):
        record = read_json(path)
        if (isinstance(record, dict) and type(record.get("version")) is int and record["version"] == 1
                and isinstance(record.get("delegate"), dict)
                and record["delegate"].get("cli") in CLI_PROVIDERS
                and isinstance(record["delegate"].get("model"), str) and record["delegate"]["model"]):
            records.append(record)
        else:
            unreadable += 1
    return records, unreadable


class TaskExecutionCallMixin:
    async def call_task_cli(self, request, run):
        await billing_request.publish_request(self.parts.chat, request)
        if "billing" in request:
            run.report_fields["billing"] = request["billing"]
        channel = self.parts.cli_runs.open_request_program_channel(request, run.runtime_dir)
        try:
            program_line = call_tools_guide(self.core.state, channel, task=True)
            prompt = f"{run.prompt}\n{program_line}" if program_line else run.prompt
            result = await self.parts.chat.run_task_with_live_input(
                request, prompt, self.core.profiles.get(request["agent_id"]),
                run.runtime_dir, self.core.root, run.delegation_progress,
            )
            if claude_api_billing.should_retry(state_settings(self.core.state), request, result, run.api_fallback_attempted):
                session_id = result.get("session_id") or run.continue_session_id
                if session_id and _task_scope_ended(result):
                    run.api_fallback_attempted = True
                    request.update(billing="api", continue_session_id=session_id)
                    run.report_fields["billing"] = "api"
                    await billing_request.publish_request(self.parts.chat, request)
                    run.continue_session_id, run.continued = session_id, True
                    run.report_fields["session_continue"] = dict(session_id=session_id, fallback=None)
                    previous_usage = result.get("usage") or {}
                    with self.parts.chat.using_session(session_id):
                        result = await self.parts.chat.run_task_with_live_input(
                            request, prompt, self.core.profiles.get(request["agent_id"]),
                            run.runtime_dir, self.core.root, run.delegation_progress,
                        )
                    result["usage"] = merge_call_usage(previous_usage, result.get("usage") or {})
        finally:
            if channel is not None:
                self.parts.cli_runs.close_program_request_channel(channel.channel_id)
        if request.get("billing") in ("api", "subscription"):
            result["billing"] = run.report_fields["billing"] = request["billing"]
        return result

    async def call_task_executor(self, request, run):
        await billing_request.prepare_request(self.core, request)
        head = await stop_wait.task_head(self.core.root)
        await run_with_stop_resume(self, request, run, head,
                                   lambda: self._call_task_first_turn(request, run))

    async def _call_task_first_turn(self, request, run):
        try:
            run.result = await self.call_task_cli(request, run)
        except SessionResumeError:
            if not run.continued or not request.get("task_answer"):
                raise
            owner = request.get("process_owner")
            if ((owner and (owner.get("cleanup_status") != "reaped"
                            or not _task_scope_ended(dict(process_ended=True, scope_evidence=owner.get("scope_evidence", {})))))
                    or not owner and request.get("pid") is not None):
                raise RuntimeError(server_text(None, "task_execution_scope_unconfirmed"))
            self.fall_back_to_new_session(request, run)
            run.prompt = await self._answer_prompt_with_diff(request, run)
            run.result = await self.call_task_cli(request, run)
        result = run.result
        if (not (request.get("billing") == "api" and result.get("exhaustion"))
                and run.continued and request.get("task_answer")
                and (result.get("returncode", 0) != 0 or result.get("execution_error")
                     or result.get("session_id") and result["session_id"] != run.continue_session_id)):
            if not _task_scope_ended(result):
                raise RuntimeError(server_text(None, "task_execution_scope_unconfirmed"))
            self.fall_back_to_new_session(request, run)
            run.prompt = await self._answer_prompt_with_diff(request, run)
            previous_usage = result.get("usage") or {}
            result = run.result = await self.call_task_cli(request, run)
            result["usage"] = merge_call_usage(previous_usage, result.get("usage") or {})
        if (run.continued and canonical_ai(request["agent_id"]) == "Claude"
                and result.get("returncode", 0) != 0
                and type((result.get("usage") or {}).get("num_turns")) is int
                and result["usage"]["num_turns"] == 0
                and "No conversation found with session ID" in result.get("execution_error", "")):
            if not _task_scope_ended(result):
                raise RuntimeError(server_text(None, "task_execution_scope_unconfirmed"))
            if request.get("strict_resume"):
                raise ValueError(server_text(None, "task_session_resume_failed_prefix") + result.get("execution_error", server_text(None, "task_session_existing_not_found")))
            self.fall_back_to_new_session(request, run)
            run.prompt = run.new_prompt
            result = run.result = await self.call_task_cli(request, run)
        run.raw_text = result.get("text", "")
        run.session_id = result.get("session_id")
        if request.get("strict_resume") and run.session_id and run.session_id != run.continue_session_id:
            raise ValueError(server_text(None, "task_session_id_changed"))
        if (run.continued and canonical_ai(request["agent_id"]) == "Antigravity"
                and run.session_id and run.session_id != run.continue_session_id):
            run.continued = False
            run.report_fields["session_continue"]["fallback"] = "new"
        if result.get("execution_error"):
            run.execution_error = result["execution_error"]
            self.record_model_failure(request, result)
        if result.get("returncode", 0) != 0:
            run.status = request_states.FAILED
        if not _task_scope_ended(result):
            raise RuntimeError(server_text(None, "task_execution_scope_unconfirmed"))

    async def _collect_session_and_delegations(self, request, run):
        session = run.result.get("session") or {} if isinstance(run.result, dict) else {}
        compacted = bool(session.get("compacted"))
        current = None
        if run.session_blocks and isinstance(run.result, dict):
            saved = run.previous_blocks if run.continued else {}
            current = {name: block for name, block in run.session_blocks.items()
                       if name == "step_start" or name.startswith("piece.")}
            succeeded = run.status in (request_states.COMPLETED, request_states.QUESTION) and not run.raised
            if not succeeded:
                has_output = (self.parts.chat.has_request_output(request["id"])
                              or bool((run.result.get("text") or run.raw_text or "").strip()))
                current = session_resume.blocks_for_failed_call(saved, current, has_output=has_output)
            merged = session_resume.usage_blocks(saved, current)
            if compacted:
                merged = {name: value for name, value in merged.items() if not name.startswith("piece.")}
            run.report_fields["usage_blocks"] = merged
        if run.continued and isinstance(run.result, dict):
            run.session_fields = dict(session_blocks=current if current is not None else run.session_blocks,
                                      session_tokens=session.get("context_tokens"),
                                      session_context_usage=session.get("context_usage"))
            if compacted:
                run.session_fields["session_compacted"] = True
        delegation_fields = {}
        runtime_dir = run.runtime_dir
        if runtime_dir is not None:
            records, unreadable = await asyncio.to_thread(_collect_delegations, runtime_dir)
            reports, warning = await asyncio.to_thread(task_delegation_pick.reconcile, runtime_dir, unreadable)
        else:
            records, reports, warning = [], None, None
        finish_trace.mark(request["id"], "delegation_reconcile")
        if records:
            delegation_fields["delegations"] = records
        if reports is not None:
            delegation_fields["delegation_reports"] = reports
        if warning:
            delegation_fields["delegation_warning"] = warning
        return delegation_fields
