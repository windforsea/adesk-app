# -*- coding: utf-8 -*-
from __future__ import annotations

from ..texts import server_text
import asyncio
import uuid
from pathlib import Path

from .. import finish_trace
from .call_usage import json_output_event, json_output_events
from .progress import ClaudeProgressTracker
from . import capabilities
from . import cli_paths


def cli_event(kind, **fields):
    return dict(type=kind, event_id=uuid.uuid4().hex, **fields)


def resolve_executable(engine_name, profile):
    if profile and profile.get("executable"):
        return profile["executable"]
    if engine_name == "Codex":
        executable = capabilities.find_codex_executable()
    elif engine_name == "Claude":
        executable = cli_paths.find_cli_executable("claude")
    elif engine_name == "Antigravity":
        executable = cli_paths.find_cli_executable("agy")
    else:
        executable = None
    if not executable:
        raise FileNotFoundError(server_text(None, "cli_executable_missing", name=engine_name))
    return executable


def task_log_lines(runtime_dir, request_id):
    paths = (Path(runtime_dir) / f"{stream}_{request_id}.log" for stream in ("stdout", "stderr"))
    return [path.read_text(encoding="utf-8", errors="replace").splitlines() if path.exists() else [] for path in paths]


def json_objects_reversed(stdout_lines):
    lines = (line.strip() for line in reversed(stdout_lines))
    return json_output_events(line for line in lines if line.startswith("{") and line.endswith("}"))


def claude_result_fields(event):
    res_val = event.get("result")
    raw_usage = event.get("usage")
    usage = dict(raw_usage) if isinstance(raw_usage, dict) else {}
    for key in ("modelUsage", "num_turns", "total_cost_usd"):
        if key in event:
            usage[key] = event[key]
    return res_val, usage


def task_session_id_from_events(engine_name, events, fallback=None):
    init_id = None
    if engine_name == "Claude":
        for event in events:
            event = event.get("output") if isinstance(event.get("output"), dict) else event
            if event.get("type") == "system" and event.get("subtype") == "init":
                init_id = event.get("session_id") or init_id
    return init_id or fallback


def claude_task_result(stdout_lines, stderr_full, returncode):
    return claude_task_result_from_events(json_objects_reversed(stdout_lines), stderr_full, returncode)


def claude_task_result_from_events(newest_first, stderr_full, returncode):
    result_event = None
    for data in newest_first:
        if data.get("type") == "result":
            result_event = data
            break
        if isinstance(data.get("output"), dict) and data.get("output").get("type") == "result":
            result_event = data.get("output")
            break

    answer_text = ""
    usage_data = {}
    is_success = False
    subtype = None
    is_error = None

    if result_event is not None:
        subtype = result_event.get("subtype")
        is_error = result_event.get("is_error")
        res_val, usage_data = claude_result_fields(result_event)
        if isinstance(res_val, str):
            answer_text = res_val.strip()

        if (
            subtype == "success"
            and is_error is False
            and bool(answer_text)
            and not result_event.get("errors")
            and returncode == 0
        ):
            is_success = True

    if is_success:
        return answer_text, usage_data, None

    err_parts = []
    if returncode != 0:
        err_parts.append(server_text(None, "cli_task_process_exit", code=returncode))
    if result_event is None:
        err_parts.append(server_text(None, "cli_claude_no_result_event"))
    else:
        if is_error is not False:
            err_msg = result_event.get("error") or answer_text or f"is_error={is_error}"
            err_parts.append(server_text(None, "cli_claude_returned_error", detail=err_msg))
        elif subtype != "success":
            err_parts.append(server_text(None, "cli_claude_subtype_failed", subtype=subtype))
        elif not answer_text:
            err_parts.append(server_text(None, "cli_empty_output"))

    if result_event and result_event.get("errors"):
        err_parts.append(str(result_event["errors"]))
    if stderr_full:
        err_parts.append(stderr_full)

    return answer_text, usage_data, "\n".join(err_parts)


async def run_conversation_stream(runner, request, request_id, engine_name, process, live, stdin_bytes,
                                  owner, project_root, on_event, stdout_lines, stderr_chunks, on_output=None):
    def _touch_activity():
        if on_output is not None:
            on_output()

    progress = ClaudeProgressTracker() if engine_name == "Claude" and getattr(live, "client", None) is None else None

    async def _read_stdout():
        if not process.stdout:
            return
        while True:
            line = await process.stdout.readline()
            if not line:
                break
            decoded = line.decode("utf-8", errors="replace").rstrip("\r\n")
            if decoded.strip():
                _touch_activity()
            stdout_lines.append(decoded)
            evt = json_output_event(decoded)
            if evt is not None or engine_name == "Claude":
                await live.feed(decoded, event=evt)

            stripped = decoded.strip()
            if stripped.startswith("{") and stripped.endswith("}"):
                if evt is None and stripped != decoded.strip(" \t\r\n"):
                    evt = json_output_event(stripped)
                if evt is None:
                    continue
                delta_text = None
                if evt.get("type") in ("delta", "TEXT_DELTA"):
                    delta_text = evt.get("text") or evt.get("content")

                if delta_text:
                    if on_event:
                        on_event(cli_event("TEXT_DELTA", run_id=request.get("run_id"),
                                           request_id=request_id, text=str(delta_text)))
                if progress is not None:
                    try:
                        for text in progress.feed(evt):
                            if on_event:
                                on_event(cli_event("PROGRESS_TEXT", run_id=request.get("run_id"),
                                                   request_id=request_id, text=text))
                    except Exception:
                        pass
                    if on_event:
                        try:
                            for text in progress.activities(evt, project_root):
                                on_event(cli_event("TOOL_ACTIVITY", run_id=request.get("run_id"),
                                                   request_id=request_id, text=text))
                        except Exception:
                            pass

    async def _read_stderr():
        if not process.stderr:
            return
        while True:
            chunk = await process.stderr.readline()
            if not chunk:
                break
            decoded_err = chunk.decode("utf-8", errors="replace")
            if decoded_err.strip():
                _touch_activity()
            stderr_chunks.append(decoded_err)

    async def _watch_process():
        await live.watch_process(owner)
        if getattr(live, "job", None) is not None:
            finish_trace.mark(request_id, "reaped")

    async def _mark_cli_exit():
        while getattr(process, "returncode", 0) is None:
            await asyncio.sleep(.02)
        finish_trace.mark(request_id, "cli_exit")
        if on_event:
            try:
                on_event(cli_event("LIVE_INPUT_CLOSED", run_id=request.get("run_id"),
                                   request_id=request_id, reason="process_ended"))
            except Exception:
                pass

    async def _execute_with_io():
        readers = [asyncio.create_task(coro) for coro in (_read_stdout(), _read_stderr())]
        readers_marked = False

        def _mark_readers(_done):
            nonlocal readers_marked
            if (not readers_marked and all(t.done() and not t.cancelled() and t.exception() is None
                                           for t in readers)):
                readers_marked = True
                finish_trace.mark(request_id, "readers_done")

        for reader in readers:
            reader.add_done_callback(_mark_readers)
        tasks = [*readers, *(asyncio.create_task(coro) for coro in (_watch_process(), _mark_cli_exit()))]
        try:
            await live.start(stdin_bytes)
            await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        await process.wait()

    try:
        if on_event:
            on_event(cli_event("PROCESS_STARTED", run_id=request.get("run_id"),
                               request_id=request_id, owner=owner))

        await _execute_with_io()
    except BaseException:
        await runner.cancel(request_id)
        raise
