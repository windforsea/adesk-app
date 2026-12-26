# -*- coding: utf-8 -*-
from __future__ import annotations

import asyncio
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from ..identity import CLI_NAMES as COMMANDS
from ..texts import server_text

import psutil

from .cli_paths import cli_environment
from . import capabilities
from . import cli_paths
from . import grok_setup
from . import winjob

INSTALL_URLS = {"Codex": "https://chatgpt.com/codex/install",
                "Claude": "https://claude.ai/install",
                "Antigravity": "https://antigravity.google/cli/install",
                "Grok": "https://x.ai/cli/unified/install"}
VERSION_PATTERN = re.compile(r"(?<![\w.])(\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)(?:\+[0-9A-Za-z.-]+)?(?![\w.])")
VERSION_ARGUMENTS = {"Grok": ["version"]}
INSTALL_REASON_LIMIT = 600
CLI_UPDATE_WAIT_SECONDS = 30
CLI_UPDATE_POLL_SECONDS = 1
LOGIN_EXPIRY_NOTICE_DAYS = 10


def executable_for(name):
    if name not in COMMANDS:
        raise ValueError(server_text(None, "cli_setup_unsupported"))
    if name == "Codex":
        return capabilities.find_codex_executable()
    if name == "Grok":
        return capabilities.find_grok_executable()
    return cli_paths.find_cli_executable(COMMANDS[name])


def initial_status(name):
    return _probe_cli(name)[1]


def _probe_cli(name):
    executable = executable_for(name)
    installed = bool(executable)
    row = dict(name=name, installed=installed, logged_in=None, action="login" if installed else "install",
                busy=False, message=server_text(None, "cli_setup_check_login") if installed else server_text(None, "cli_setup_install"),
                login_expiry_notice="", error="", update_error="", update_skip_reason="", version="", latest_version="", update_available=False,
                version_state=("app_managed" if name == "Codex" and installed and cli_paths.codex_app_managed(executable)
                               else "automatic" if installed else "unknown"), can_update=False)
    return executable, row


def extract_version(text):
    match = VERSION_PATTERN.search(str(text))
    return match.group(1) if match else ""


def process_environment():
    environment = os.environ.copy()
    environment.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    return environment


def run_owned_hidden(command, timeout, environment, cwd=None):
    return winjob.run_command(command, cwd=cwd or Path.home(), env=environment, timeout=timeout, kill_on_close=True)


def run_hidden(command, timeout=25, environment=None, owned=False, detached=False):
    name = next((name for name, binary in COMMANDS.items()
                 if Path(command[0]).stem.lower() == binary), None)
    environment = environment or process_environment()
    if not owned:
        environment = cli_environment(name, environment)
        if name == "Codex":
            command = [command[0], *cli_paths.CODEX_UPDATE_ARGS, *command[1:]]
    if detached or name == "Grok":
        return winjob.run_command(command, cwd=Path.home(), env=environment, timeout=timeout, kill_on_close=True,
                                  detached_output=True)
    if owned or name == "Antigravity":
        return run_owned_hidden(command, timeout, environment)
    return winjob.run_command(command, cwd=Path.home(), env=environment, timeout=timeout, kill_on_close=True)


def login_expiry_notice(name, value, now=None):
    if not isinstance(value, str):
        return ""
    try:
        expires = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        if expires.tzinfo is None:
            return ""
        now = now or datetime.now().astimezone()
        remaining = expires - now
        date = expires.astimezone(now.tzinfo).strftime("%Y-%m-%d")
    except (ValueError, OverflowError, OSError):
        return ""
    if remaining > timedelta(days=LOGIN_EXPIRY_NOTICE_DAYS):
        return ""
    if remaining <= timedelta(0):
        return server_text(None, "cli_setup_login_expired", name=name, date=date)
    return server_text(None, "cli_setup_login_expires", name=name, date=date)


def login_status(name, executable, details=None):
    if name == "Grok":
        return grok_setup.parse_login(run_hidden([executable, "whoami", "--format", "json"]).stdout)
    arguments = {"Codex": ["login", "status"], "Claude": ["auth", "status", "--json"],
                 "Antigravity": ["login", "--status"]}[name]
    result = run_hidden([executable, *arguments])
    if name == "Claude":
        payload = json.loads(result.stdout)
        if not isinstance(payload, dict) or type(payload.get("loggedIn")) is not bool:
            raise ValueError(server_text(None, "cli_setup_claude_login_shape"))
        if result.returncode and payload["loggedIn"]:
            raise ValueError(server_text(None, "cli_setup_claude_login_error"))
        if details is not None:
            details["login_expires_at"] = payload.get("loginExpiresAt")
        return payload["loggedIn"]
    return result.returncode == 0


def verify_login(name):
    executable = executable_for(name)
    if not executable:
        return None
    try:
        return login_status(name, executable)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None


def _grok_block_reason(executable, logged_in):
    capable, note = capabilities.check_grok_capability(executable)
    if not capable:
        return note
    if not logged_in:
        return ""
    try:
        result = run_hidden([executable, "models"])
    except (OSError, subprocess.TimeoutExpired):
        result = None
    return capabilities.grok_route_reason(result)


def inspect_cli(name, probe=None):
    executable, row = probe if probe is not None else _probe_cli(name)
    if not executable:
        return row
    try:
        details = {}
        row["logged_in"] = login_status(name, executable, details)
        row["action"] = None if row["logged_in"] else "login"
        row["message"] = "" if row["logged_in"] else server_text(
            None, "cli_setup_login_unverified" if row["logged_in"] is None else "cli_setup_login")
        if row["logged_in"] and name == "Claude":
            row["login_expiry_notice"] = login_expiry_notice(name, details.get("login_expires_at"))
            if row["login_expiry_notice"]:
                row["action"] = "login"
        if row["logged_in"] and row["version_state"] == "app_managed":
            row.update(action="install", message=server_text(None, "cli_setup_codex_app"))
    except (OSError, subprocess.TimeoutExpired, ValueError):
        row.update(message=server_text(None, "cli_setup_login_unverified"), error=server_text(None, "cli_setup_check_failed"))
    if name == "Grok":
        row["error"] = _grok_block_reason(executable, row["logged_in"]) or row["error"]
    try:
        result = run_hidden([executable, *VERSION_ARGUMENTS.get(name, ["--version"])])
        row["version"] = extract_version(result.stdout) if result.returncode == 0 else ""
        if not row["version"]:
            raise ValueError(server_text(None, "cli_setup_version_unknown"))
    except (OSError, subprocess.TimeoutExpired, ValueError):
        pass
    return row


async def run_setup(pool, name, *, update=False, action=None, progress=None):
    if not update and not action:
        return await asyncio.to_thread(check_cli, name, False)
    try:
        if pool:
            await pool.block(name)
        if action:
            return await asyncio.to_thread(perform_action, name, action, progress)
        return await asyncio.to_thread(check_cli, name, True)
    finally:
        if pool:
            pool.unblock(name)


def check_cli(name, auto_update=False):
    executable, row = _probe_cli(name)
    if auto_update and row["installed"] and row["version_state"] == "automatic":
        return perform_action(name, "update", lambda message: None, executable=executable)
    return inspect_cli(name, (executable, row))


def install_command(name):
    url = INSTALL_URLS[name]
    environment = process_environment()
    if name == "Codex":
        environment["CODEX_NON_INTERACTIVE"] = "1"
    if sys.platform == "win32":
        shell = shutil.which("powershell.exe")
        if not shell:
            raise OSError(server_text(None, "cli_setup_powershell_missing"))
        encoding = "[Console]::OutputEncoding = [Text.Encoding]::UTF8; " if name == "Grok" else ""
        script = f"{encoding}$ErrorActionPreference='Stop'; & ([scriptblock]::Create((Invoke-RestMethod -Uri '{url}.ps1'))); if ($LASTEXITCODE) {{ exit $LASTEXITCODE }}"
        return [shell, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script], environment
    if sys.platform == "darwin" or sys.platform.startswith("linux"):
        shell = shutil.which("bash")
        if not shell:
            raise OSError(server_text(None, "cli_setup_bash_missing"))
        return [shell, "-c", f"set -o pipefail; curl -fsSL {shlex.quote(url + '.sh')} | bash"], environment
    raise OSError(server_text(None, "cli_setup_os_unsupported"))


def open_login(name, executable):
    arguments = {"Codex": ["login"], "Claude": ["auth", "login"], "Antigravity": [], "Grok": ["login"]}[name]
    command = [executable, *arguments]
    environment = process_environment()
    if name == "Grok":
        environment = cli_environment(name, environment)
    if sys.platform == "win32":
        process = subprocess.Popen(command, cwd=str(Path.home()), env=environment, shell=False,
                                   creationflags=subprocess.CREATE_NEW_CONSOLE)
    elif sys.platform == "darwin":
        script = shlex.join(command) + "; exit"
        script = script.replace("\\", "\\\\").replace('"', '\\"')
        apple_script = f'tell application "Terminal"\nactivate\nset t to do script "{script}"\nrepeat while busy of t\ndelay 1\nend repeat\nend tell'
        process = subprocess.Popen(["osascript", "-e", apple_script], env=environment)
    else:
        choices = [("gnome-terminal", ["--wait", "--"]), ("konsole", ["--nofork", "-e"]),
                   ("xterm", ["-e"]), ("x-terminal-emulator", ["-e"])]
        terminal = next(((path, args) for binary, args in choices if (path := shutil.which(binary))), None)
        if not terminal:
            raise OSError(server_text(None, "cli_setup_terminal_missing"))
        process = subprocess.Popen([terminal[0], *terminal[1], *command], env=environment)
    process.wait()


def _install_reason(stderr):
    return re.sub(r"\x1b\[[0-9;]*m", "", str(stderr or "")).strip()[-INSTALL_REASON_LIMIT:]


def cli_is_running(name, executable):
    expected = Path(executable).resolve()
    expected_name = expected.name.lower().removesuffix(".exe")
    entrypoints = {expected}
    if name == "Codex" and expected.suffix.lower() in (".cmd", ".bat"):
        entrypoints.add((expected.parent / "node_modules/@openai/codex/bin/codex.js").resolve())
    names = {expected_name, "node", "cmd"}
    targets = {expected}
    if name == "Grok":
        names.update(grok_setup.PROCESS_NAMES)
        targets.update(expected.with_name(part + expected.suffix).resolve() for part in grok_setup.PROCESS_NAMES)
    for process in psutil.process_iter(["name"]):
        try:
            process_name = str(process.info.get("name") or "").lower().removesuffix(".exe")
            if process_name not in names:
                continue
            path = process.as_dict(attrs=["exe"])["exe"]
            if path and Path(path).resolve() in targets:
                return True
            if process_name in ("node", "cmd"):
                for arg in process.cmdline() or []:
                    candidate = Path(str(arg).strip('"'))
                    if candidate.is_absolute() and candidate.resolve() in entrypoints:
                        return True
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            continue
    return False


def perform_action(name, action, progress, clock=time, *, executable=None):
    if name not in COMMANDS or action not in ("install", "login", "update"):
        raise ValueError(server_text(None, "cli_setup_action_invalid"))
    if executable is None:
        executable = executable_for(name)
    failure = ""
    skip_reason = ""
    installed_ok = False
    app_bundle = name == "Codex" and bool(executable) and cli_paths.codex_app_managed(executable)
    try:
        if action == "install":
            if executable and not app_bundle:
                return inspect_cli(name)
            if name == "Grok" and not executable and grok_setup.install_target().exists():
                raise RuntimeError(server_text(None, "cli_setup_grok_foreign", path=grok_setup.install_target()))
            command, environment = install_command(name)
            result = run_hidden(command, timeout=900, environment=environment, owned=True, detached=name == "Grok")
            if result.returncode and name != "Grok":
                raise RuntimeError(server_text(None, "cli_setup_install_exit", returncode=result.returncode))
            executable = executable_for(name)
            if not executable:
                reason = _install_reason(result.stderr) if name == "Grok" else ""
                raise RuntimeError(reason or server_text(None, "cli_setup_install_executable"))
            if name == "Codex" and cli_paths.codex_app_managed(executable):
                raise RuntimeError(server_text(None, "cli_setup_install_restart"))
            installed_ok = True
            progress(dict(installed=True, action="login", logged_in=None,
                          message=server_text(None, "cli_setup_login_checking")))
            if login_status(name, executable) is False:
                progress(dict(logged_in=False, message=server_text(None, "cli_setup_login_window")))
                open_login(name, executable)
        elif action == "login":
            if not executable:
                raise RuntimeError(server_text(None, "cli_setup_executable_missing"))
            progress(server_text(None, "cli_setup_login_window"))
            open_login(name, executable)
        else:
            if not executable:
                raise RuntimeError(server_text(None, "cli_setup_executable_missing"))
            if name == "Codex" and cli_paths.codex_app_managed(executable):
                return inspect_cli(name)
            deadline = clock.monotonic() + CLI_UPDATE_WAIT_SECONDS
            running = cli_is_running(name, executable)
            while running and (remaining := deadline - clock.monotonic()) > 0:
                clock.sleep(min(CLI_UPDATE_POLL_SECONDS, remaining))
                running = cli_is_running(name, executable)
            if running:
                skip_reason = "running"
                failure = (server_text(None, "cli_setup_update_running", time=datetime.now()))
            else:
                result = run_hidden([executable, "update"], timeout=900, owned=True)
                if result.returncode:
                    failure = server_text(None, "cli_setup_update_exit", returncode=result.returncode)
    except (OSError, subprocess.TimeoutExpired, ValueError, RuntimeError) as error:
        if action == "install" and not installed_ok:
            row = inspect_cli(name) if app_bundle else initial_status(name)
            if not app_bundle:
                row.update(installed=False, logged_in=None)
            row.update(action="install", message=server_text(None, "cli_setup_install_failed"),
                       error=server_text(None, "cli_setup_install_timeout") if isinstance(error, subprocess.TimeoutExpired) else str(error))
            return row
        failure = server_text(None, "cli_setup_action_timeout") if isinstance(error, subprocess.TimeoutExpired) else str(error)
    row = inspect_cli(name)
    if action == "update":
        row["update_error"] = failure
        row["update_skip_reason"] = skip_reason
    if failure:
        row["error"] = failure
    return row
