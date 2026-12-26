# -*- coding: utf-8 -*-
from __future__ import annotations

from ..texts import server_text
from concurrent.futures import ThreadPoolExecutor

import sys
from typing import Any, Dict, List

from ..identity import agent_identity
from .defaults import DEFAULT_ENGINE_EFFORTS, DEFAULT_ENGINE_MODELS
from . import capabilities
from . import cli_paths


def _with_note(reason: str, note: str) -> str:
    return f"{reason} ({note})" if note else reason


def _codex_reason(capable: bool, note: str, task_enabled: bool) -> str:
    if task_enabled:
        return note
    if capable:
        return _with_note(server_text(None, "cli_job_windows_only"), note)
    return note or server_text(None, "cli_job_windows_only")


def _claude_reason(capable: bool, note: str, task_enabled: bool) -> str:
    if task_enabled:
        return _with_note(server_text(None, "cli_chat_task_supported"), note)
    if capable:
        return _with_note(server_text(None, "cli_chat_task_windows_only"), note)
    if note:
        return server_text(None, "cli_chat_task_unsupported_detail", detail=note)
    return server_text(None, "cli_chat_task_unsupported")


def _agy_reason(capable: bool, note: str, task_enabled: bool) -> str:
    if task_enabled:
        return _with_note(server_text(None, "cli_agy_task_supported"), note)
    if capable:
        return _with_note(server_text(None, "cli_agy_task_windows_only"), note)
    if note:
        return server_text(None, "cli_agy_unsupported_detail", detail=note)
    return server_text(None, "cli_agy_task_unsupported")


def _grok_reason(capable: bool, note: str, task_enabled: bool) -> str:
    return _claude_reason(capable, note, task_enabled) if capable else note


def _check_grok(executable: str) -> tuple[bool, str]:
    capable, note = capabilities.check_grok_capability(executable)
    blocked = capabilities.grok_route_block(executable) if capable else ""
    if blocked:
        return False, blocked
    return capable, note


def _agent_entry(name: str, worker: str, check, reason_for, *, chat_requires_capability: bool) -> Dict[str, Any]:
    installed = check is not None
    capable = False
    task_enabled = False
    note = ""
    if not installed:
        reason = server_text(None, "cli_not_installed", name=name)
    else:
        capable, note = check.result()
        task_enabled = capable and sys.platform == "win32"
        reason = reason_for(capable, note, task_enabled)
    return {
        "name": name,
        "identity": agent_identity(name, worker),
        "installed": installed,
        "chat_enabled": capable if chat_requires_capability else installed,
        "task_enabled": task_enabled,
        "streaming": False,
        "model": DEFAULT_ENGINE_MODELS[name],
        "effort": DEFAULT_ENGINE_EFFORTS[name],
        "reason": reason,
        "capability_note": note,
    }


class DiscoveryMixin:
    def discover(self, worker: str = "작업자") -> List[Dict[str, Any]]:
        codex_path = capabilities.find_codex_executable()
        claude_path = cli_paths.find_cli_executable("claude")
        agy_path = cli_paths.find_cli_executable("agy")
        grok_path = capabilities.find_grok_executable()
        with ThreadPoolExecutor(max_workers=4, thread_name_prefix="cli-capability") as pool:
            codex_check = pool.submit(capabilities.check_codex_capability, codex_path) if codex_path else None
            claude_check = pool.submit(capabilities.check_claude_capability, claude_path) if claude_path else None
            agy_check = pool.submit(capabilities.check_antigravity_capability, agy_path) if agy_path else None
            grok_check = pool.submit(_check_grok, grok_path) if grok_path else None

        return [
            _agent_entry("Codex", worker, codex_check, _codex_reason, chat_requires_capability=True),
            _agent_entry("Claude", worker, claude_check, _claude_reason, chat_requires_capability=False),
            _agent_entry("Antigravity", worker, agy_check, _agy_reason, chat_requires_capability=True),
            _agent_entry("Grok", worker, grok_check, _grok_reason, chat_requires_capability=True),
        ]
