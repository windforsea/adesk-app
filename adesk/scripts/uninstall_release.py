from __future__ import annotations

import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

if __package__:
    from . import install_release as installer
    from . import install_release_ui as setup
    from ..src.texts.release_messages import release_language, release_text
    from ..src import app_update as local
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.path.append(str(Path(__file__).resolve().parents[1] / "src"))
    import install_release as installer
    import install_release_ui as setup
    from release_messages import release_language, release_text
    import app_update as local

UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\ADesk"
HELPERS = (
    ("scripts", "uninstall_release.py"), ("scripts", "install_release.py"), ("scripts", "install_release_ui.py"),
    ("src", "app_update.py"), ("src/texts", "release_messages.py"), ("src/storage", "ui_locale.py"),
)
WORKSPACE_PREFIX = "adesk-uninstall-"
SHORTCUT = "ADesk.lnk"
CSIDL_PROGRAMS, CSIDL_DESKTOPDIRECTORY = 0x02, 0x10
LAST_ENTRIES = ("runtime", "scripts", ".adesk-installed")
MB_YESNOCANCEL, MB_DEFBUTTON2 = 0x3, 0x100
MB_ICONERROR, MB_ICONWARNING, MB_ICONINFORMATION = 0x10, 0x30, 0x40
MB_SETFOREGROUND, MB_TOPMOST = 0x10000, 0x40000
IDYES, IDNO = 6, 7
PARENT_WAIT_SECONDS = 30
CLEANUP_DELAY_SECONDS = 3


def installed_version(product: Path) -> str | None:
    marker = Path(product) / ".adesk-installed"
    try:
        if not marker.is_file():
            return None
        value = marker.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None
    return value if local.numeric_version(value) else None


def uninstall_command(product: Path) -> str:
    product = Path(product)
    return (f'"{product / "runtime" / "pythonw.exe"}" -I -B "{product / "scripts" / "uninstall_release.py"}"'
            f' --bootstrap --product "{product}"')


def registration_values(product: Path) -> dict:
    product = Path(product)
    return dict(DisplayName="ADesk", DisplayVersion=installed_version(product) or "", Publisher="ADesk",
                DisplayIcon=str(product / "ADesk.exe"), InstallLocation=str(product),
                UninstallString=uninstall_command(product), NoModify=1, NoRepair=1)


def write_registration(values: dict) -> None:
    import winreg

    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY, 0, winreg.KEY_SET_VALUE) as key:
        for name, value in values.items():
            kind = winreg.REG_DWORD if isinstance(value, int) else winreg.REG_SZ
            winreg.SetValueEx(key, name, 0, kind, value)


def delete_registration() -> None:
    import winreg

    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY)
    except FileNotFoundError:
        pass


def register(product: Path) -> bool:
    product = Path(product).resolve()
    if sys.platform != "win32" or not (product / ".adesk-installed").is_file():
        return False
    write_registration(registration_values(product))
    return True


def shortcut_folders() -> list[Path]:
    import ctypes

    folders = []
    for csidl in (CSIDL_PROGRAMS, CSIDL_DESKTOPDIRECTORY):
        buffer = ctypes.create_unicode_buffer(32768)
        if ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, buffer) == 0 and buffer.value:
            folders.append(Path(buffer.value))
    return folders


def message_box(text: str, flags: int) -> int:
    import ctypes

    return ctypes.windll.user32.MessageBoxW(None, text, release_text("uninstall_title"),
                                            flags | MB_SETFOREGROUND | MB_TOPMOST)


def alert(text: str, *, error: bool = True) -> None:
    if sys.platform == "win32":
        message_box(text, MB_ICONERROR if error else MB_ICONINFORMATION)
    else:
        print(text, file=sys.stderr)


def ask_keep_records() -> bool | None:
    answer = message_box(release_text("uninstall_confirm"), MB_YESNOCANCEL | MB_ICONWARNING | MB_DEFBUTTON2)
    return False if answer == IDYES else True if answer == IDNO else None


def check_worker_python(product: Path) -> None:
    if Path(sys.executable).resolve().is_relative_to(Path(product).resolve()):
        raise ValueError(release_text("uninstall_python_inside"))


def wait_parent(owner: dict | None) -> None:
    if not owner:
        return
    try:
        process = local.open_owner(owner)
    except (OSError, ValueError):
        return
    with process:
        deadline = time.monotonic() + PARENT_WAIT_SECONDS
        while not process.exited() and time.monotonic() < deadline:
            time.sleep(.1)


def remove(path: Path, problems: list[Path]) -> None:
    try:
        if path.is_symlink() or path.is_junction():
            problems.append(path)
        elif path.is_dir():
            shutil.rmtree(path)
        elif path.exists():
            path.unlink()
    except OSError:
        problems.append(path)


def remove_product(product: Path, problems: list[Path]) -> None:
    try:
        backup = (installer.check_previous(product).name,)
    except ValueError:
        backup = ()
    managed = sorted(installer.MANAGED_ENTRIES - set(LAST_ENTRIES))
    for name in (*managed, installer.JOURNAL, *backup, *LAST_ENTRIES):
        remove(product / name, problems)


def remove_empty(path: Path) -> None:
    try:
        path.rmdir()
    except OSError:
        pass


def shell_safe(path: Path) -> bool:
    return "%" not in str(path)


def cleanup_command(paths: list[Path]) -> str:
    removals = " & ".join(f'rd /s /q "{path}"' for path in paths if shell_safe(path))
    shell = Path(os.environ.get("SystemRoot") or r"C:\Windows") / "System32" / "cmd.exe"
    return f'"{shell}" /d /v:off /s /c "ping -n {CLEANUP_DELAY_SECONDS + 1} 127.0.0.1 >nul & {removals}"'


def schedule_cleanup(paths: list[Path]) -> None:
    paths = [path for path in paths if path.is_dir() and shell_safe(path)]
    if not paths or sys.platform != "win32":
        return
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(cleanup_command(paths), cwd=tempfile.gettempdir(), creationflags=flags, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def worker_workspace(workspace: Path | None) -> Path | None:
    if workspace is None:
        return None
    workspace = Path(workspace).resolve()
    temporary = Path(tempfile.gettempdir()).resolve()
    if workspace.parent != temporary or not workspace.name.startswith(WORKSPACE_PREFIX):
        return None
    return workspace


def result_text(product: Path, keep_records: bool, problems: list[Path], registered: bool) -> str:
    if problems:
        text = release_text("uninstall_remaining", paths="\n".join(map(str, problems)))
        return text + ("\n\n" + release_text("uninstall_retry") if registered else "")
    text = release_text("uninstall_done")
    if keep_records and (product / "records").is_dir():
        text += "\n\n" + release_text("uninstall_records_kept", path=product / "records")
    return text


def uninstall(product: Path, keep_records: bool, user_lock: Path) -> tuple[list[Path], bool]:
    problems: list[Path] = []
    user_lock.mkdir(parents=True, exist_ok=True)
    with installer.install_lock(user_lock):
        with installer.install_lock(product):
            directory = local.runtime_directory(product)
            with ExitStack() as locks:
                try:
                    locks.enter_context(local.lock_file(directory / "transition.lock"))
                    locks.enter_context(local.lock_file(directory / "session.lock"))
                except OSError as error:
                    raise RuntimeError(release_text("uninstall_app_running")) from error
                for folder in shortcut_folders():
                    remove(folder / SHORTCUT, problems)
                remove_product(product, problems)
            if not keep_records:
                remove(product / "records", problems)
        remove(product / ".install.lock", problems)
    remove_empty(product)
    if product.parent.name.casefold() == "adesk":
        remove_empty(product.parent)
    registered = any((product / name).exists() for name in ("runtime", "scripts"))
    if not registered:
        delete_registration()
    if product.is_dir():
        known = {"records"} if keep_records else set()
        problems.extend(path for path in sorted(product.iterdir())
                        if path.name not in known and path not in problems)
    return problems, registered


def run_worker(product: Path, owner: dict | None = None, workspace: Path | None = None) -> int:
    with release_language(product / "records"):
        workspace = worker_workspace(workspace)
        try:
            return _run_worker(product, owner, workspace)
        except (OSError, ValueError, RuntimeError) as problem:
            alert(release_text("uninstall_failed", problem=problem))
            schedule_cleanup([workspace] if workspace else [])
            return 1


def _run_worker(product: Path, owner: dict | None, workspace: Path | None) -> int:
    if sys.platform != "win32":
        raise ValueError(release_text("uninstall_windows_required"))
    check_worker_python(product)
    if not (product / ".adesk-installed").is_file():
        raise ValueError(release_text("uninstall_not_installed", product=product))
    wait_parent(owner)
    cleanup = [workspace] if workspace else []
    try:
        setup.check_not_running(product)
    except ValueError:
        alert(release_text("uninstall_app_running"))
        schedule_cleanup(cleanup)
        return 1
    keep_records = ask_keep_records()
    if keep_records is None:
        schedule_cleanup(cleanup)
        return 0
    user_lock = setup.user_lock_directory()
    problems, registered = uninstall(product, keep_records, user_lock)
    if not registered and user_lock.is_dir() and not shell_safe(user_lock):
        problems.append(user_lock)
    alert(result_text(product, keep_records, problems, registered), error=bool(problems))
    schedule_cleanup(cleanup + ([] if registered else [user_lock]))
    return 1 if problems else 0


def bootstrap(product: Path) -> int:
    python = local.ensure_updater(product)
    workspace = Path(tempfile.mkdtemp(prefix=WORKSPACE_PREFIX))
    try:
        for folder, name in HELPERS:
            shutil.copyfile(product / folder / name, workspace / name)
        owner = local.process_owner()
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        subprocess.Popen([str(python), "-I", "-B", str(workspace / "uninstall_release.py"), "--worker",
                          "--product", str(product), "--workspace", str(workspace),
                          "--parent-pid", str(owner["pid"]), "--parent-started", str(owner["started"])],
                         cwd=workspace, creationflags=flags, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except BaseException:
        shutil.rmtree(workspace, ignore_errors=True)
        raise
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=release_text("uninstall_description"))
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--bootstrap", action="store_true")
    mode.add_argument("--worker", action="store_true")
    parser.add_argument("--product", type=Path, required=True)
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--parent-pid", type=int)
    parser.add_argument("--parent-started", type=int)
    args = parser.parse_args(argv)
    product = args.product.resolve()
    if args.worker:
        owner = dict(pid=args.parent_pid, started=args.parent_started) if args.parent_pid else None
        return run_worker(product, owner, args.workspace)
    with release_language(product / "records"):
        try:
            if sys.platform != "win32":
                raise ValueError(release_text("uninstall_windows_required"))
            if not (product / ".adesk-installed").is_file():
                raise ValueError(release_text("uninstall_not_installed", product=product))
            return bootstrap(product)
        except (OSError, ValueError, subprocess.SubprocessError) as problem:
            alert(release_text("uninstall_failed", problem=problem))
            return 1


if __name__ == "__main__":
    raise SystemExit(main())
