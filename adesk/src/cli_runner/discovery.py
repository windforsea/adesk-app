# -*- coding: utf-8 -*-
from __future__ import annotations

from ..texts import server_text
from functools import partial

import time
from typing import Any, Dict, List

from ..identity import agent_identity
from .defaults import DEFAULT_ENGINE_EFFORTS, DEFAULT_ENGINE_MODELS
from . import capabilities
from . import cli_paths
from . import setup
from .late_checks import CheckRegistry, DaemonCall

DISCOVER_WAIT_SECONDS = 8.0


def _with_note(reason: str, note: str) -> str:
    return f"{reason} ({note})" if note else reason


def _claude_reason(capable: bool, note: str) -> str:
    if capable:
        return _with_note(server_text(None, "cli_chat_task_supported"), note)
    if note:
        return server_text(None, "cli_chat_task_unsupported_detail", detail=note)
    return server_text(None, "cli_chat_task_unsupported")


def _agy_reason(capable: bool, note: str) -> str:
    if capable:
        return _with_note(server_text(None, "cli_agy_task_supported"), note)
    if note:
        return server_text(None, "cli_agy_unsupported_detail", detail=note)
    return server_text(None, "cli_agy_task_unsupported")


def _grok_reason(capable: bool, note: str) -> str:
    return _claude_reason(capable, note) if capable else note


def _agent_entry(name: str, worker: str, outcome, reason_for, *, chat_requires_capability: bool) -> Dict[str, Any]:
    installed = outcome is not None
    capable = False
    note = ""
    if not installed:
        reason = server_text(None, "cli_not_installed", name=name)
    else:
        capable, note = outcome
        reason = reason_for(capable, note) if reason_for else note
    return {
        "name": name,
        "identity": agent_identity(name, worker),
        "installed": installed,
        "chat_enabled": capable if chat_requires_capability else installed,
        "task_enabled": capable,
        "streaming": False,
        "model": DEFAULT_ENGINE_MODELS[name],
        "effort": DEFAULT_ENGINE_EFFORTS[name],
        "reason": reason,
        "capability_note": note,
    }


def _checking_entry(name: str, worker: str) -> Dict[str, Any]:
    entry = _agent_entry(name, worker, None, None, chat_requires_capability=True)
    entry.update(reason="", checking=True)
    return entry


class DiscoveryMixin:
    def discover(self, worker: str = "작업자") -> List[Dict[str, Any]]:
        lines = (
            ("Codex", partial(self._check_with_login, "Codex", capabilities.find_codex_executable,
                              capabilities.check_codex_capability, chat_requires_capability=True),
             None, True),
            ("Claude", partial(self._check_with_login, "Claude", lambda: cli_paths.find_cli_executable("claude"),
                               capabilities.check_claude_capability, chat_requires_capability=False),
             _claude_reason, False),
            ("Antigravity", partial(self._check_with_login, "Antigravity", lambda: cli_paths.find_cli_executable("agy"),
                                    capabilities.check_antigravity_capability, chat_requires_capability=True),
             _agy_reason, True),
            ("Grok", self._check_grok_account, _grok_reason, True),
        )
        registry = self._check_registry()
        calls = [registry.join(name, target) for name, target, _, _ in lines]
        deadline = time.monotonic() + DISCOVER_WAIT_SECONDS
        agents = []
        for (name, _, reason_for, chat_requires_capability), call in zip(lines, calls):
            if not call.done.wait(max(0.0, deadline - time.monotonic())):
                agents.append(_checking_entry(name, worker))
                continue
            registry.release(name, call)
            agents.append(_agent_entry(name, worker, call.result(), reason_for,
                                       chat_requires_capability=chat_requires_capability))
        return agents

    def checks_running(self) -> bool:
        return self._check_registry().running()

    def discard_checks(self) -> None:
        self._check_registry().discard()

    def _check_registry(self) -> CheckRegistry:
        return self.__dict__.get("_checks") or self.__dict__.setdefault("_checks", CheckRegistry())

    def _check_with_login(self, name: str, find, check, *, chat_requires_capability: bool):
        executable = find()
        if not executable:
            return None
        if self.knows_login(name):
            return check(executable)
        incapable = self.__dict__.setdefault("_incapable", {})
        stamp = (executable, capabilities.executable_stamp(executable))
        login = None
        if incapable.get(name) != stamp:
            login = DaemonCall(partial(setup.verify_login, name), "cli-login")
        outcome = check(executable)
        if chat_requires_capability and not outcome[0]:
            incapable[name] = stamp
            return outcome
        incapable.pop(name, None)
        self.remember_login(name, login.result() if login else setup.verify_login(name))
        return outcome

    def _check_grok_account(self):
        executable = capabilities.find_grok_executable()
        if not executable:
            return None
        capable, note = capabilities.check_grok_capability(executable)
        if not capable:
            return capable, note
        if not capabilities.grok_route_remembered(executable):
            route, blocked = capabilities.grok_route(executable)
            if route in ("key", "signed_out"):
                self.__dict__["_grok_confirmed"] = False
                return False, blocked
            if route != "account" and not self.__dict__.get("_grok_confirmed"):
                return False, blocked
        self.__dict__["_grok_confirmed"] = True
        self.record_login("Grok", True)
        return capable, note
