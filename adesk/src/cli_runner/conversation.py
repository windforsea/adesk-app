# -*- coding: utf-8 -*-
from __future__ import annotations

from ..texts import server_text
import asyncio
import logging
import os
import subprocess
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from . import cli_paths
from .connection_pool import eligible, session_valid
from .stream_connection import StreamConnection
from .call_usage import _collect_call_usage
from .agy_acp import AgyAcp
from .claude_stream import ClaudeStream, prepare_claude_stream
from .codex_stream import CodexStream
from .defaults import DEFAULT_ENGINE_EFFORTS, DEFAULT_ENGINE_MODELS
from .engine_io import run_conversation_stream
from .grok_acp import GrokAcp
from . import grok_acp
from .grok_sessions import delete_grok_session
from .task_output_watch import TaskOutputWatch
from . import agy_conversations
from . import capabilities
from . import engine_io
from . import process as cli_process
from . import process_scope



class SessionResumeError(RuntimeError):
    pass


def _confirm_registration_exit(process, job, owner):
    try:
        scope = job.final_evidence if getattr(job, "closed", False) else job.evidence()
    except Exception:
        return False
    if not cli_process.scope_reaped(scope):
        return False
    owner["scope_evidence"] = scope
    job.final_evidence = scope
    if not getattr(job, "closed", False):
        try:
            job.close()
        except Exception:
            pass
    if hasattr(process, "close"):
        try:
            process.close()
        except Exception:
            pass
    return True


async def _delete_session(delete, session_id):
    warning = await asyncio.to_thread(delete, session_id)
    if warning:
        logging.getLogger(__name__).warning("%s", warning)


class ConversationMixin:
    async def run(
        self,
        request: Dict[str, Any],
        prompt: str,
        profile: Optional[Dict[str, Any]] = None,
        runtime_dir: Optional[Any] = None,
        on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> Dict[str, Any]:
        prepared = await self._prepare_conversation(request, profile, runtime_dir)
        engine = prepared[1]
        env = cli_paths.cli_environment(engine, dict(os.environ, PYTHONUTF8="1", PYTHONUNBUFFERED="1"), billing=request.get("billing"))
        async with self.connections.borrow(request, prepared, env, profile) as entry:
            result = await self._watched(request, prompt, prepared, on_event, entry, env)
            if entry:
                entry.sid = result.get("session", {}).get("session_id")
            return result

    async def _watched(self, request, prompt, prepared, on_event, entry, env):
        output_watch = TaskOutputWatch(self, dict(request, id=prepared[0]), on_event)
        if output_watch.seconds <= 0:
            return await self._run_prepared(request, prompt, prepared, entry, env, on_event)
        watcher = asyncio.create_task(output_watch.run())
        try:
            return await self._run_prepared(request, prompt, prepared, entry, env, output_watch.emit, output_watch.touch)
        finally:
            watcher.cancel()
            await asyncio.gather(watcher, return_exceptions=True)

    async def _run_prepared(self, request, prompt, prepared, entry, env, on_event, on_output=None):
        (request_id, engine_name, model, effort, session_mode, session_id,
         work_dir, process_cwd, executable, work_root) = prepared
        needs_attachment_dirs = any(a["kind"] in ("image", "file") for a in request.get("attachments", []))
        project_root = request.get("project_root")

        if engine_name == "Codex":
            try:
                live = CodexStream(self, request, request_id, model, effort, session_mode, session_id, on_event)
                live.connection = entry
                return await live.run(executable, prompt, work_dir, process_cwd, env=env, on_output=on_output)
            except RuntimeError as err:
                missing = not entry or (not entry.sent and any(
                    marker in str(err).lower() for marker in ("no rollout found for thread id", "thread not found:")
                ))
                if session_mode == "resume" and missing:
                    resumed_error = SessionResumeError(str(err))
                    resumed_error.usage = getattr(err, "usage", {})
                    raise resumed_error from err
                raise
        process, live, stdin_bytes = await self._spawn_conversation_stream(
            request, request_id, engine_name, executable, prompt, model, effort,
            session_mode, session_id, on_event, process_cwd, project_root, work_root, needs_attachment_dirs, entry, env,
        )
        record = self.register_conversation(request, process, live.job, live, work_dir, process_cwd)
        owner = record["owner"]
        stdout_lines: List[str] = []
        stderr_chunks: List[str] = []
        try:
            await run_conversation_stream(
                self, request_id, engine_name, process, live, stdin_bytes,
                owner, project_root, stdout_lines, stderr_chunks, on_output=on_output,
            )
        finally:
            if entry:
                entry.transport.detach(live)
                if live.turn_open or live.error or live.background.holding or live.request.get("stopped_by_user"):
                    entry.invalid = True
                self.release_conversation(request_id)
            else:
                await self._close_conversation_stream(request_id, engine_name, session_mode, process, live, record)
        return await self._conversation_result(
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
            if session_id is not None and not session_valid(session_id):
                raise ValueError(server_text(None, "cli_session_id_invalid"))
            if engine_name == "Codex" and session_mode == "resume" and not request.get("project_root"):
                raise ValueError(server_text(None, "cli_codex_resume_root_required"))

        model = request.get("model") or (profile.get("model") if profile else None) or DEFAULT_ENGINE_MODELS.get(engine_name, "gemini-helium")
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
        if eligible(request) and not work_root and not chat_session.get("cwd"):
            process_cwd = Path(request["project_root"]).resolve()
        if engine_name == "Codex" and session_mode == "resume":
            process_cwd = Path(work_root or request["project_root"]).resolve()

        await self.connections.ready(engine_name)
        executable = await asyncio.to_thread(engine_io.resolve_executable, engine_name, dict(profile or {}))
        if engine_name == "Grok":
            route_env = cli_paths.cli_environment("Grok")
            blocked = await asyncio.to_thread(capabilities.grok_route_block, executable, route_env, str(process_cwd))
            if blocked:
                raise RuntimeError(blocked)
        await self.connections.ready(engine_name)
        if request_id in self._active_processes:
            raise RuntimeError(server_text(None, "cli_request_registered", request_id=request_id))

        return (request_id, engine_name, model, effort, session_mode, session_id,
                work_dir, process_cwd, executable, work_root)

    async def _spawn_conversation_stream(
        self, request, request_id, engine_name, executable, prompt, model, effort,
        session_mode, session_id, on_event, process_cwd, project_root, work_root, needs_attachment_dirs, entry, env,
    ):
        if engine_name == "Claude":
            command, stdin_bytes = prepare_claude_stream(
                executable, model, effort, prompt, session_mode, session_id, task=False, billing=request.get("billing"),
                cwd=process_cwd,
            )
        elif engine_name == "Grok":
            command, stdin_bytes = grok_acp.grok_command(executable), prompt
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
        if engine_name != "Grok":
            pos = command.index("-p") if engine_name == "Claude" else len(command)
            command[pos:pos] = [value for directory in directories for value in ("--add-dir", directory)]

        if engine_name == "Antigravity":
            cli_process.validate_windows_command(command)


        stream = dict(Claude=ClaudeStream, Antigravity=AgyAcp, Grok=GrokAcp)[engine_name]
        live = stream(self, dict(request, id=request_id), model, effort, session_mode, session_id, on_event)
        if engine_name in ("Antigravity", "Grok"):
            live.cwd = str(process_cwd)
            if engine_name == "Antigravity":
                live.directories = directories
        if entry and entry.transport:
            entry.transport.attach(live, entry)
            return live.process, live, stdin_bytes
        process = await live.spawn(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            cwd=str(process_cwd),
        )

        if entry:
            entry.transport = StreamConnection(live)
            entry.transport.attach(live, entry)
        return process, live, stdin_bytes

    def register_conversation(self, request, process, job, live, work_dir, process_cwd):
        owner = dict(pid=process.pid, created_at=None, executable=None, work_dir=str(work_dir),
                     cleanup_status="unverified")
        if process_cwd != work_dir:
            owner["cwd"] = str(process_cwd)
        request.update(process_owner=owner, pid=process.pid)
        record = dict(process=process, pid=process.pid, work_dir=work_dir, owner=owner, cleanup_pending=True,
                      live_input=live, cancel_lock=asyncio.Lock(), project_root=request.get("project_root"),
                      job=job)
        owner.update(process_scope.host_identity(), scope_id=job.scope_id)
        self._active_processes[live.event_request_id] = record
        try:
            cli_process.populate_process_owner(process.pid, owner, record)
        except Exception:
            if _confirm_registration_exit(process, job, owner):
                owner["cleanup_status"] = "exited"
                record["cleanup_pending"] = False
                self._active_processes.pop(live.event_request_id, None)
            live.emit("PROCESS_STARTED", owner=owner)
            raise
        return record

    def release_conversation(self, request_id):
        record = self._active_processes.pop(request_id, None)
        if record:
            record["owner"]["cleanup_status"] = "exited"
        return record

    async def _close_conversation_stream(self, request_id, engine_name, session_mode, process, live, record):
        owner = record["owner"]
        async with record["cancel_lock"]:
            live.close()
        rec = self._active_processes.get(request_id)
        if rec:
            p = rec.get("process")
            if p and p.returncode is not None and not rec.get("cleanup_pending"):
                owner["cleanup_status"] = "exited"
                self._active_processes.pop(request_id, None)
        if (engine_name in ("Antigravity", "Grok") and session_mode is None and process.returncode is not None
                and (live.job.closed or live.job.final_evidence)
                and live.returned_session_id):
            delete = agy_conversations.delete_conversation if engine_name == "Antigravity" else delete_grok_session
            await _delete_session(delete, live.returned_session_id)

    async def _conversation_result(
        self, request, request_id, engine_name, session_mode, session_id, work_dir,
        process, live, stdout_lines, stderr_chunks,
    ):
        try:
            if engine_name == "Antigravity" and session_mode == "resume":
                returned_id = live.returned_session_id
                if returned_id and returned_id != session_id:
                    await _delete_session(agy_conversations.delete_conversation, returned_id)
                    raise RuntimeError(server_text(None, "cli_agy_session_mismatch"))
            try:
                stdout_log_path = (work_dir / f"stdout_{request_id}.log").resolve()
                stderr_log_path = (work_dir / f"stderr_{request_id}.log").resolve()
                stdout_log_path.write_text("\n".join(stdout_lines), encoding="utf-8", errors="replace")
                stderr_log_path.write_text("".join(stderr_chunks), encoding="utf-8", errors="replace")
            except Exception as log_err:
                raise RuntimeError(server_text(None, "cli_log_save_failed_request", request_id=request_id, detail=log_err)) from log_err

            stderr_full = "".join(stderr_chunks).strip()
            if process.returncode != 0 and not live.terminated_after_result and not (live.connection and live.finished.is_set()):
                if engine_name in ("Antigravity", "Claude", "Grok") and live.error is not None:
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
            missing = (engine_name == "Claude" and live.last_result is None
                       and "no conversation found with session id" in str(err).lower())
            if engine_name == "Grok":
                lost = getattr(live.error, "kind", None) == "session"
            else:
                lost = not live.connection or missing
            if session_mode == "resume" and lost:
                resumed_error = SessionResumeError(str(err))
                resumed_error.usage = err.usage
                raise resumed_error from err
            raise
