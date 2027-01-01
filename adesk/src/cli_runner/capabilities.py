# -*- coding: utf-8 -*-
from __future__ import annotations

from ..texts import server_text
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time

from .cli_paths import cli_environment
from . import cli_paths
from . import grok_setup
from . import winjob

CHECK_TIMEOUT_SECONDS = 10.0
ROUTE_TIMEOUT_SECONDS = 25.0
ROUTE_MEMORY_SECONDS = 600.0

_results: dict[str, tuple[tuple, str]] = {}
_routes: dict[tuple, float] = {}
_results_lock = threading.Lock()


def clear_capability_cache() -> None:
    with _results_lock:
        _results.clear()
        _routes.clear()


def find_codex_executable():
    executable = shutil.which("codex")
    if executable and not cli_paths.codex_app_managed(executable):
        return executable
    candidates = list(cli_paths.installed_cli_candidates("codex"))
    official = next((path for path in candidates if not cli_paths.codex_app_managed(path)), None)
    return official or cli_paths.codex_app_executable() or executable or next(iter(candidates), None)


def find_grok_executable():
    candidates = {}
    for found in filter(None, (shutil.which("grok"), *cli_paths.installed_cli_candidates("grok"))):
        candidates.setdefault(os.path.normcase(found), found)
    unconfirmed = None
    for path in candidates.values():
        official = _is_official_grok(path)
        if official:
            return path
        if official is None:
            unconfirmed = unconfirmed or path
    return unconfirmed


def forget_grok_route() -> None:
    with _results_lock:
        _routes.clear()


def grok_route_remembered(executable: str) -> bool:
    stamp = executable_stamp(executable)
    with _results_lock:
        expires = _routes.get(stamp)
    return expires is not None and time.monotonic() < expires


def remember_grok_route(executable: str, reason: str) -> None:
    if reason:
        forget_grok_route()
        return
    stamp = executable_stamp(executable)
    if stamp is not None:
        with _results_lock:
            _routes[stamp] = time.monotonic() + ROUTE_MEMORY_SECONDS


def grok_route(executable: str, env=None, cwd=None) -> tuple[str, str]:
    try:
        res = winjob.run_command([executable, "models"], cwd=Path.home() if cwd is None else cwd,
                                 env=env or cli_environment("Grok"),
                                 timeout=ROUTE_TIMEOUT_SECONDS, kill_on_close=True, detached_output=True)
    except (OSError, subprocess.TimeoutExpired):
        res = None
    reason = grok_route_reason(res)
    if reason or (env is None and cwd is None):
        remember_grok_route(executable, reason)
    if not reason:
        return "account", reason
    kind = grok_setup.account_route(res.stdout) if res is not None else "unknown"
    return (kind if kind in ("key", "signed_out") else "unknown"), reason


def grok_route_block(executable: str, env=None, cwd=None) -> str:
    return grok_route(executable, env, cwd)[1]


def grok_route_reason(models_result) -> str:
    route = grok_setup.account_route(models_result.stdout) if models_result is not None else "unknown"
    if route == "key":
        return server_text(None, "cli_setup_grok_route")
    if route == "signed_out":
        return server_text(None, "cli_setup_grok_signed_out")
    if route != "account" or models_result.returncode != 0:
        return server_text(None, "cli_setup_grok_unchecked")
    return ""


def _cached_output(key: str, stamp: tuple | None) -> tuple[tuple | None, bool]:
    with _results_lock:
        previous = _results.get(key)
    return previous, bool(previous) and stamp is not None and previous[0] == stamp


def _store_output(key: str, stamp: tuple | None, output: str) -> None:
    if stamp is not None:
        with _results_lock:
            _results[key] = (stamp, output)


def _is_official_grok(executable: str) -> bool | None:
    key = f"grok-version:{executable}"
    stamp = executable_stamp(executable)
    previous, current = _cached_output(key, stamp)
    if current:
        return grok_setup.is_official_version(previous[1])
    try:
        res = winjob.run_command([executable, "version"], env=cli_environment("Grok"), timeout=CHECK_TIMEOUT_SECONDS,
                                 kill_on_close=True, detached_output=True)
    except subprocess.TimeoutExpired:
        return None
    except OSError:
        return False
    if res.returncode != 0:
        return False
    _store_output(key, stamp, res.stdout or "")
    return grok_setup.is_official_version(res.stdout)


def executable_stamp(executable: str) -> tuple | None:
    try:
        stat = os.stat(executable)
    except (OSError, ValueError):
        return None
    return os.path.normcase(os.path.abspath(executable)), stat.st_size, stat.st_mtime_ns


def _check_help(name: str, executable: str, judge) -> tuple[bool, str]:
    if not executable:
        return False, server_text(None, "cli_not_installed", name=name)
    stamp = executable_stamp(executable)
    previous, current = _cached_output(name, stamp)
    if current:
        return judge(previous[1])
    try:
        res = winjob.run_command(
            [executable, *cli_paths.CODEX_UPDATE_ARGS, "--help"] if name == "Codex" else [executable, "--help"],
            env=cli_environment(name),
            timeout=CHECK_TIMEOUT_SECONDS,
            kill_on_close=True,
            **({"detached_output": True} if name == "Grok" else {}),
        )
    except subprocess.TimeoutExpired:
        if previous:
            return judge(previous[1])
        if name == "Grok":
            return False, server_text(None, "cli_grok_capability_timeout", seconds=CHECK_TIMEOUT_SECONDS)
        return True, server_text(None, "cli_capability_timeout", name=name, seconds=CHECK_TIMEOUT_SECONDS)
    except Exception as err:
        return False, server_text(None, "cli_capability_failed", name=name, detail=err)
    if res.returncode != 0:
        return False, server_text(None, "cli_help_failed", name=name, code=res.returncode)
    help_text = (res.stdout or "") + (res.stderr or "")
    _store_output(name, stamp, help_text)
    return judge(help_text)


def _judge_codex(help_text: str) -> tuple[bool, str]:
    if not re.search(r"^\s*app-server\b", help_text, re.MULTILINE):
        return False, server_text(None, "cli_codex_app_server_missing")
    return True, ""


def _judge_antigravity(help_text: str) -> tuple[bool, str]:
    if not re.search(r"^\s*acp\b", help_text, re.MULTILINE):
        return False, server_text(None, "cli_agy_acp_missing")
    if not re.search(r"--dangerously-skip-permissions\b", help_text):
        return False, server_text(None, "cli_options_missing", name="Antigravity", options="--dangerously-skip-permissions")
    return True, ""


def _judge_claude(help_text: str) -> tuple[bool, str]:
    missing = []
    if not (re.search(r"--permission-mode\b", help_text) and "bypassPermissions" in help_text):
        missing.append("--permission-mode (bypassPermissions)")
    if not (re.search(r"--output-format\b", help_text) and "stream-json" in help_text):
        missing.append("--output-format (stream-json)")
    for option in ("--verbose", "--model", "--effort", "--no-session-persistence", "--strict-mcp-config",
                   "--mcp-config", "--setting-sources", "--settings"):
        if not re.search(re.escape(option) + r"\b", help_text):
            missing.append(option)
    if missing:
        return False, server_text(None, "cli_options_missing", name="Claude", options=", ".join(missing))
    return True, ""


def _judge_grok(help_text: str) -> tuple[bool, str]:
    missing = [command for command in grok_setup.REQUIRED_COMMANDS
               if not re.search(rf"^\s+{command}\s", help_text, re.MULTILINE)]
    if missing:
        return False, server_text(None, "cli_options_missing", name="Grok", options=", ".join(missing))
    return True, ""


def check_grok_capability(executable: str) -> tuple[bool, str]:
    return _check_help("Grok", executable, _judge_grok)


def check_codex_capability(executable: str) -> tuple[bool, str]:
    return _check_help("Codex", executable, _judge_codex)


def check_antigravity_capability(executable: str) -> tuple[bool, str]:
    return _check_help("Antigravity", executable, _judge_antigravity)


def check_claude_capability(executable: str) -> tuple[bool, str]:
    return _check_help("Claude", executable, _judge_claude)
