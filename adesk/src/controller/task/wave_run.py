# -*- coding: utf-8 -*-
from __future__ import annotations

import asyncio
from copy import deepcopy
import os
from pathlib import Path
import re
import shutil
import subprocess

from adesk.scripts.test_gate import set_app_scope
from ...cli_runner.progress import reset_clock
from ...cli_runner.process import kill_verified_tree, process_created_at, process_start_id
from ...conversation.basics import all_requests
from ...conversation.desk_guide import delegate_python, verification_command
from ...conversation.prompt_files import render_prompt
from ...fileio import atomic_json, normalize_rel_path, read_json
from ...git import host_commit
from ...identity import canonical_ai
from ...plan import board_files as plan_board_files, document as plan_document
from ...plan.lifecycle import exhaustion_entry
from ...plan.proposals_state import require_proposal
from ...project import project_map
from ...storage.store_settings import is_test_enabled, setting_value, state_settings
from ...task import delegation_states
from ...task.wave_status import wave_ended, wave_status
from ...texts import server_text

_STATE_KEYS = {
    delegation_states.ITEM_DONE: "chat_delegation_done",
    delegation_states.ITEM_BOUNDARY_VIOLATION: "chat_delegation_boundary_violation",
    delegation_states.ITEM_RUN_ERROR: "chat_delegation_run_error",
    delegation_states.ITEM_SKIPPED: "chat_delegation_skipped",
    delegation_states.ITEM_CANCELLED: "chat_delegation_cancelled",
}
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
WAVE_EXIT_WAIT_SECONDS = 10
WAVE_REPORT_NAME = "wave_report.md"
WAVE_RESULT_NAME = "wave_result.json"
_QUESTION_HEAD = re.compile(r"[#>*\s]*사용자 확인 필요\**\s*[:：]\**")


def _report_text(path):
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace") if path else ""
    except OSError:
        return ""


def _paragraph(source, limit):
    lines = []
    for line in source:
        cleaned = line.strip()
        if not cleaned:
            if lines:
                break
            continue
        if not cleaned.startswith(("#", "|", "```")):
            lines.append(cleaned)
    return re.sub(r"\s+", " ", " ".join(lines)).translate(str.maketrans("[]", "()")).replace("`", "")[:limit]


def _question(text):
    lines = text.lstrip("\ufeff \t\r\n").splitlines()
    head = _QUESTION_HEAD.match(lines[0]) if lines else None
    return None if head is None else _paragraph([lines[0][head.end():], *lines[1:]], 2000)


def item_sessions(item):
    rows = [*(item.get("previous_sessions") or []), dict(cli=item.get("session_cli"), session_id=item.get("session_id"))]
    return [dict(cli=row["cli"], session_id=row["session_id"]) for row in rows
            if isinstance(row, dict) and isinstance(row.get("cli"), str) and isinstance(row.get("session_id"), str)
            and row["session_id"]]


def delegated_sessions(runtime_dir):
    folder = Path(runtime_dir)
    found = set()
    facts = read_json(folder / WAVE_RESULT_NAME)
    for row in (facts.get("items") or []) if isinstance(facts, dict) else []:
        for session in (row.get("sessions") or []) if isinstance(row, dict) else []:
            if isinstance(session, dict) and isinstance(session.get("cli"), str) and isinstance(session.get("session_id"), str):
                found.add((session["cli"], session["session_id"]))
    batches = folder / "delegation_batches"
    for path in sorted(batches.glob("*.json")) if batches.is_dir() else []:
        batch = read_json(path)
        for item in (batch.get("items") or []) if isinstance(batch, dict) else []:
            if isinstance(item, dict):
                found.update((row["cli"], row["session_id"]) for row in item_sessions(item))
        for marker in sorted(path.with_suffix("").glob("*.session")):
            saved = read_json(marker)
            if isinstance(saved, dict) and isinstance(saved.get("cli"), str):
                found.update((saved["cli"], value) for value in saved.get("session_ids") or []
                             if isinstance(value, str) and value)
    return found


def _list(name, rows):
    return f"[{name}]\n" + "\n".join(f"- {row}" for row in rows) + f"\n[/{name}]" if rows else ""


class TaskWaveRunMixin:
    def wave_verification_command(self, proposal, quick):
        return verification_command(self.core.root, proposal["id"]) + (["--quick"] if quick else [])

    def wave_plan(self, request, proposal, steps, *, sections=None):
        if sections is None:
            sections = plan_document.proposal_sections(proposal)
        executor = request.get("executor") or {}
        executors = request.get("wave_executors") or {}
        try:
            delegator = canonical_ai(request["applicant_agent_id"])
        except (KeyError, ValueError):
            delegator = "ADesk"
        limit = setting_value(self.core.state, "delegation_max_running", 5)
        items, bodies = [], {}
        for index, step in enumerate(steps, 1):
            item = dict(id=f"d{index}", assignment=step["title"], difficulty=step.get("difficulty") or "standard",
                        files=[path for path in step.get("files", [])
                               if normalize_rel_path(path).rstrip("/") != project_map.MAP_NAME])
            selected = executors.get(step["key"]) or (executor if executor.get("choice") == "custom" else {})
            item.update({key: selected[key] for key in ("cli", "model", "effort") if selected.get(key)})
            items.append(item)
            bodies[item["id"]] = render_prompt(
                "4_step.md", "wave_item", plan_path=proposal["plan_path"], step=step["number"], value_0=step["title"],
                value_1=plan_document.reading_range_guide(proposal, step=step["number"], sections=sections),
                map_path=project_map.MAP_NAME,
                value_2=plan_document.step_section(proposal, step["number"], sections=sections))
        plan = dict(version=1, task_id=f"wave-{request['id'][:12]}", delegator=delegator, max_parallel=limit,
                    groups=[[item["id"] for item in items]], items=items, app_verification=True, keep_session=True)
        return plan, bodies

    async def run_wave(self, request, run):
        proposal = require_proposal(self.core.state, request["proposal_id"])
        if (proposal.get("approval_id") != request["approval_id"] or proposal.get("run_id") != run.run_id
                or request.get("project_root") != self.core.root):
            raise ValueError(server_text(None, "task_launch_binding_changed"))
        proposal = run.proposal = dict(proposal, executor=request["executor"])
        runtime_dir = run.runtime_dir = self.core.store.runtime_dir(self.core.root, request["agent_id"], request["id"])
        document, sections = plan_document.load_for_execution(proposal)
        steps = [next(s for s in document["steps"] if s["key"] == key) for key in request["wave_steps"]]
        chat, review = self.parts.chat, self.parts.task_review
        instructions = await review.take_wave_instructions(request)
        try:
            note = (render_prompt("4_step.md", "wave_instruction", value_0="\n\n".join(instructions.values()))
                    if instructions else "")
            if request.get("wave_retry"):
                plan_path, source_batch = self.copy_wave_source(request["wave_retry"], runtime_dir)
                batch_path, started = await self.retry_wave_items(
                    plan_path, source_batch, runtime_dir, request["wave_retry"], note)
            else:
                plan, bodies = self.wave_plan(request, proposal, steps, sections=sections)
                if note:
                    bodies = {item_id: f"{body}\n\n{note}" for item_id, body in bodies.items()}
                plan["executor_usage"] = await self.read_executor_usage(state_settings(self.core.state))
                plan["agents"] = deepcopy(state_settings(self.core.state)["agents"])
                batch_path, started = await chat.start_delegation_batch(
                    plan, bodies, root=self.core.root, runtime_dir=runtime_dir, prefix="wave", tag=request["id"][:12])
            run.wave_batch_path = batch_path
            self._check_wave_started(batch_path, started)
        except BaseException as error:
            await review.finish_wave_instructions(request, instructions, error)
            raise
        await review.finish_wave_instructions(request, instructions)
        try:
            batch, cleanup = await self._watch_wave(request, runtime_dir, batch_path)
            verification = None
            if cleanup is None and is_test_enabled(self.core.state):
                quick = not (request.get("report_context") or {}).get("last_step")
                verification = await self.run_wave_verification(proposal, runtime_dir, quick)
        except asyncio.CancelledError:
            await chat.terminate_delegation_batch_async(batch_path)
            raise
        facts = await self.wave_facts(request, steps, batch, verification)
        exhausted = [dict(row["exhaustion"], done=True) if row["done"] and row["question"] is None
                     else row["exhaustion"] for row in facts["items"] if row.get("exhaustion")]
        if exhausted:
            run.report_fields["wave_exhaustions"] = exhausted
        if cleanup is None:
            self.record_wave_board(request, run, facts)
        else:
            facts.update(completed=False, staging=[], process_cleanup=cleanup)
        run.raw_text = wave_report_text(facts)
        run.result = dict(returncode=0, text=run.raw_text)
        (Path(runtime_dir) / WAVE_REPORT_NAME).write_text(run.raw_text, encoding="utf-8", errors="replace")
        atomic_json(Path(runtime_dir) / WAVE_RESULT_NAME, facts)
        self._take_task_board(request, run)
        self.read_task_outcome(request, run)

    def _check_wave_started(self, batch_path, started):
        if batch_path is None or not batch_path.exists():
            detail = (getattr(started, "stderr", "") or getattr(started, "stdout", "") or "").strip()
            raise RuntimeError(server_text(None, "task_wave_start_failed",
                                           detail=detail or f"exit {getattr(started, 'returncode', None)}"))

    async def _watch_wave(self, request, runtime_dir, batch_path):
        chat = self.parts.chat
        batch = await chat.watch_delegation_batch(
            runtime_dir, batch_path, request=request, emit=lambda event: chat.on_request_event(request, event))
        loop = asyncio.get_running_loop()
        deadline = loop.time() + WAVE_EXIT_WAIT_SECONDS
        while True:
            if await asyncio.to_thread(wave_ended, batch_path):
                return batch, None
            if loop.time() >= deadline:
                break
            await asyncio.sleep(0.1)
        errors = await chat.terminate_delegation_batch_async(batch_path)
        ended, latest = await asyncio.to_thread(wave_status, batch_path)
        return latest or batch, dict(ended=ended, errors=errors)

    def wave_result(self, agent_id, request_id):
        folder = Path(self.core.store.runtime_dir(self.core.root, agent_id, request_id))
        facts = read_json(folder / WAVE_RESULT_NAME)
        return facts if isinstance(facts, dict) else {}

    def record_wave_board(self, request, run, facts):
        written = {}
        for previous in all_requests(self.core.state):
            if (previous.get("wave_delegated") and previous.get("proposal_id") == request["proposal_id"]
                    and previous["id"] != request["id"]):
                for row in self.wave_result(previous["agent_id"], previous["id"]).get("items") or []:
                    if row.get("board_line"):
                        written[row["step"]] = row["board_line"]
        changes = []
        for row in facts["items"]:
            old = written.get(row["step"])
            if old:
                row["board_line"] = old
            if row["done"] and row["question"] is None:
                line = "- " + server_text(None, "task_wave_summary_step", step=row["step"],
                                          text=row["summary"] or server_text(None, "task_wave_no_report"))
                if line != old:
                    changes.append((row, old, line))
        if not changes:
            return
        try:
            plan_path = run.proposal["plan_path"]
            ai = plan_board_files.load(self.core.root, plan_path)["ai_text"]
            title = plan_board_files.AI_SECTIONS[0]
            lines = plan_board_files.subsections(ai).get(title, "").split("\n")
            for _, old, line in changes:
                if old in lines:
                    lines[lines.index(old)] = line
                else:
                    lines.append(line)
            body = "\n".join(lines).strip("\n")
            plan_board_files.write(self.core.root, plan_path,
                                   ai_text=plan_board_files.replace_subsection(ai, title, body))
        except (OSError, ValueError) as exc:
            run.board_errors.append(server_text(None, "task_board_write_failed", detail=exc))
            return
        for row, _, line in changes:
            row["board_line"] = line

    async def run_wave_verification(self, proposal, runtime_dir, quick):
        folder = Path(runtime_dir) / "verification"
        folder.mkdir(parents=True, exist_ok=True)
        output = folder / "output.txt"
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        set_app_scope(env, is_test_enabled(self.core.state))
        with output.open("wb") as handle:
            try:
                process = await asyncio.create_subprocess_exec(
                    *self.wave_verification_command(proposal, quick), cwd=str(self.core.root),
                    stdin=subprocess.DEVNULL, stdout=handle, stderr=subprocess.STDOUT, env=env,
                    creationflags=_NO_WINDOW)
            except OSError as error:
                return dict(code=None, path=output, error=str(error))
            created_at = process_created_at(process.pid)
            start_id = process_start_id(process.pid)
            try:
                code = await process.wait()
            except asyncio.CancelledError:
                kill_verified_tree(process.pid, created_at, start_id)
                raise
        return dict(code=code, path=output, error=None)

    def copy_wave_source(self, spec, runtime_dir):
        source = Path(self.core.store.runtime_dir(self.core.root, spec["agent_id"], spec["request_id"]))
        runtime_dir = Path(runtime_dir)
        plans = sorted(source.glob("wave_plan_*.json"))
        batches = sorted((source / "delegation_batches").glob("*.json"))
        if not plans or not batches:
            raise RuntimeError(server_text(None, "task_wave_start_failed",
                                           detail=server_text(None, "task_wave_retry_source_missing")))
        shutil.copytree(source / "delegation_batches", runtime_dir / "delegation_batches", dirs_exist_ok=True)
        plan_path = runtime_dir / plans[-1].name
        shutil.copyfile(plans[-1], plan_path)
        return plan_path, runtime_dir / "delegation_batches" / batches[-1].name

    async def retry_wave_items(self, plan_path, batch_path, runtime_dir, spec, note=""):
        entries = spec["items"]
        plan = read_json(plan_path)
        if isinstance(plan, dict):
            changes = {entry["item"]: entry["executor"] for entry in entries if entry.get("executor")}
            for item in plan.get("items") or []:
                if executor := changes.get(item["id"]):
                    for key in ("cli", "model", "effort"):
                        if executor.get(key):
                            item[key] = executor[key]
                        else:
                            item.pop(key, None)
            plan["executor_usage"] = (spec["usage"] if "usage" in spec else
                                      await self.read_executor_usage(state_settings(self.core.state)))
            plan["agents"] = deepcopy(state_settings(self.core.state)["agents"])
            atomic_json(plan_path, plan)
        runtime_dir = Path(runtime_dir)
        feedback = runtime_dir / "wave_feedback"
        feedback.mkdir(exist_ok=True)
        for entry in entries:
            path = feedback / (entry["item"] + ".md")
            path.write_text("\n\n".join(filter(None, [entry["feedback"], note])), encoding="utf-8", errors="replace")
        chat = self.parts.chat
        env = chat.delegation_script_env(runtime_dir, self.core.state)
        command = [delegate_python(), str(Path(chat.delegate_scripts_dir()) / "delegate_batch.py"), "retry",
                   "--plan", str(plan_path), "--batch", batch_path.stem, *(entry["item"] for entry in entries),
                   "--feedback", str(feedback),
                   "--cd", str(self.core.root), "--scripts-dir", str(chat.delegate_scripts_dir())]
        started = await chat.run_delegation_start(command, self.core.root, env, lambda result: batch_path)
        return (batch_path if getattr(started, "returncode", 1) == 0 else None), started

    async def wave_facts(self, request, steps, batch, verification):
        root = self.core.root
        items = {item.get("id"): item for item in (batch or {}).get("items") or [] if isinstance(item, dict)}
        preexisting = set(((request.get("git_baseline") or {}).get("changes") or {}))
        completed = isinstance(batch, dict) and batch.get("status") == delegation_states.BATCH_FINISHED
        rows, staging, held = [], [], []
        spec = request.get("wave_retry")
        earlier = {row.get("item"): row for row in
                   (self.wave_result(spec["agent_id"], spec["request_id"]).get("items") or [] if spec else [])}
        if verification is not None:
            completed = completed and verification["code"] == 0
            verification = dict(code=verification["code"], error=verification["error"],
                                output=Path(verification["path"]).as_posix())
        retried = {entry["step"] for entry in (spec or {}).get("items") or []}
        for index, step in enumerate(steps, 1):
            prior = earlier.get(f"d{index}")
            if prior and step["key"] not in retried:
                rows.append(prior)
                completed = completed and prior["done"] and prior.get("question") is None
                continue
            item = items.get(f"d{index}") or {}
            state = item.get("class") or delegation_states.RESULT_NOT_RUN
            done = state == delegation_states.ITEM_DONE
            report_path = str(item.get("report_path") or "").replace("\\", "/")
            text = _report_text(report_path)
            question = _question(text) if done else None
            completed = completed and done and question is None
            unstaged = (earlier.get(f"d{index}") or {}).get("unstaged") or []
            changed = list(dict.fromkeys(
                [*unstaged, *(normalize_rel_path(path) for path in item.get("actual_changed") or [])]))
            executor = item.get("executor") or {}
            rows.append(dict(step=step["number"], title=step["title"], item=f"d{index}", result=state, done=done,
                             executor=executor,
                             changed_files=changed, report_path=report_path,
                             additional_files=list(item.get("additional_files") or []),
                             summary=_paragraph(text.splitlines(), 600), question=question,
                             sessions=item_sessions(item),
                             unstaged=changed if question is not None or unstaged and not done else []))
            exhaustion = item.get("exhaustion")
            if isinstance(exhaustion, dict) and exhaustion:
                _, reset = await self.executor_reset(executor, exhaustion)
                rows[-1]["exhaustion"] = exhaustion_entry(
                    executor.get("cli"), executor.get("model"), dict(exhaustion, resets_at=reset), step["key"])
        for row in rows:
            if row["done"] and row.get("question") is None:
                for path in row["changed_files"]:
                    if not host_commit.protected_path(root, path):
                        (held if path in preexisting else staging).append(path)
        return dict(completed=completed, verification=verification, items=rows,
                    staging=list(dict.fromkeys(staging)), held_files=list(dict.fromkeys(held)),
                    retried_step="·".join(s["number"] for s in steps if s["key"] in retried) or None)


def wave_report_text(facts):
    checks, summary, deviations = [], [], []
    verification = facts["verification"]
    if verification is not None:
        passed = verification["code"] == 0
        detail = (server_text(None, "task_wave_verify_failed", detail=verification["error"]) if verification["error"]
                  else server_text(None, "task_wave_check_verify_detail", code=verification["code"],
                                   path=verification["output"]))
        checks.append(f"{'통과' if passed else '실패'}: {server_text(None, 'task_wave_check_verify')}: {detail}")
    if facts.get("retried_step"):
        deviations.append(server_text(None, "task_wave_retried", step=facts["retried_step"]))
    for row in facts["items"]:
        if row.get("exhaustion"):
            clock = reset_clock(row["exhaustion"]["resets_at"])
            label = (server_text(None, "task_wave_exhausted_reset", time=clock) if clock
                     else server_text(None, "task_wave_exhausted"))
        else:
            label = server_text(None, _STATE_KEYS.get(row["result"], "chat_delegation_not_run"))
        name = server_text(None, "task_wave_check_item", step=row["step"], item=row["item"])
        detail = server_text(None, "task_wave_check_item_detail", state=label, count=len(row["changed_files"]),
                             path=row["report_path"] or "-")
        checks.append(f"{'통과' if row['done'] else '실패'}: {name}: {detail}")
        summary.append(server_text(None, "task_wave_summary_step", step=row["step"],
                                   text=row["summary"] or server_text(None, "task_wave_no_report")))
        if row["additional_files"]:
            deviations.append(server_text(None, "task_wave_outside_files", step=row["step"],
                                          files=", ".join(row["additional_files"])))
        if row["result"] == delegation_states.ITEM_BOUNDARY_VIOLATION:
            deviations.append(server_text(None, "task_wave_boundary", step=row["step"], item=row["item"]))
    held = facts["held_files"]
    questions = [server_text(None, "task_wave_question", step=row["step"], path=row["report_path"],
                             text=row["question"] or server_text(None, "task_wave_no_report"))
                 for row in facts["items"] if row["question"] is not None]
    cleanup = facts.get("process_cleanup")
    if cleanup is not None:
        key = "task_wave_exit_reaped" if cleanup["ended"] and not cleanup["errors"] else "task_wave_exit_unresolved"
        detail = server_text(None, key)
        checks.append(f"실패: {detail}")
        checks.extend(f"실패: {error}" for error in cleanup["errors"])
        questions = []
    status = "질문" if questions else "완료" if facts["completed"] else "실패"
    return "\n".join(filter(None, [
        f"[작업결과]{status}[/작업결과]",
        "[요약]" + "\n".join(summary) + "[/요약]",
        _list("검사", checks),
        _list("계획차이", deviations),
        _list("남은문제", [server_text(None, "task_wave_preexisting", files=", ".join(held))] if held else []),
        _list("스테이징", facts["staging"]),
        _list("사용자질문", questions),
    ]))
