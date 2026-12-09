# -*- coding: utf-8 -*-
from __future__ import annotations

from ..texts import server_text
import asyncio
import logging
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import psutil

from .cli_paths import cli_environment
from .call_usage import _collect_call_usage, json_output_events, split_context_usage
from .agy_acp import AgyAcp
from .claude_stream import ClaudeStream, encode_message, user_message
from .codex_stream import run_codex_conversation
from .defaults import DEFAULT_ENGINE_EFFORTS, DEFAULT_ENGINE_MODELS
from .engine_io import run_conversation_stream
from .task_output_watch import TaskOutputWatch
from . import agy_conversations
from . import engine_io
from . import process as cli_process

STREAM_LINE_LIMIT = 16 * 1024 * 1024


class SessionResumeError(RuntimeError):
    pass


def _chat_session_result(engine_name: str, stdout_lines: List[str], session_id: Optional[str]) -> dict:
    return chat_session_from_events(engine_name, json_output_events(stdout_lines), session_id)


def chat_session_from_events(engine_name: str, events, session_id: Optional[str]) -> dict:
    init_id = None
    result_id = None
    measurement = {"context_tokens": None}
    for event in events:
        if engine_name == "Claude":
            event = event.get("output") if isinstance(event.get("output"), dict) else event
            if event.get("type") == "system" and event.get("subtype") == "init":
                init_id = event.get("session_id") or init_id
            elif event.get("type") == "result":
                result_id = event.get("session_id") or result_id
                usage = event.get("usage")
                iterations = usage.get("iterations") if isinstance(usage, dict) else None
                if isinstance(iterations, list) and iterations and isinstance(iterations[-1], dict):
                    final = split_context_usage("Claude", iterations[-1])
                    if final["context_tokens"] is not None:
                        measurement = final
            elif event.get("type") == "assistant":
                message = event.get("message")
                usage = message.get("usage") if isinstance(message, dict) else None
                if isinstance(usage, dict):
                    measurement = split_context_usage("Claude", usage)
        else:
            if event.get("jsonrpc") == "2.0":
                result = event.get("result")
                if isinstance(result, dict) and isinstance(result.get("sessionId"), str):
                    init_id = result["sessionId"]
                continue
    returned_id = init_id or result_id or (session_id if engine_name == "Claude" else None)
    return {"session_id": returned_id, **measurement}


class ConversationMixin:
    def _run_claude_stream(self, request: Dict[str, Any], request_id: str, model: str, effort: str,
                           session_mode: Optional[str], session_id: Optional[str],
                           on_event: Optional[Callable[[Dict[str, Any]], None]]) -> ClaudeStream:
        return ClaudeStream(self, dict(request, id=request_id), model, effort, session_mode, session_id,
                            _chat_session_result, on_event)

    def _run_agy_stream(self, request: Dict[str, Any], request_id: str, model: str, effort: str,
                        session_mode: Optional[str], session_id: Optional[str],
                        on_event: Optional[Callable[[Dict[str, Any]], None]]) -> AgyAcp:
        return AgyAcp(self, dict(request, id=request_id), model, effort, session_mode, session_id,
                         _chat_session_result, on_event)

    async def run(
        self,
        request: Dict[str, Any],
        prompt: str,
        profile: Optional[Dict[str, Any]] = None,
        runtime_dir: Optional[Any] = None,
        on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> Dict[str, Any]:
        prepared = await self._prepare_conversation(request, profile, runtime_dir)
        output_watch = TaskOutputWatch(self, dict(request, id=prepared[0]), on_event)
        if output_watch.seconds <= 0:
            return await self._run_prepared(request, prompt, prepared, on_event)
        watcher = asyncio.create_task(output_watch.run())
        try:
            return await self._run_prepared(request, prompt, prepared, output_watch.emit, output_watch.touch)
        finally:
            watcher.cancel()
            await asyncio.gather(watcher, return_exceptions=True)

    async def _run_prepared(self, request, prompt, prepared, on_event, on_output=None):
        (request_id, engine_name, model, effort, session_mode, session_id,
         work_dir, process_cwd, executable, work_root) = prepared
        needs_attachment_dirs = any(a["kind"] in ("image", "file") for a in request.get("attachments", []))
        project_root = request.get("project_root")

        if engine_name == "Codex":
            try:
                return await run_codex_conversation(
                    self, request, request_id, model, effort, session_mode, session_id, on_event,
                    executable, prompt, work_dir, process_cwd, on_output=on_output,
                )
            except RuntimeError as err:
                if session_mode == "resume":
                    resumed_error = SessionResumeError(str(err))
                    resumed_error.usage = getattr(err, "usage", {})
                    raise resumed_error from err
                raise
        process, live, stdin_bytes = await self._spawn_conversation_stream(
            request, request_id, engine_name, executable, prompt, model, effort,
            session_mode, session_id, on_event, process_cwd, project_root, work_root, needs_attachment_dirs,
        )
        record = self._register_conversation_process(
            request, request_id, process, live, work_dir, process_cwd, project_root, on_event,
        )
        owner = record["owner"]
        stdout_lines: List[str] = []
        stderr_chunks: List[str] = []
        try:
            await run_conversation_stream(
                self, request, request_id, engine_name, process, live, stdin_bytes,
                owner, project_root, on_event, stdout_lines, stderr_chunks, on_output=on_output,
            )
        finally:
            await self._close_conversation_stream(request_id, engine_name, session_mode, process, live, record)
        return self._conversation_result(
            request, request_id, engine_name, session_mode, session_id, work_dir,
            process, live, stdout_lines, stderr_chunks,
        )

    async def _prepare_conversation(self, request, profile, runtime_dir):
        request_id = str(request.get("id") or uuid.uuid4().hex)
        if not request_id or "/" in request_id or "\\" in request_id or ".." in request_id:
            raise ValueError(server_text(None, "cli_request_id_invalid", request_id=request_id))
        if request_id in self._active_processes:
            raise RuntimeError(server_text(None, "cli_request_registered", request_id=request_id))

        agent_id = str(request.get("agent_id") or "")
        engine_name = self._resolve_engine_name(agent_id)

        chat_session = request.get("chat_session")
        session_mode = None
        session_id = None
        if "chat_session" in request:
            if not isinstance(chat_session, dict) or chat_session.get("mode") not in ("new", "resume"):
                raise ValueError(server_text(None, "cli_chat_session_mode_invalid"))
            session_mode = chat_session["mode"]
            session_id = chat_session.get("session_id")
            if (session_mode == "resume" or engine_name == "Claude") and not session_id:
                raise ValueError(server_text(None, "cli_session_id_required"))
            if session_id is not None and (
                not isinstance(session_id, str) or not re.fullmatch(r"[0-9A-Za-z][0-9A-Za-z_-]{0,127}", session_id)
            ):
                raise ValueError(server_text(None, "cli_session_id_invalid"))
            if engine_name == "Codex" and session_mode == "resume" and not request.get("project_root"):
                raise ValueError(server_text(None, "cli_codex_resume_root_required"))

        model = request.get("model") or (profile.get("model") if profile else None) or DEFAULT_ENGINE_MODELS.get(engine_name, "gemini-4-hydrogen")
        effort = request.get("effort") or (profile.get("effort") if profile else None) or DEFAULT_ENGINE_EFFORTS.get(engine_name, "medium")
        if engine_name == "Antigravity" and session_mode == "resume" and not agy_conversations.conversation_exists(session_id):
            raise SessionResumeError(server_text(None, "cli_agy_resume_missing"))

        if runtime_dir is None:
            raise ValueError(server_text(None, "cli_runtime_dir_required"))
        work_root = request.get("work_root")
        if work_root and (not Path(work_root).is_absolute() or not Path(work_root).is_dir()):
            raise ValueError(server_text(None, "cli_work_root_invalid", path=work_root))
        work_dir = Path(runtime_dir).resolve()
        work_dir.mkdir(parents=True, exist_ok=True)
        process_cwd = work_dir
        if work_root:
            process_cwd = Path(work_root).resolve()
        elif chat_session and chat_session.get("cwd"):
            process_cwd = Path(chat_session["cwd"]).resolve()
            process_cwd.mkdir(parents=True, exist_ok=True)
        if engine_name == "Codex" and session_mode == "resume":
            process_cwd = Path(work_root or request["project_root"]).resolve()

        executable = await asyncio.to_thread(engine_io.resolve_executable, engine_name, dict(profile or {}))
        if request_id in self._active_processes:
            raise RuntimeError(server_text(None, "cli_request_registered", request_id=request_id))

        return (request_id, engine_name, model, effort, session_mode, session_id,
                work_dir, process_cwd, executable, work_root)

    async def _spawn_conversation_stream(
        self, request, request_id, engine_name, executable, prompt, model, effort,
        session_mode, session_id, on_event, process_cwd, project_root, work_root, needs_attachment_dirs,
    ):
        if engine_name == "Claude":
            command = [
                executable,
                "--model", model,
                "--effort", effort,
                "--permission-mode", "bypassPermissions",
                *(["--no-session-persistence"] if session_mode is None else
                  ["--session-id" if session_mode == "new" else "--resume", session_id]),
                "--setting-sources", "user,project,local",
                "--input-format", "stream-json",
                "--replay-user-messages",
                "--output-format", "stream-json",
                "--verbose",
                "-p",
            ]
            stdin_bytes = encode_message(user_message(prompt))
        else:
            command = [
                executable,
                "acp",
                "--dangerously-skip-permissions",
            ]
            stdin_bytes = prompt

        directories = [project_root] if project_root else []
        if work_root and work_root not in directories:
            directories.insert(0, work_root)
        if needs_attachment_dirs:
            raw_dirs = request.get("attachment_dirs")
            if isinstance(raw_dirs, list):
                extra_dirs = raw_dirs
            else:
                legacy_dir = request.get("attachment_dir")
                extra_dirs = [legacy_dir] if legacy_dir else []
            for directory in extra_dirs:
                if isinstance(directory, str) and directory and directory not in directories:
                    directories.append(directory)
        pos = command.index("-p") if engine_name == "Claude" else len(command)
        command[pos:pos] = [value for directory in directories for value in ("--add-dir", directory)]

        if engine_name == "Antigravity":
            cli_process.validate_windows_command(command)

        env = cli_environment(engine_name, dict(os.environ, PYTHONUTF8="1", PYTHONUNBUFFERED="1"), billing=request.get("billing"))
        creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

        live = (self._run_claude_stream if engine_name == "Claude" else self._run_agy_stream)(
            request, request_id, model, effort, session_mode, session_id, on_event)
        if engine_name == "Antigravity":
            live.cwd = str(process_cwd)
            live.directories = directories
        process = await live.spawn(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            **({} if os.name == "nt" else dict(limit=STREAM_LINE_LIMIT, creationflags=creationflags)),
            env=env,
            cwd=str(process_cwd),
        )

        return process, live, stdin_bytes

    def _register_conversation_process(
        self, request, request_id, process, live, work_dir, process_cwd, project_root, on_event,
    ):
        pid = process.pid
        owner = {
            "pid": pid,
            "created_at": None,
            "executable": None,
            "work_dir": str(work_dir),
            "cleanup_status": "unverified",
        }
        if process_cwd != work_dir:
            owner["cwd"] = str(process_cwd)
        request["process_owner"] = owner
        request["pid"] = pid
        record = {
            "process": process,
            "pid": pid,
            "created_at": None,
            "executable": None,
            "work_dir": work_dir,
            "owner": owner,
            "cleanup_pending": True,
            "project_root": project_root,
        }
        record["live_input"] = live
        if live.job:
            record.update(job=live.job, cancel_lock=asyncio.Lock())
            owner["scope_id"] = live.job.scope_id
        self._active_processes[request_id] = record

        try:
            proc_obj = psutil.Process(pid)
            owner["created_at"] = record["created_at"] = proc_obj.create_time()
            owner["executable"] = record["executable"] = proc_obj.exe()
            if not owner["executable"]:
                raise RuntimeError(server_text(None, "cli_process_exe_empty", pid=pid))
        except Exception as proc_err:
            owner["cleanup_status"] = "unresolved"
            owner["cleanup_error"] = str(proc_err)
            if on_event:
                on_event(engine_io.cli_event("PROCESS_STARTED", run_id=request.get("run_id"),
                                             request_id=request_id, owner=owner))
            raise RuntimeError(
                server_text(None, "cli_process_owner_failed", pid=pid, detail=proc_err)
            ) from proc_err

        owner["cleanup_status"] = "running"
        record["cleanup_pending"] = False

        return record

    async def _close_conversation_stream(self, request_id, engine_name, session_mode, process, live, record):
        owner = record["owner"]
        if live.job:
            async with record["cancel_lock"]:
                live.close()
        else:
            live.close()
        if (engine_name == "Antigravity" and session_mode is None and process.returncode is not None
                and (not live.job or live.job.closed or live.job.final_evidence)):
            returned_id = live.returned_session_id
            if returned_id:
                warning = agy_conversations.delete_conversation(returned_id)
                if warning:
                    logging.getLogger(__name__).warning("%s", warning)
        rec = self._active_processes.get(request_id)
        if rec:
            p = rec.get("process")
            if p and p.returncode is not None and not rec.get("cleanup_pending"):
                owner["cleanup_status"] = "exited"
                self._active_processes.pop(request_id, None)

    def _conversation_result(
        self, request, request_id, engine_name, session_mode, session_id, work_dir,
        process, live, stdout_lines, stderr_chunks,
    ):
        try:
            if engine_name == "Antigravity" and session_mode == "resume":
                returned_id = live.returned_session_id
                if returned_id and returned_id != session_id:
                    warning = agy_conversations.delete_conversation(returned_id)
                    if warning:
                        logging.getLogger(__name__).warning("%s", warning)
                    raise RuntimeError(server_text(None, "cli_agy_session_mismatch"))
            try:
                stdout_log_path = (work_dir / f"stdout_{request_id}.log").resolve()
                stderr_log_path = (work_dir / f"stderr_{request_id}.log").resolve()
                stdout_log_path.write_text("\n".join(stdout_lines), encoding="utf-8")
                stderr_log_path.write_text("".join(stderr_chunks), encoding="utf-8")
            except Exception as log_err:
                raise RuntimeError(server_text(None, "cli_log_save_failed_request", request_id=request_id, detail=log_err)) from log_err

            stderr_full = "".join(stderr_chunks).strip()
            if process.returncode != 0 and not live.terminated_after_result:
                if engine_name in ("Antigravity", "Claude") and live.error is not None:
                    if stderr_full:
                        live.error.args = (f"{live.error}\n{stderr_full}",)
                    raise live.error
                raise RuntimeError(
                    server_text(None, "cli_process_exit_detail", code=process.returncode, detail=stderr_full)
                )

            result = live.finish(stdout_lines)
            if isinstance(result, dict) and request.get("billing") in ("api", "subscription"):
                result["billing"] = request["billing"]
            if isinstance(result, dict) and getattr(live, "terminated_processes", None):
                return dict(result, terminated_processes=list(live.terminated_processes))
            return result
        except RuntimeError as err:
            err.usage = _collect_call_usage(engine_name, stdout_lines, {})
            if session_mode == "resume":
                resumed_error = SessionResumeError(str(err))
                resumed_error.usage = err.usage
                raise resumed_error from err
            raise
