# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import subprocess
import threading
from pathlib import Path

from ..texts import server_text
from .acp_client import initialize_params, request_line
from .cli_paths import cli_environment
from . import grok_acp
from . import capabilities
from . import process_scope
from . import winjob

LIST_TIMEOUT_SECONDS = 20.0
DELETE_TIMEOUT_SECONDS = 30.0


def _environment(home):
    environment = cli_environment("Grok")
    if home is not None and "GROK_HOME" not in environment:
        environment["GROK_HOME"] = str(Path(home) / ".grok")
    return environment


def _request(process, request_id, method, params):
    process.stdin.write(request_line(method, params, request_id))
    process.stdin.flush()
    while line := process.stdout.readline():
        try:
            reply = json.loads(line.decode("utf-8", errors="replace"))
        except ValueError:
            continue
        if isinstance(reply, dict) and reply.get("id") == request_id and "method" not in reply:
            result = reply.get("result")
            if isinstance(result, dict):
                return result
            break
    raise OSError(method)


def _listed(process, session_id):
    _request(process, 1, "initialize", initialize_params())
    params, request_id, seen = {}, 2, set()
    while True:
        result = _request(process, request_id, "session/list", params)
        sessions = result.get("sessions")
        if isinstance(sessions, list) and any(
                isinstance(item, dict) and item.get("sessionId") == session_id for item in sessions):
            return True
        cursor = result.get("nextCursor")
        if not isinstance(cursor, str) or not cursor or cursor in seen:
            return False
        seen.add(cursor)
        params, request_id = dict(cursor=cursor), request_id + 1


def grok_session_exists(session_id, home=None):
    executable = capabilities.find_grok_executable()
    if not executable:
        return False
    job = None
    try:
        job = process_scope.new_scope()
        process = job.launch(grok_acp.grok_command(executable), cwd=str(Path.home()), env=_environment(home),
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        timer = threading.Timer(LIST_TIMEOUT_SECONDS, job.terminate)
        timer.start()
        try:
            return _listed(process, session_id)
        finally:
            timer.cancel()
            job.terminate()
            process.wait(5)
            for stream in (process.stdin, process.stdout):
                stream.close()
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired):
        return False
    finally:
        if job is not None:
            job.close()


def delete_grok_session(session_id, home=None, *, timeout=DELETE_TIMEOUT_SECONDS) -> str | None:
    executable = capabilities.find_grok_executable()
    if not executable:
        return server_text(None, "cli_session_cleanup_failed", detail=server_text(None, "cli_not_installed", name="Grok"))
    try:
        result = winjob.run_command([executable, "sessions", "delete", session_id], env=_environment(home),
                                    timeout=timeout, kill_on_close=True, detached_output=True)
    except (OSError, subprocess.TimeoutExpired) as err:
        return server_text(None, "cli_session_cleanup_failed", detail=err)
    if result.returncode != 0:
        return server_text(None, "cli_session_cleanup_failed", detail=(result.stderr or "").strip() or result.returncode)
    return None
