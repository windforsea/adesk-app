# -*- coding: utf-8 -*-
import os
import re
import shutil
import sys
import threading
from pathlib import Path

from . import claude_api_billing

agy_started = False
_agy_start_lock = threading.Lock()
rg_paths = {}
_rg_path_lock = threading.Lock()
AGY_BACKGROUND_UPDATER = "--bg-updater"
APP_PACKAGES_KEY = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"
CODEX_APP_PACKAGE = re.compile(r"openai\.codex_(\d+(?:\.\d+)*)_", re.I)
COMPACT_AT_WINDOW_END = {"Claude": {"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "1000000"},
                         "Antigravity": {"AGY_CLI_AUTO_COMPACT_OVERRIDE": "100%"}}


def cli_environment(name, environment=None, *, background=False, billing=None):
    global agy_started
    environment = dict(os.environ if environment is None else environment)
    add_bundled_tools_to_path(environment)
    environment.update(COMPACT_AT_WINDOW_END.get(name, {}))
    if name == "Claude":
        environment = claude_api_billing.apply_env(environment, billing)
    if name == "Antigravity" and background:
        environment.setdefault("AGY_CLI_DISABLE_AUTO_UPDATE", "1")
    elif name == "Antigravity":
        with _agy_start_lock:
            if agy_started:
                environment.setdefault("AGY_CLI_DISABLE_AUTO_UPDATE", "1")
            agy_started = True
    return environment


def cli_install_directories():
    if sys.platform != "win32":
        return [Path.home() / ".adesk/bin", Path.home() / ".local/bin"]
    profile = Path(os.environ.get("USERPROFILE") or Path.home())
    local_roots = dict.fromkeys((Path(os.environ.get("LOCALAPPDATA") or profile / "AppData/Local"),
                                profile / "AppData/Local"))
    directories = [Path(os.environ.get("APPDATA") or profile / "AppData/Roaming") / "npm",
                   profile / "AppData/Roaming/npm", profile / ".adesk/bin", profile / ".local/bin"]
    for root in local_roots:
        directories.append(root / "agy/bin")
        directories.append(root / "Programs/OpenAI/Codex/bin")
        codex_files = (root / "OpenAI/Codex/bin").glob("*/codex.exe")
        directories.extend(path.parent for path in sorted(
            (path for path in codex_files if path.is_file()),
            key=lambda path: path.stat().st_mtime, reverse=True))
    return list(dict.fromkeys(directories))


def add_bundled_tools_to_path(environ=os.environ):
    if sys.platform != "win32":
        return None
    key = tuple(environ.get(name) for name in ("USERPROFILE", "LOCALAPPDATA", "PATH"))
    with _rg_path_lock:
        cached = rg_paths.get(key)
        if key not in rg_paths or (cached is not None and not cached.is_file()):
            executable = shutil.which("rg", path=environ.get("PATH", ""))
            if executable:
                rg_paths[key] = Path(executable)
                return None
            profile = Path(environ.get("USERPROFILE") or Path.home())
            roots = dict.fromkeys((Path(environ.get("LOCALAPPDATA") or profile / "AppData/Local"), profile / "AppData/Local"))
            found = sorted((path for root in roots for path in (root / "OpenAI/Codex/bin").glob("*/rg.exe") if path.is_file()),
                           key=lambda path: path.stat().st_mtime, reverse=True)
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


def find_cli_executable(command):
    executable = shutil.which(command)
    if executable:
        return executable
    names = [command + suffix for suffix in (".exe", ".cmd", ".bat")] if sys.platform == "win32" else [command]
    return next((str(path) for directory in cli_install_directories()
                 for name in names if (path := directory / name).is_file()), None)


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
