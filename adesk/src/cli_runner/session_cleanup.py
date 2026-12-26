# -*- coding: utf-8 -*-
from __future__ import annotations

from ..texts import server_text
import asyncio
from concurrent.futures import ThreadPoolExecutor
import os
import re
import shutil
from pathlib import Path

from .cli_paths import cli_environment, codex_app_server_command
from .agy_conversations import conversation_exists
from .codex_app_server import CodexAppServerClient
from .grok_sessions import delete_grok_session, grok_session_exists
from . import agy_conversations
from . import capabilities

CODEX_READ_TIMEOUT_SECONDS = 10.0
CODEX_DELETE_TIMEOUT_SECONDS = 30.0
CODEX_THREAD_GONE_ERRORS = ("no rollout found", "thread not loaded")
SESSION_ID_PATTERN = re.compile(r"[0-9A-Za-z_-]{8,128}")


def _is_valid_session_id(session_id):
    return isinstance(session_id, str) and SESSION_ID_PATTERN.fullmatch(session_id) is not None


def _antigravity_root(home):
    return Path(home) / ".gemini" / "antigravity-cli" if home is not None else None


def codex_command():
    executable = capabilities.find_codex_executable()
    return codex_app_server_command(executable) if executable else None


def _codex_request(method, params, home, timeout):
    command = codex_command()
    if command is None:
        raise FileNotFoundError(server_text(None, "cli_codex_executable_missing"))
    environment = cli_environment("Codex")
    if home is not None and "CODEX_HOME" not in environment:
        environment["CODEX_HOME"] = str(Path(home) / ".codex")

    async def call():
        async with CodexAppServerClient(command, env=environment, request_timeout=timeout) as client:
            return await client.request(method, params)

    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, call()).result()


def _codex_thread_exists(session_id, home):
    try:
        _codex_request("thread/read", dict(threadId=session_id, includeTurns=False), home, CODEX_READ_TIMEOUT_SECONDS)
    except (OSError, RuntimeError, ValueError):
        return False
    return True


def _session_file_exists(engine_name, session_id, home):
    key, folder = ("CODEX_HOME", ".codex") if engine_name == "Codex" else ("CLAUDE_CONFIG_DIR", ".claude")
    base = Path(os.environ.get(key, str((Path(home) if home else Path.home()) / folder)))
    pattern = f"sessions/*/*/*/rollout-*-{session_id}.jsonl" if engine_name == "Codex" else f"projects/*/{session_id}.jsonl"
    try:
        archive = f"archived_sessions/rollout-*-{session_id}.jsonl"
        patterns = [pattern, pattern + ".zst", archive, archive + ".zst"] if engine_name == "Codex" else [pattern]
        return any(path.is_file() for item in patterns for path in base.glob(item))
    except OSError:
        return False


def _delete_codex_thread(session_id, home):
    try:
        _codex_request("thread/delete", dict(threadId=session_id), home, CODEX_DELETE_TIMEOUT_SECONDS)
    except (OSError, RuntimeError, ValueError) as err:
        if not any(text in str(err) for text in CODEX_THREAD_GONE_ERRORS):
            return server_text(None, "cli_session_cleanup_failed", detail=err)
    if _session_file_exists("Codex", session_id, home):
        return server_text(None, "cli_session_cleanup_left")
    return None


def task_session_exists(engine_name, session_id, home=None):
    if not _is_valid_session_id(session_id):
        return False
    if engine_name == "Antigravity":
        return conversation_exists(session_id, root=_antigravity_root(home))
    if engine_name == "Grok":
        return grok_session_exists(session_id, home)
    if engine_name not in ("Claude", "Codex"):
        return False
    if _session_file_exists(engine_name, session_id, home):
        return True
    return engine_name == "Codex" and _codex_thread_exists(session_id, home)


def cleanup_task_session(engine_name, session_id, home=None) -> str | None:
    if engine_name == "Antigravity" and session_id is not None:
        return agy_conversations.delete_conversation(session_id, root=_antigravity_root(home))
    if engine_name not in ("Codex", "Claude", "Grok") or session_id is None:
        return None
    if not _is_valid_session_id(session_id):
        return server_text(None, "cli_session_cleanup_id_invalid")
    if engine_name == "Codex":
        return _delete_codex_thread(session_id, home)
    if engine_name == "Grok":
        return delete_grok_session(session_id, home)
    try:
        user_home = Path(home) if home is not None else Path.home()
        config_root = Path(os.environ["CLAUDE_CONFIG_DIR"]) if "CLAUDE_CONFIG_DIR" in os.environ else user_home / ".claude"
        config_root = config_root.resolve()
        base = config_root / "projects"
        if not base.resolve().is_relative_to(config_root):
            return server_text(None, "cli_session_cleanup_outside_config")
        warning = None
        for path in (*base.glob(f"*/{session_id}.jsonl"), *base.glob(f"*/{session_id}")):
            if not path.resolve().is_relative_to(base.resolve()):
                warning = server_text(None, "cli_session_cleanup_outside_folder")
                continue
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink()
        return warning
    except OSError as err:
        return server_text(None, "cli_session_file_cleanup_failed", detail=err)
