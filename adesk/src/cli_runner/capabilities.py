# -*- coding: utf-8 -*-
from __future__ import annotations

from ..texts import server_text
import os
import re
import shutil
import subprocess
import sys
import threading

from .cli_paths import cli_environment
from . import cli_paths

CHECK_TIMEOUT_SECONDS = 10.0

_results: dict[str, tuple[tuple, str]] = {}
_results_lock = threading.Lock()


def clear_capability_cache() -> None:
    with _results_lock:
        _results.clear()


def find_codex_executable():
    executable = shutil.which("codex")
    if executable and not cli_paths.codex_app_managed(executable):
        return executable
    names = ("codex.exe", "codex.cmd", "codex.bat") if sys.platform == "win32" else ("codex",)
    candidates = [str(path) for directory in cli_paths.cli_install_directories() for name in names
                  if (path := directory / name).is_file()]
    official = next((path for path in candidates if not cli_paths.codex_app_managed(path)), None)
    return official or cli_paths.codex_app_executable() or executable or next(iter(candidates), None)


def _executable_stamp(executable: str) -> tuple | None:
    try:
        stat = os.stat(executable)
    except (OSError, ValueError):
        return None
    return os.path.normcase(os.path.abspath(executable)), stat.st_size, stat.st_mtime_ns


def _check_help(name: str, executable: str, judge, environment=None) -> tuple[bool, str]:
    if not executable:
        return False, server_text(None, "cli_not_installed", name=name)
    stamp = _executable_stamp(executable)
    with _results_lock:
        previous = _results.get(name)
    if previous and stamp is not None and previous[0] == stamp:
        return judge(previous[1])
    try:
        res = subprocess.run(
            [executable, "--help"],
            env=environment() if environment else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=CHECK_TIMEOUT_SECONDS,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
    except subprocess.TimeoutExpired:
        if previous:
            return judge(previous[1])
        return True, server_text(None, "cli_capability_timeout", name=name, seconds=CHECK_TIMEOUT_SECONDS)
    except Exception as err:
        return False, server_text(None, "cli_capability_failed", name=name, detail=err)
    if res.returncode != 0:
        return False, server_text(None, "cli_help_failed", name=name, code=res.returncode)
    help_text = (res.stdout or "") + (res.stderr or "")
    if stamp is not None:
        with _results_lock:
            _results[name] = (stamp, help_text)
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


def check_codex_capability(executable: str) -> tuple[bool, str]:
    return _check_help("Codex", executable, _judge_codex)


def check_antigravity_capability(executable: str) -> tuple[bool, str]:
    return _check_help("Antigravity", executable, _judge_antigravity,
                       lambda: cli_environment("Antigravity", background=True))


def check_claude_capability(executable: str) -> tuple[bool, str]:
    return _check_help("Claude", executable, _judge_claude)
