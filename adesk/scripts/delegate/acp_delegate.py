from __future__ import annotations

import asyncio
import json
import math
import sys

from delegation_record import (
    delegate_exhaustion, read_event_lines, rpc_error_message, save_record, save_session, utc_now, write_outputs,
)
from adesk.src.cli_runner.acp_client import initialize_params
from adesk.src.cli_runner.codex_app_server import CodexAppServerError


class DelegateHooks:
    cli = ""
    errors = (OSError, RuntimeError, ValueError, KeyError, AttributeError)

    async def session_params(self, args):
        raise NotImplementedError

    def request_error(self, operation, exc):
        return exc

    def session_missing(self, error):
        return True

    def protocol_error(self):
        raise NotImplementedError

    def mismatch_error(self):
        raise NotImplementedError

    def missing_id_error(self):
        raise NotImplementedError

    async def select_model(self, client, args, session_id):
        raise NotImplementedError

    def prompt_error(self, exc, received):
        return exc

    def complete(self, client, state, session_id, result, line, text, received):
        raise NotImplementedError

    def record_failure(self, state, exc):
        state["error"] = str(exc)


def new_state(**extra):
    return dict(text="", error="", tool_calls=0, usage={}, session_id=None, session_missing=False, **extra)


def _reraise(error, exc):
    if error is exc:
        raise exc
    raise error from exc


async def _open_session(client, hooks, args, state):
    await client.start()
    init = await client.request("initialize", initialize_params())
    if init.get("protocolVersion") != 1:
        raise hooks.protocol_error()
    params = await hooks.session_params(args)
    if args.resume:
        try:
            session = await client.request("session/resume", dict(params, sessionId=args.resume))
        except CodexAppServerError as exc:
            error = hooks.request_error("session/resume", exc)
            if hooks.session_missing(error):
                state["session_missing"] = True
            _reraise(error, exc)
        session_id = session.get("sessionId") or args.resume
        if session_id != args.resume:
            raise hooks.mismatch_error()
    else:
        try:
            session = await client.request("session/new", params)
        except CodexAppServerError as exc:
            _reraise(hooks.request_error("session/new", exc), exc)
        session_id = session.get("sessionId")
    if not isinstance(session_id, str) or not session_id:
        raise hooks.missing_id_error()
    state["session_id"] = session_id
    if args.keep_session or args.resume:
        save_session(args.events, hooks.cli, session_id)
    return session_id


def _text_chunk(update):
    content = update.get("content")
    if isinstance(content, dict) and content.get("type") == "text" and isinstance(content.get("text"), str):
        return content["text"]
    return None


async def _prompt(client, hooks, args, instruction, events, state):
    session_id = await _open_session(client, hooks, args, state)
    await hooks.select_model(client, args, session_id)
    prompt = asyncio.create_task(client.request(
        "session/prompt", dict(sessionId=session_id, prompt=[dict(type="text", text=instruction)]),
        timeout=math.inf))
    chunks, body = [], []
    try:
        while not (prompt.done() and client.notifications.empty()):
            try:
                message = await client.next_notification(timeout=0.2)
            except TimeoutError:
                continue
            events.write(json.dumps(message, ensure_ascii=False) + "\n")
            events.flush()
            params = message.get("params")
            if message.get("method") != "session/update" or not isinstance(params, dict):
                continue
            update = params.get("update")
            if params.get("sessionId") != session_id or not isinstance(update, dict):
                continue
            if update.get("sessionUpdate") == "tool_call":
                state["tool_calls"] += 1
                chunks = []
            elif update.get("sessionUpdate") == "agent_message_chunk":
                chunk = _text_chunk(update)
                if chunk is not None:
                    chunks.append(chunk)
                    body.append(chunk)
        try:
            result = prompt.result()
        except CodexAppServerError as exc:
            events.write(json.dumps(dict(jsonrpc="2.0", id=0, error=dict(
                code=exc.code, message=rpc_error_message(exc))), ensure_ascii=False) + "\n")
            events.flush()
            _reraise(hooks.prompt_error(exc, "".join(body).strip()), exc)
    finally:
        if not prompt.done():
            prompt.cancel()
            await asyncio.gather(prompt, return_exceptions=True)
    line = json.dumps(dict(jsonrpc="2.0", id=0, result=result), ensure_ascii=False)
    events.write(line + "\n")
    hooks.complete(client, state, session_id, result, line, "".join(chunks).strip(), "".join(body).strip())


async def run_session(client, hooks, args, instruction, events, state):
    try:
        await _prompt(client, hooks, args, instruction, events, state)
    except hooks.errors as exc:
        hooks.record_failure(state, exc)
    finally:
        await client.close()
    state["stderr"] = client.stderr_tail.decode("utf-8", errors="replace")
    state["returncode"] = client.process.returncode if client.process is not None else None
    return state


def run_and_report(args, *, cli, model, execute, delete, extra_keys=()):
    started_at = utc_now()
    try:
        args.out.unlink(missing_ok=True)
        with args.events.open("w", encoding="utf-8", errors="replace", newline="") as events:
            state = execute(events)
    except OSError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    ended_at = utc_now()
    stderr = "\n".join(filter(None, [state["stderr"], state["error"]]))
    returncode = state["returncode"]
    ok = not state["error"] and bool(state["text"].strip())
    result = "완료" if ok else "실패"
    event_lines = [] if ok else read_event_lines(args.events)
    exhaustion = delegate_exhaustion(
        cli, ok, event_lines, state["stderr"].splitlines(),
        error_lines=state["error"].splitlines(), error_kind=state.get("error_kind"))
    kept = bool(args.keep_session or args.resume)
    session_id = state.get("session_id") if kept else None
    try:
        write_outputs(args, stderr, state["text"])
        record = save_record(args=args, cli=cli, model=model, effort=args.effort,
                             started_at=started_at, ended_at=ended_at, exit_code=returncode,
                             result=result, usage=state["usage"], tool_calls=state["tool_calls"],
                             session_id=session_id)
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    conversation_deleted = False
    if state.get("session_id") and not kept:
        warning = delete(state["session_id"])
        conversation_deleted = not warning
        if warning:
            print(" ".join(warning.splitlines()), file=sys.stderr)
    summary = dict(ok=ok, returncode=returncode, result=result, response_chars=len(state["text"]),
                   usage=state["usage"], tool_calls=state["tool_calls"], record=record,
                   conversation_deleted=conversation_deleted, session_id=session_id, session_kept=kept,
                   session_missing=state.get("session_missing", False), exhaustion=exhaustion)
    summary.update((key, state.get(key)) for key in extra_keys)
    print(json.dumps(summary, ensure_ascii=True))
    return 0 if ok else 1
