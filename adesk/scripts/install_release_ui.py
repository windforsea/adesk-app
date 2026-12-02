from __future__ import annotations

import argparse
import os
import subprocess
import sys
import zipfile
from pathlib import Path

if __package__:
    from . import install_release as installer
    from ..src.texts.release_messages import release_language, release_text
    from ..src import app_update
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.path.append(str(Path(__file__).resolve().parents[1] / "src"))
    import install_release as installer
    from release_messages import release_language, release_text
    import app_update

MB_ICONERROR, MB_SETFOREGROUND, MB_TOPMOST = 0x10, 0x10000, 0x40000


def default_root() -> Path:
    location = os.environ.get("LOCALAPPDATA")
    if not location:
        raise ValueError(release_text("install_root_unknown"))
    return Path(location) / "Programs" / "ADesk"


def user_lock_directory() -> Path:
    location = os.environ.get("LOCALAPPDATA")
    if not location:
        raise ValueError(release_text("install_lock_unknown"))
    return Path(location) / "ADesk"


def check_install_target(target: Path) -> None:
    if target.exists() and not (target / ".adesk-installed").is_file():
        if any(entry.is_symlink() or entry.is_junction()
               or not (entry.name == ".install.lock" and entry.is_file() or entry.name == "records" and entry.is_dir())
               for entry in target.iterdir()):
            raise ValueError(release_text("install_target_unknown", target=target))


def check_not_running(target: Path) -> None:
    session = target / "records" / "update" / "session.lock"
    if not session.is_file():
        return
    try:
        with app_update.lock_file(session):
            pass
    except OSError as error:
        raise ValueError(release_text("install_app_running")) from error


def install(source: Path, root: Path, *, lock: Path | None = None) -> Path:
    target = Path(root).resolve() / "adesk"
    lock = lock if lock is not None else user_lock_directory()
    if target.is_symlink() or target.is_junction():
        raise ValueError(release_text("install_target_link"))
    lock.mkdir(parents=True, exist_ok=True)
    with installer.install_lock(lock):
        check_install_target(target)
        check_not_running(target)
        installer.check_environment()
        installer.install_release(source, target.parent)
    return target


def finish(target: Path, shortcut_dirs: list[Path] | None) -> list[str]:
    problems = []
    try:
        app_update.ensure_updater(target)
    except (OSError, ValueError) as error:
        problems.append(release_text("install_worker_failed", error=error))
    try:
        if __package__:
            from . import uninstall_release
        else:
            import uninstall_release
        uninstall_release.register(target)
    except (OSError, ValueError, ImportError) as error:
        problems.append(release_text("install_register_failed", error=error))
    launcher = target / "ADesk.exe"
    try:
        result = subprocess.run([str(launcher), "--create-shortcuts", *map(str, shortcut_dirs or ())],
                                cwd=target, shell=False, capture_output=True)
        if result.returncode != 0:
            reason = (result.stderr or b"").decode("utf-8", errors="replace").strip()
            problems.append(release_text("install_shortcut_failed", error=reason) if reason
                            else release_text("install_shortcut_exit", returncode=result.returncode))
    except OSError as error:
        problems.append(release_text("install_shortcut_failed", error=error))
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    try:
        subprocess.Popen([str(launcher)], cwd=target, creationflags=flags, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as error:
        problems.append(release_text("install_start_failed", error=error))
    return problems


def alert(text: str) -> None:
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, release_text("install_title"), MB_ICONERROR | MB_SETFOREGROUND | MB_TOPMOST)
    else:
        print(text, file=sys.stderr)


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    location = os.environ.get("LOCALAPPDATA")
    data_dir = Path(location) / "Programs" / "ADesk" / "adesk" / "records" if location else None
    with release_language(data_dir):
        args = parse_arguments(argv)
    with release_language(args.root / "adesk" / "records" if args.root is not None else data_dir):
        return install_from_args(args)


def parse_arguments(argv):
    parser = argparse.ArgumentParser(description=release_text("install_description"))
    parser.add_argument("--zip", type=Path, required=True)
    parser.add_argument("--root", type=Path, help=release_text("install_root_help"))
    parser.add_argument("--shortcut-dirs", type=Path, nargs=2, metavar=("START_MENU", "DESKTOP"))
    try:
        return parser.parse_args(argv)
    except SystemExit as error:
        if error.code:
            alert(release_text("install_args_invalid", usage=parser.format_usage()))
        raise


def install_from_args(args):
    try:
        target = install(args.zip, args.root if args.root is not None else default_root())
    except PermissionError as error:
        alert(release_text("install_permission", error=error))
        return 1
    except ValueError as error:
        alert(str(error))
        return 1
    except (OSError, ImportError, subprocess.SubprocessError, zipfile.BadZipFile) as error:
        alert(release_text("install_ui_failed", error=error))
        return 1
    problems = finish(target, args.shortcut_dirs)
    if problems:
        alert(release_text("install_finish_incomplete") + "\n".join(problems))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
