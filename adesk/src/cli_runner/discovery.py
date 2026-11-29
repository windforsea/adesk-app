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


class DiscoveryMixin:
    def discover(self, worker: str = "작업자") -> List[Dict[str, Any]]:
        agents: List[Dict[str, Any]] = []

        codex_path = capabilities.find_codex_executable()
        claude_path = cli_paths.find_cli_executable("claude")
        agy_path = cli_paths.find_cli_executable("agy")
        with ThreadPoolExecutor(max_workers=3, thread_name_prefix="cli-capability") as pool:
            codex_check = pool.submit(capabilities.check_codex_capability, codex_path) if codex_path else None
            claude_check = pool.submit(capabilities.check_claude_capability, claude_path) if claude_path else None
            agy_check = pool.submit(capabilities.check_antigravity_capability, agy_path) if agy_path else None

        codex_installed = bool(codex_path)
        codex_task_enabled = False
        codex_capable = False
        codex_reason = ""
        codex_note = ""
        if not codex_installed:
            codex_reason = server_text(None, "cli_not_installed", name="Codex")
        else:
            capable, cap_err = codex_check.result()
            codex_capable = capable
            codex_note = cap_err
            if capable and sys.platform == "win32":
                codex_task_enabled = True
                codex_reason = codex_note
            elif capable:
                codex_task_enabled = False
                codex_reason = _with_note(server_text(None, "cli_job_windows_only"), codex_note)
            else:
                codex_task_enabled = False
                codex_reason = cap_err or server_text(None, "cli_job_windows_only")

        agents.append({
            "name": "Codex",
            "identity": agent_identity("Codex", worker),
            "installed": codex_installed,
            "chat_enabled": codex_capable,
            "task_enabled": codex_task_enabled,
            "streaming": False,
            "model": DEFAULT_ENGINE_MODELS["Codex"],
            "effort": DEFAULT_ENGINE_EFFORTS["Codex"],
            "reason": codex_reason,
            "capability_note": codex_note,
        })

        claude_installed = bool(claude_path)
        claude_task_enabled = False
        claude_reason = ""
        claude_note = ""
        if not claude_installed:
            claude_reason = server_text(None, "cli_not_installed", name="Claude")
        else:
            capable, cap_err = claude_check.result()
            claude_note = cap_err
            if capable and sys.platform == "win32":
                claude_task_enabled = True
                claude_reason = _with_note(server_text(None, "cli_chat_task_supported"), claude_note)
            else:
                claude_task_enabled = False
                if not capable:
                    claude_reason = (
                        server_text(None, "cli_chat_task_unsupported_detail", detail=cap_err)
                        if cap_err
                        else server_text(None, "cli_chat_task_unsupported")
                    )
                else:
                    claude_reason = _with_note(server_text(None, "cli_chat_task_windows_only"), claude_note)

        agents.append({
            "name": "Claude",
            "identity": agent_identity("Claude", worker),
            "installed": claude_installed,
            "chat_enabled": claude_installed,
            "task_enabled": claude_task_enabled,
            "streaming": False,
            "model": DEFAULT_ENGINE_MODELS["Claude"],
            "effort": DEFAULT_ENGINE_EFFORTS["Claude"],
            "reason": claude_reason,
            "capability_note": claude_note,
        })

        agy_installed = bool(agy_path)
        agy_capable = False
        agy_task_enabled = False
        agy_reason = ""
        agy_note = ""
        if not agy_installed:
            agy_reason = server_text(None, "cli_not_installed", name="Antigravity")
        else:
            capable, cap_err = agy_check.result()
            agy_capable = capable
            agy_note = cap_err
            if capable and sys.platform == "win32":
                agy_task_enabled = True
                agy_reason = _with_note(server_text(None, "cli_agy_task_supported"), agy_note)
            else:
                agy_task_enabled = False
                if not capable:
                    agy_reason = (
                        server_text(None, "cli_agy_unsupported_detail", detail=cap_err)
                        if cap_err
                        else server_text(None, "cli_agy_task_unsupported")
                    )
                else:
                    agy_reason = _with_note(server_text(None, "cli_agy_task_windows_only"), agy_note)

        agents.append({
            "name": "Antigravity",
            "identity": agent_identity("Antigravity", worker),
            "installed": agy_installed,
            "chat_enabled": agy_capable,
            "task_enabled": agy_task_enabled,
            "streaming": False,
            "model": DEFAULT_ENGINE_MODELS["Antigravity"],
            "effort": DEFAULT_ENGINE_EFFORTS["Antigravity"],
            "reason": agy_reason,
            "capability_note": agy_note,
        })

        return agents
