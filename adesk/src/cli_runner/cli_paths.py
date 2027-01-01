# -*- coding: utf-8 -*-
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
from pathlib import Path

from ..fileio import read_json
from . import claude_api_billing
from . import grok_setup

rg_paths = {}
_rg_path_lock = threading.Lock()
APP_PACKAGES_KEY = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"
CODEX_APP_PACKAGE = re.compile(r"openai\.codex_(\d+(?:\.\d+)*)_", re.I)
COMPACT_AT_WINDOW_END = {"Claude": {"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "1000000"},
                         "Antigravity": {"AGY_CLI_AUTO_COMPACT_OVERRIDE": "100%"}}
SHELL_PATH_SECONDS = 5
SHELL_PATH_MARK = "__ADESK_PATH__"
CODEX_UPDATE_ARGS = ("-c", "check_for_update_on_startup=false")


def codex_app_server_command(executable):
    return [str(executable), *CODEX_UPDATE_ARGS, "app-server", "--stdio"]


def claude_output_args(cwd):
    user = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    project = Path(cwd) / ".claude"
    key = "bashOutputMaxChars"
    for path in (user / "settings.json", project / "settings.json", project / "settings.local.json"):
        settings = read_json(path)
        if isinstance(settings, dict) and key in settings:
            return []
    return ["--settings", json.dumps({key: 60000})]


def cli_environment(name, environment=None, *, billing=None):
    environment = dict(os.environ if environment is None else environment)
    add_bundled_tools_to_path(environment)
    environment.update(COMPACT_AT_WINDOW_END.get(name, {}))
    if name == "Claude":
        environment["DISABLE_AUTOUPDATER"] = "1"
        environment = claude_api_billing.apply_env(environment, billing)
    elif name == "Antigravity":
        environment["AGY_CLI_DISABLE_AUTO_UPDATE"] = "true"
    elif name == "Grok":
        environment = grok_setup.child_environment(environment)
    return environment


def _windows_local_roots(environ):
    profile = Path(environ.get("USERPROFILE") or Path.home())
    return profile, list(dict.fromkeys((Path(environ.get("LOCALAPPDATA") or profile / "AppData/Local"),
                                        profile / "AppData/Local")))


def _codex_bin_files(roots, filename):
    return sorted(
        (path for root in roots for path in (root / "OpenAI/Codex/bin").glob(f"*/{filename}") if path.is_file()),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )


def cli_install_directories():
    if sys.platform != "win32":
        return [Path.home() / ".adesk/bin", Path.home() / ".local/bin", grok_setup.install_target().parent]
    profile, local_roots = _windows_local_roots(os.environ)
    directories = [Path(os.environ.get("APPDATA") or profile / "AppData/Roaming") / "npm",
                   profile / "AppData/Roaming/npm", profile / ".adesk/bin", profile / ".local/bin",
                   Path(os.environ.get("GROK_HOME") or profile / ".grok") / "bin"]
    for root in local_roots:
        directories.append(root / "agy/bin")
        directories.append(root / "Programs/OpenAI/Codex/bin")
        directories.extend(path.parent for path in _codex_bin_files((root,), "codex.exe"))
    return list(dict.fromkeys(directories))


def _login_shell():
    if os.environ.get("SHELL"):
        return os.environ["SHELL"]
    import pwd
    return pwd.getpwuid(os.getuid()).pw_shell or "/bin/sh"


def login_shell_path():
    script = f"printf '%s' {SHELL_PATH_MARK}; printf '%s' \"$PATH\"; printf '%s' {SHELL_PATH_MARK}"
    try:
        process = subprocess.Popen([_login_shell(), "-ilc", script], stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
    except (OSError, KeyError):
        return None
    with process.stdout:
        try:
            output, _ = process.communicate(timeout=SHELL_PATH_SECONDS)
        except subprocess.TimeoutExpired as exc:
            output = exc.output or b""
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
    parts = os.fsdecode(output).split(SHELL_PATH_MARK)
    return parts[1] if len(parts) == 3 and parts[1] else None


def _add_login_shell_path(environ):
    found = login_shell_path()
    home = Path.home()
    directories = found.split(os.pathsep) if found else [
        "/opt/homebrew/bin", "/usr/local/bin", *(str(home / name) for name in (".local/bin", ".adesk/bin", ".grok/bin"))]
    current = environ.get("PATH", "").split(os.pathsep)
    environ["PATH"] = os.pathsep.join(filter(None, dict.fromkeys((*current, *directories))))


def add_bundled_tools_to_path(environ=os.environ):
    if sys.platform != "win32":
        if os.name == "posix" and environ is os.environ:
            _add_login_shell_path(environ)
        return None
    key = tuple(environ.get(name) for name in ("USERPROFILE", "LOCALAPPDATA", "PATH"))
    with _rg_path_lock:
        cached = rg_paths.get(key)
        if key not in rg_paths or (cached is not None and not cached.is_file()):
            executable = shutil.which("rg", path=environ.get("PATH", ""))
            if executable:
                rg_paths[key] = Path(executable)
                return None
            _, roots = _windows_local_roots(environ)
            found = _codex_bin_files(roots, "rg.exe")
            rg_paths[key] = found[0] if found else None
        executable = rg_paths[key]
        if executable is None:
            return None
        directory = str(executable.parent)
        if any(os.path.normcase(os.path.normpath(part)) == os.path.normcase(directory)
               for part in environ.get("PATH", "").split(os.pathsep) if part):
            return None
        environ["PATH"] = os.pathsep.join(filter(None, (environ.get("PATH"), directory)))
        rg_paths[(*key[:2], environ["PATH"])] = executable
        return directory


def installed_cli_candidates(command):
    suffixes = (".exe", ".cmd", ".bat") if sys.platform == "win32" else ("",)
    for directory in cli_install_directories():
        for suffix in suffixes:
            path = directory / (command + suffix)
            if path.is_file():
                yield str(path)


def find_cli_executable(command):
    return shutil.which(command) or next(installed_cli_candidates(command), None)


def codex_app_executable():
    if sys.platform != "win32":
        return None
    import winreg
    found = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, APP_PACKAGES_KEY) as packages:
            for index in range(winreg.QueryInfoKey(packages)[0]):
                name = winreg.EnumKey(packages, index)
                match = CODEX_APP_PACKAGE.match(name)
                if not match:
                    continue
                try:
                    with winreg.OpenKey(packages, name) as package:
                        root = winreg.QueryValueEx(package, "PackageRootFolder")[0]
                except OSError:
                    continue
                path = Path(root) / "app/resources/codex.exe"
                if path.is_file():
                    found.append((tuple(int(part) for part in match[1].split(".")), str(path)))
    except OSError:
        return None
    return max(found)[1] if found else None


def codex_app_managed(executable):
    profile = Path.home()
    path = Path(executable).resolve()
    if sys.platform == "win32":
        roots = (Path(os.environ.get("LOCALAPPDATA") or profile / "AppData/Local"), profile / "AppData/Local")
        if any(path.is_relative_to((root / "OpenAI/Codex/bin").resolve()) for root in roots):
            return True
        return any(parent.parent.name.lower() == "windowsapps" and parent.name.lower().startswith("openai.codex_")
                   for parent in path.parents)
    return any(parent.name.lower() == "codex.app" for parent in path.parents)
