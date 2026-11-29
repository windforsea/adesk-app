# -*- coding: utf-8 -*-
from __future__ import annotations

from ..texts import server_text
import asyncio
import json
import time
import uuid

from .. import finish_trace
from .background_wait import WAIT_CHECK_SECONDS
from .call_usage import _collect_call_usage
from .progress import ClaudeProgressTracker
from . import capabilities
from . import cli_paths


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


def json_objects_reversed(stdout_lines):
    for line in reversed(stdout_lines):
        sline = line.strip()
        if not (sline.startswith("{") and sline.endswith("}")):
            continue
        try:
            data = json.loads(sline)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            yield data


def claude_result_fields(event):
    res_val = event.get("result")
    raw_usage = event.get("usage")
    usage = dict(raw_usage) if isinstance(raw_usage, dict) else {}
    for key in ("modelUsage", "num_turns", "total_cost_usd"):
        if key in event:
            usage[key] = event[key]
    return res_val, usage


def _task_session_id(engine_name, stdout_lines, fallback=None):
    init_id = None
    for line in stdout_lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if engine_name == "Claude":
            event = event.get("output") if isinstance(event.get("output"), dict) else event
            if event.get("type") == "system" and event.get("subtype") == "init":
                init_id = event.get("session_id") or init_id
    return init_id or fallback


def claude_task_result(stdout_lines, stderr_full, returncode):
    result_event = None
    for data in json_objects_reversed(stdout_lines):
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
                                  owner, project_root, session_mode, session_id, on_event,
                                  stdout_lines, stderr_chunks, session_result_fn):
    partial_deltas = []
    last_progress_text = ""
    activity_state = {"deadline": time.monotonic() + float(runner.timeout)}

    def _touch_activity():
        activity_state["deadline"] = time.monotonic() + float(runner.timeout)

    orig_deliver = live.deliver

    async def _deliver_with_activity(text, attachments):
        result = await orig_deliver(text, attachments)
        if isinstance(result, dict) and result.get("status") in ("same_turn", "next_turn"):
            _touch_activity()
        return result

    live.deliver = _deliver_with_activity
    progress = ClaudeProgressTracker() if engine_name == "Claude" and getattr(live, "client", None) is None else None

    async def _read_stdout():
        nonlocal last_progress_text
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
            await live.feed(decoded)

            if decoded.strip().startswith("{") and decoded.strip().endswith("}"):
                delta_text = None
                evt = None
                try:
                    evt = json.loads(decoded.strip())
                    if isinstance(evt, dict):
                        evt_type = evt.get("type")
                        if evt_type in ("delta", "TEXT_DELTA"):
                            delta_text = evt.get("text") or evt.get("content")
                except (json.JSONDecodeError, ValueError):
                    pass

                if delta_text:
                    partial_deltas.append(str(delta_text))
                    if on_event:
                        on_event({
                            "type": "TEXT_DELTA",
                            "event_id": uuid.uuid4().hex,
                            "run_id": request.get("run_id"),
                            "request_id": request_id,
                            "text": str(delta_text),
                        })
                if progress is not None and isinstance(evt, dict):
                    try:
                        for text in progress.feed(evt):
                            if text:
                                last_progress_text = text
                            if on_event:
                                on_event({
                                    "type": "PROGRESS_TEXT",
                                    "event_id": uuid.uuid4().hex,
                                    "run_id": request.get("run_id"),
                                    "request_id": request_id,
                                    "text": text,
                                })
                    except Exception:
                        pass
                    if on_event:
                        try:
                            for text in progress.activities(evt, project_root):
                                on_event(dict(type="TOOL_ACTIVITY", event_id=uuid.uuid4().hex,
                                              run_id=request.get("run_id"), request_id=request_id, text=text))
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
                on_event(dict(type="LIVE_INPUT_CLOSED", event_id=uuid.uuid4().hex, run_id=request.get("run_id"),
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
            on_event({
                "type": "PROCESS_STARTED",
                "event_id": uuid.uuid4().hex,
                "run_id": request.get("run_id"),
                "request_id": request_id,
                "owner": owner,
            })

        _touch_activity()
        io_task = asyncio.create_task(_execute_with_io())
        try:
            while not io_task.done():
                idle_deadline = getattr(live, "idle_deadline", None)
                if idle_deadline is not None:
                    activity_state["deadline"] = max(activity_state["deadline"], idle_deadline + live.shutdown_timeout)
                background = getattr(live, "background", None)
                waiting = background is not None and background.holding
                if waiting:
                    _touch_activity()
                remaining = activity_state["deadline"] - time.monotonic()
                if remaining <= 0:
                    io_task.cancel()
                    await asyncio.gather(io_task, return_exceptions=True)
                    raise asyncio.TimeoutError()
                done, _ = await asyncio.wait([io_task], timeout=min(remaining, WAIT_CHECK_SECONDS)
                                             if waiting else remaining)
                if done:
                    break
            await io_task
        finally:
            if not io_task.done():
                io_task.cancel()
                await asyncio.gather(io_task, return_exceptions=True)
    except asyncio.TimeoutError:
        if hasattr(live, "preserve_session"):
            live.preserve_session = True
        await runner.cancel(request_id)
        session_info = session_result_fn(engine_name, stdout_lines, session_id)
        if engine_name == "Antigravity":
            session_info = (getattr(live, "last_result", None) or {}).get("session") or {"context_tokens": None}
        resolved_session_id = getattr(live, "returned_session_id", None) or session_info.get("session_id") or (
            session_id if session_mode in ("new", "resume") else None
        )
        last_progress_text = getattr(live, "last_progress_text", "") or last_progress_text
        partial_text = "".join(partial_deltas).strip() or last_progress_text
        timeout_err = TimeoutError(
            server_text(None, "cli_timeout", seconds=runner.timeout, request_id=request_id)
        )
        timeout_err.session_id = resolved_session_id
        timeout_err.session = (
            dict(session_info, session_id=resolved_session_id) if resolved_session_id else None
        )
        timeout_err.usage = _collect_call_usage(engine_name, stdout_lines, {})
        timeout_err.partial_text = partial_text
        timeout_err.last_progress = last_progress_text or partial_text
        raise timeout_err
    except BaseException:
        await runner.cancel(request_id)
        raise
