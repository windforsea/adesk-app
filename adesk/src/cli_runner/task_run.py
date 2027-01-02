# -*- coding: utf-8 -*-
from __future__ import annotations

from ..texts import server_text
import asyncio
import json
import os
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from .. import finish_trace
from .call_usage import ClaudeCallUsage, call_usage_from_events, json_output_event
from .agy_acp import AgyAcp
from .claude_stream import ClaudeStream, empty_notification_result, prepare_claude_stream
from .codex_stream import CodexStream
from .engine_io import claude_task_result_from_events, task_session_id_from_events
from .grok_acp import GrokAcp
from . import grok_acp
from .progress import ClaudeProgressTracker, exhaustion_result
from .stream_process import emit_cli_event, emit_display
from .task_stream import TaskTurn, mark_process_started, register_task_process
from .task_output_watch import TaskOutputWatch
from .validation import _validate_agent_id, _validate_uuid_hex
from . import capabilities
from . import engine_io
from . import process as cli_process


async def _drain_readers(readers):
    if not readers:
        return False
    _, pending = await asyncio.wait(readers, timeout=cli_process.READER_GRACE_SECONDS)
    for task in pending:
        task.cancel()
    await asyncio.gather(*readers, return_exceptions=True)
    return bool(pending)


class TaskRunMixin:
    async def run_task(self, request, prompt, profile=None, runtime_dir=None, on_event=None, project_root=None):
        output_watch = TaskOutputWatch(self, request, on_event)
        watcher = asyncio.create_task(output_watch.run()) if output_watch.seconds > 0 else None
        try:
            result = await self.run_task_once(request, prompt, profile, runtime_dir, output_watch.emit,
                                          project_root, output_watch)
        finally:
            if watcher is not None:
                watcher.cancel()
                await asyncio.gather(watcher, return_exceptions=True)
        if runtime_dir is not None and isinstance(request, dict):
            req_engine = self._resolve_engine_name(request.get("agent_id", ""))
            if result.get("returncode", 0) != 0 or (req_engine == "Antigravity" and result.get("execution_error")):
                if "exhaustion" not in result:
                    extra = {"billing": request["billing"]} if "billing" in request else {}
                    result["exhaustion"] = await asyncio.to_thread(
                        engine_io.read_task_exhaustion,
                        req_engine, result.get("returncode", 0) or 1, runtime_dir, request["id"], **extra)
                if not result["exhaustion"]:
                    result.pop("exhaustion")
            stderr_path = Path(runtime_dir) / f"stderr_{request['id']}.log"
            if stderr_path.is_file() and stderr_path.stat().st_size == 0:
                stderr_path.unlink()
        if request.get("billing") in ("api", "subscription"):
            result["billing"] = request["billing"]
        warning = finish_trace.warning(request["id"]) if isinstance(request, dict) else None
        if warning:
            result["output_warning"] = warning
        return result

    async def run_task_once(
        self,
        request: Dict[str, Any],
        prompt: str,
        profile: Optional[Dict[str, Any]] = None,
        runtime_dir: Optional[Any] = None,
        on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
        project_root: Optional[Any] = None,
        output_watch=None,
    ) -> Dict[str, Any]:
        (request_id, engine_name, model, effort, proj_dir, work_runtime_dir,
         continue_session_id, session_id, executable, env) = await self._prepare_task(
            request, prompt, profile, runtime_dir, project_root,
        )
        if engine_name == "Codex":
            turn = TaskTurn(engine_name, request, on_event, output_watch)
            live = CodexStream(self, request, request_id, model, effort,
                               "resume" if continue_session_id else "new", session_id, on_event, task_turn=turn)
            return await turn.run_codex(live, executable, prompt, work_runtime_dir, proj_dir, env,
                                        cli_process.READER_GRACE_SECONDS)
        command, stdin_bytes, live = self._prepare_task_stream(
            request, prompt, engine_name, executable, model, effort,
            continue_session_id, session_id, proj_dir, on_event,
        )
        process, job, record = await self._spawn_task_stream(
            request, request_id, command, live, proj_dir, work_runtime_dir, env, on_event,
        )
        session_id, collected = await self._collect_task_output(
            request, request_id, engine_name, session_id, project_root, work_runtime_dir,
            process, job, record, live, stdin_bytes, on_event, output_watch,
        )
        return self._task_stream_result(
            engine_name, model, effort, session_id, process, record["owner"], live, collected,
        )

    async def _prepare_task(self, request, prompt, profile, runtime_dir, project_root):
        if not isinstance(request, dict):
            raise ValueError(server_text(None, "cli_request_not_dict"))

        request_id = _validate_uuid_hex(request.get("id"), "id")
        _validate_uuid_hex(request.get("run_id"), "run_id")
        _validate_uuid_hex(request.get("proposal_id"), "proposal_id")
        _validate_uuid_hex(request.get("approval_id"), "approval_id")

        if request_id in self._active_processes:
            raise RuntimeError(server_text(None, "cli_request_registered", request_id=request_id))

        agent_id = request.get("agent_id")
        _validate_agent_id(agent_id)
        engine_name = self._resolve_engine_name(agent_id)

        if engine_name not in ("Codex", "Antigravity", "Claude", "Grok"):
            raise NotImplementedError(
                server_text(None, "cli_task_engine_unsupported", name=engine_name)
            )

        model = request.get("model")
        if not model or not isinstance(model, str) or not model.strip():
            raise ValueError(server_text(None, "cli_request_model_required"))
        effort = request.get("effort")
        if not effort or not isinstance(effort, str) or not effort.strip():
            raise ValueError(server_text(None, "cli_request_effort_required"))

        if project_root is None:
            raise ValueError(server_text(None, "cli_project_root_required"))
        p_root = Path(project_root)
        if not p_root.is_absolute():
            raise ValueError(server_text(None, "cli_project_root_absolute", path=repr(project_root)))
        proj_dir = p_root.resolve()
        if not proj_dir.exists() or not proj_dir.is_dir():
            raise ValueError(server_text(None, "cli_project_root_missing", path=proj_dir))
        self._assert_project_reclaimed(proj_dir)

        if runtime_dir is None:
            raise ValueError(server_text(None, "cli_runtime_dir_required"))
        r_dir = Path(runtime_dir)
        if not r_dir.is_absolute():
            raise ValueError(server_text(None, "cli_runtime_dir_absolute", path=repr(runtime_dir)))
        work_runtime_dir = r_dir.resolve()
        work_runtime_dir.mkdir(parents=True, exist_ok=True)
        (work_runtime_dir / "prompt.txt").write_text(prompt, encoding="utf-8", errors="replace", newline="")
        continue_session_id = request.get("continue_session_id")
        session_id = continue_session_id
        if engine_name == "Claude" and not session_id:
            session_id = str(uuid.uuid4())

        executable = await asyncio.to_thread(engine_io.resolve_executable, engine_name, dict(profile or {}))
        if request_id in self._active_processes:
            raise RuntimeError(server_text(None, "cli_request_registered", request_id=request_id))

        from .cli_paths import cli_environment
        env = cli_environment(engine_name, dict(os.environ, PYTHONUTF8="1", PYTHONUNBUFFERED="1"), billing=request.get("billing"))
        if engine_name == "Grok" and (blocked := await asyncio.to_thread(
                capabilities.grok_route_block, executable, env, str(proj_dir))):
            raise RuntimeError(blocked)
        env.pop("ADESK_DELEGATION_PLAN", None)
        env.pop("ADESK_TASK_GIT_SCOPE", None)
        if request.get("task_relay"):
            env.pop("ADESK_DELEGATION_DIR", None)
            env.pop("ADESK_DATA_DIR", None)
        else:
            delegation_dir = work_runtime_dir / "delegations"
            delegation_dir.mkdir(parents=True, exist_ok=True)
            env["ADESK_DELEGATION_DIR"] = str(delegation_dir)
            if request.get("delegation_git_scope"):
                env["ADESK_TASK_GIT_SCOPE"] = json.dumps(request["delegation_git_scope"], ensure_ascii=False)
            if request.get("delegation_data_dir"):
                env["ADESK_DATA_DIR"] = str(request["delegation_data_dir"])
        return (request_id, engine_name, model, effort, proj_dir, work_runtime_dir,
                continue_session_id, session_id, executable, env)

    def _prepare_task_stream(
        self, request, prompt, engine_name, executable, model, effort,
        continue_session_id, session_id, proj_dir, on_event,
    ):
        session_mode = "resume" if continue_session_id else "new"
        if engine_name == "Claude":
            command, stdin_bytes = prepare_claude_stream(
                executable, model, effort, prompt, session_mode, session_id, task=True, billing=request.get("billing"),
                cwd=proj_dir,
            )
        elif engine_name == "Grok":
            command, stdin_bytes = grok_acp.grok_command(executable), prompt
        else:
            command = [executable, "acp", "--dangerously-skip-permissions"]
            stdin_bytes = prompt

        cli_process.validate_windows_command(command)
        stream = dict(Claude=ClaudeStream, Antigravity=AgyAcp, Grok=GrokAcp)[engine_name]
        live = stream(self, request, model, effort, session_mode, session_id,
                      on_event, task_turn=TaskTurn(engine_name, request, on_event))
        if engine_name in ("Antigravity", "Grok"):
            live.cwd = str(proj_dir)
        return command, stdin_bytes, live

    async def _spawn_task_stream(
        self, request, request_id, command, live, proj_dir, work_runtime_dir, env, on_event,
    ):
        job = None
        record = register_task_process(self, request, request_id, live, proj_dir, work_runtime_dir)
        owner = record["owner"]

        def started(owner):
            emit_cli_event(on_event, "PROCESS_STARTED", request, request_id, owner=owner)

        def assigned(scope):
            nonlocal job
            job = live.job
            mark_process_started(request, record, scope, job.scope_id, proj_dir, work_runtime_dir, started, job=job)

        try:
            spawn_args = dict(cwd=str(proj_dir), env=env, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, on_assigned=assigned)
            process = (await live.spawn(command, **spawn_args)).raw
            record["process"] = process
        except BaseException:
            job = live.job
            record.pop("live_input", None)
            if cli_process.never_started(job):
                cli_process.mark_never_started(owner)
                self._active_processes.pop(request_id, None)
            elif job.final_evidence:
                owner.update(cleanup_status="reaped", scope_evidence=job.final_evidence)
                self._active_processes.pop(request_id, None)
            else:
                owner["cleanup_status"] = "unresolved"
            raise

        return process, job, record

    async def _collect_task_output(
        self, request, request_id, engine_name, session_id, project_root, work_runtime_dir,
        process, job, record, live, stdin_bytes, on_event, output_watch,
    ):
        owner = record["owner"]
        stdout_path = work_runtime_dir / f"stdout_{request_id}.log"
        stderr_path = work_runtime_dir / f"stderr_{request_id}.log"
        readers = []
        watcher = None
        progress = ClaudeProgressTracker() if engine_name == "Claude" else None
        usage = ClaudeCallUsage() if engine_name == "Claude" else None
        responses = []
        last_result = None
        stderr_tail = bytearray()

        def emit_text(kind, text):
            emit_display(on_event, kind, request, request_id, text=text)

        def keep_result(event):
            nonlocal last_result
            output = event.get("output")
            if ((event.get("type") == "result" or isinstance(output, dict) and output.get("type") == "result")
                    and not empty_notification_result(event)):
                last_result = event

        async def process_stdout_line(decoded):
            nonlocal session_id
            event = json_output_event(decoded)
            if event is None:
                if engine_name == "Claude":
                    stripped = decoded.strip()
                    if stripped.startswith("{") and stripped.endswith("}"):
                        stripped_event = json_output_event(stripped)
                        if stripped_event is not None:
                            keep_result(stripped_event)
                return
            if engine_name == "Claude":
                if not empty_notification_result(event):
                    keep_result(event)
                    if decoded.strip() == decoded.strip(" \t\r\n"):
                        usage.feed(event)
            elif "id" in event and "method" not in event:
                responses.append(event)
            await live.feed(decoded, event=event)
            if engine_name in ("Antigravity", "Grok"):
                session_id = live.returned_session_id or session_id
            else:
                session_id = task_session_id_from_events(engine_name, (event,), session_id)
            if not on_event:
                return
            evt_type = event.get("type") or event.get("event")
            if evt_type in ("delta", "TEXT_DELTA"):
                text = event.get("text") or event.get("content")
                if isinstance(text, str) and text:
                    emit_text("TEXT_DELTA", text)
            if progress is not None:
                engine_io.display_claude_progress(progress, event, project_root, emit_text)

        async def read_output(pipe, path, emit):
            try:
                output = open(path, "wb")
            except OSError as err:
                raise RuntimeError(server_text(None, "cli_log_save_failed", detail=err)) from err
            queue, stop = cli_process.start_pipe_reader(pipe.readline, 65536, asyncio.get_running_loop())
            with output:
                try:
                    event_chunks = bytearray()
                    while True:
                        chunk, err = await queue.get()
                        if err is not None:
                            raise err
                        if not chunk:
                            if emit and event_chunks:
                                await process_stdout_line(event_chunks.decode("utf-8", errors="replace"))
                                event_chunks.clear()
                            break
                        output_watch.touch()
                        try:
                            output.write(chunk)
                        except OSError as err:
                            raise RuntimeError(server_text(None, "cli_log_save_failed", detail=err)) from err
                        if emit:
                            event_chunks.extend(chunk)
                            if len(chunk) == 65536 and not chunk.endswith(b"\n"):
                                continue
                            decoded = event_chunks.decode("utf-8", errors="replace")
                            event_chunks.clear()
                            await process_stdout_line(decoded)
                        else:
                            stderr_tail.extend(chunk)
                            cli_process.keep_tail(stderr_tail)
                finally:
                    stop.set()

        async def execute():
            nonlocal watcher
            readers.extend([asyncio.create_task(read_output(process.stdout, stdout_path, True)),
                            asyncio.create_task(read_output(process.stderr, stderr_path, False))])
            await live.start(stdin_bytes)
            watcher = asyncio.create_task(live.watch_process(owner))
            exited = cli_process.exit_future(process)
            pending = {*readers, watcher, exited}
            try:
                while exited in pending:
                    cli_process.count_wait(engine_name, "output")
                    done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                    for task in done:
                        task.result()
            finally:
                exited.cancel()
            finish_trace.start(request_id, work_runtime_dir,
                               None if not on_event else lambda text: emit_text("TOOL_ACTIVITY", text))
            if watcher is not None:
                await watcher
            await self._settle_task_stream(request_id, job, record, readers)

        try:
            await execute()
        except BaseException as err:
            if request_id in self._active_processes:
                await self.cancel(request_id)
            await _drain_readers(readers)
            err.session_id = session_id
            raise
        finally:
            record.pop("live_input", None)
            if watcher is not None:
                watcher.cancel()
                await asyncio.gather(watcher, return_exceptions=True)
            live.closing = True
            if owner["cleanup_status"] == "reaped":
                cli_process.close_pipes((process.stdin, process.stdout, process.stderr))

        cli_process.keep_tail(stderr_tail, final=True)
        stderr = stderr_tail.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
        return session_id, dict(usage=usage, responses=responses, last_result=last_result, stderr=stderr)

    async def _settle_task_stream(self, request_id, job, record, readers):
        owner = record["owner"]
        if record.get("cleanup_pending"):
            await self.cancel(request_id)
            raise asyncio.CancelledError()
        if owner.get("cleanup_status") == "reaped":
            await _drain_readers(readers)
            raise asyncio.CancelledError()
        scope = job.evidence()
        settle_deadline = time.monotonic() + .2
        while scope["active_processes"] and time.monotonic() < settle_deadline:
            await cli_process.cleanup_pause(getattr(record.get("live_input"), "cli_name", "task"))
            if record.get("cleanup_pending"):
                await self.cancel(request_id)
                raise asyncio.CancelledError()
            scope = job.evidence()
        reclaimed = False
        if scope["active_processes"]:
            await self.cancel(request_id)
            reclaimed_scope = owner.get("scope_evidence")
            task_turn = getattr(record.get("live_input"), "task_turn", None)
            if not (
                owner.get("cleanup_status") == "reaped"
                and isinstance(reclaimed_scope, dict)
                and reclaimed_scope.get("active_processes") == 0
                and reclaimed_scope.get("root_ended") is True
                and reclaimed_scope.get("assigned_before_resume") is True
                and (getattr(task_turn, "complete", False) is True or getattr(task_turn, "failed", False) is True)
            ):
                await _drain_readers(readers)
                raise RuntimeError(server_text(None, "cli_orphan_reclaimed"))
            reclaimed = True
        finish_trace.mark(request_id, "job_scope_checked")
        if await _drain_readers(readers):
            finish_trace.warn(request_id, server_text(None, "cli_output_pipe_grace", seconds=cli_process.READER_GRACE_SECONDS))
        if reclaimed and task_turn.complete:
            finish_trace.warn(request_id, cli_process.orphan_continued_warning(reclaimed_scope))
        for task in readers:
            if task.done() and not task.cancelled() and task.exception():
                raise task.exception()
        finish_trace.mark(request_id, "readers_done")
        if reclaimed:
            return
        if record.get("cleanup_pending"):
            await self.cancel(request_id)
            raise asyncio.CancelledError()
        owner.update(cleanup_status="reaped", scope_evidence=scope)
        record["cleanup_pending"] = False
        self._active_processes.pop(request_id, None)
        job.close()

    def _task_stream_result(
        self, engine_name, model, effort, session_id, process, owner, live, collected,
    ):
        if engine_name == "Claude" and live.error is None and (
                live.pending or live.turn_open and live.result_count and not live.task_turn.waiting):
            error = RuntimeError(server_text(None, "cli_live_input_unanswered"))
            error.session_id = session_id
            raise error
        returncode = 0 if live.terminated_after_result else process.returncode
        stderr_full = collected["stderr"].strip()
        if engine_name == "Claude":
            last_result = collected["last_result"]
            text, usage_data, execution_error = claude_task_result_from_events(
                [last_result] if last_result is not None else [], stderr_full, returncode,
            )
            call = collected["usage"]
            session_id = call.init_id or session_id
            session = call.session(session_id)
            usage_data = call.result(usage_data)
        else:
            execution_error = None
            try:
                value = live.finish(())
            except RuntimeError as err:
                value = live.last_result or dict(text="".join(live.messages).strip(), usage={})
                execution_error = str(err)
                returncode = returncode or 1
            text, usage_data = value["text"], value["usage"]
            session_id = live.returned_session_id or session_id
            session = value.get("session", dict(session_id=session_id, context_tokens=None))
            if returncode and execution_error is None:
                execution_error = server_text(None, "cli_task_process_exit", code=returncode)
            if execution_error and stderr_full:
                execution_error += "\n" + stderr_full
            responses = live.prompt_outputs if engine_name == "Grok" else collected["responses"]
            usage_data = call_usage_from_events(engine_name, responses, usage_data)
        exhausted = engine_name == "Grok" and getattr(live.error, "kind", None) == "exhausted"
        return dict(
            **({"exhaustion": exhaustion_result("exhausted")} if exhausted else {}),
            text=text,
            model=model,
            effort=effort,
            usage=usage_data,
            **({"usage_limits": live.usage_limits} if engine_name == "Claude" and live.usage_limits else {}),
            session_id=session_id,
            session=session,
            process_ended=True,
            scope_evidence=owner["scope_evidence"],
            returncode=returncode,
            **({"execution_error": execution_error} if execution_error is not None else {}),
            **({"terminated_processes": list(live.terminated_processes)} if live.terminated_processes else {}),
        )
