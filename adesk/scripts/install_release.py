from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from contextlib import contextmanager

if __package__:
    from ..src.texts.release_messages import release_language, release_text
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.path.append(str(Path(__file__).resolve().parents[1] / "src" / "storage"))
    sys.path.append(str(Path(__file__).resolve().parents[1] / "src" / "texts"))
    from release_messages import release_language, release_text

TAG_PATTERN = re.compile(r"[A-Za-z0-9._-]+", re.ASCII)
WEBVIEW_CLIENT = r"\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
WEBVIEW_MACHINE_KEY = r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients" + WEBVIEW_CLIENT
WEBVIEW_USER_KEY = r"Software\Microsoft\EdgeUpdate\Clients" + WEBVIEW_CLIENT
PRODUCT_ENTRIES = {"src", "static", "data", "scripts", "runtime", "README.md", "requirements.txt",
                   "ADesk.exe", "release.json"}
MANAGED_ENTRIES = PRODUCT_ENTRIES | {".adesk-installed"}
JOURNAL = ".install-state.json"
MB_ICONERROR, MB_ICONWARNING, MB_ICONINFORMATION = 0x10, 0x30, 0x40
MB_SETFOREGROUND, MB_TOPMOST = 0x10000, 0x40000


def check_environment() -> None:
    if sys.platform != "win32":
        raise ValueError(release_text("install_windows_required"))
    import winreg

    for hive, path in ((winreg.HKEY_LOCAL_MACHINE, WEBVIEW_MACHINE_KEY), (winreg.HKEY_CURRENT_USER, WEBVIEW_USER_KEY)):
        try:
            with winreg.OpenKey(hive, path) as key:
                version, _ = winreg.QueryValueEx(key, "pv")
            if isinstance(version, str) and version.strip() not in ("", "0.0.0.0"):
                return
        except OSError:
            continue
    raise ValueError(release_text("install_webview_required"))


def validate_tag(tag) -> str:
    if not isinstance(tag, str) or not TAG_PATTERN.fullmatch(tag) or tag in (".", ".."):
        raise ValueError(release_text("install_tag_invalid"))
    return tag


def read_release(archive: zipfile.ZipFile) -> dict:
    names = [name for name in archive.namelist() if name.endswith("/release.json")]
    if len(names) != 1:
        raise ValueError(release_text("install_manifest_count"))
    release = json.loads(archive.read(names[0]).decode("utf-8", errors="replace"))
    if not isinstance(release, dict) or type(release.get("format_version")) is not int or release["format_version"] != 3:
        raise ValueError(release_text("install_format_unsupported"))
    tag = validate_tag(release.get("tag"))
    if not isinstance(release.get("runtime"), str) or not release["runtime"]:
        raise ValueError(release_text("install_runtime_version_missing"))
    if names[0] != "adesk/release.json":
        raise ValueError(release_text("install_archive_root"))
    return release


def validate_members(archive: zipfile.ZipFile, tag: str) -> None:
    seen = set()
    for info in archive.infolist():
        name = info.orig_filename
        parts = name.rstrip("/").split("/")
        if (parts[0] != "adesk" or (len(parts) > 1 and parts[1] not in PRODUCT_ENTRIES)
                or any(p in ("", ".", "..") or p.endswith((".", " ")) for p in parts)
                or any(ch in name for ch in "\\:\x00") or stat.S_ISLNK(info.external_attr >> 16)):
            raise ValueError(release_text("install_archive_path", name=name))
        normalized = name.rstrip("/").casefold()
        if normalized in seen:
            raise ValueError(release_text("install_archive_duplicate", name=name))
        seen.add(normalized)
    required = {f"adesk/{name}".casefold() for name in ("release.json", "requirements.txt", "ADesk.exe",
                                                       "src/app.py", "runtime/python.exe")}
    if not required.issubset(seen):
        raise ValueError(release_text("install_archive_missing"))


def run(args: list[str], *, cwd: Path) -> None:
    subprocess.run(args, cwd=cwd, shell=False, check=True, timeout=900)


def detached_options(cwd: Path, *, hidden: bool = False) -> dict:
    window = "CREATE_NO_WINDOW" if hidden else "DETACHED_PROCESS"
    flags = getattr(subprocess, window, 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    return dict(cwd=cwd, creationflags=flags, close_fds=True,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def remove_created(path: Path, root: Path) -> None:
    resolved = path.resolve()
    if (resolved == root or not resolved.is_relative_to(root) or path.name.casefold() == "records"
            or path.is_symlink() or path.is_junction()):
        raise ValueError(release_text("install_remove_outside"))
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink()


def move_entry(source: Path, target: Path) -> None:
    deadline = time.monotonic() + 1.0
    while True:
        if target.exists():
            raise FileExistsError(release_text("install_existing_preserved", target=target))
        try:
            source.rename(target)
            return
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.01)


@contextmanager
def install_lock(target: Path):
    lock = target / ".install.lock"
    if lock.is_symlink() or lock.is_junction() or (target / JOURNAL).is_symlink():
        raise ValueError(release_text("install_lock_link"))
    with lock.open("a+b") as stream:
        if stream.tell() == 0:
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        try:
            if sys.platform == "win32":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise ValueError(release_text("install_busy")) from error
        try:
            yield
        finally:
            stream.seek(0)
            if sys.platform == "win32":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def message_box(text: str, title: str, flags: int, console: str | None = None) -> int:
    if sys.platform != "win32":
        print(text if console is None else console, file=sys.stderr)
        return 0
    import ctypes

    return ctypes.windll.user32.MessageBoxW(None, text, title, flags | MB_SETFOREGROUND | MB_TOPMOST)


def save_journal(target: Path, value: dict) -> None:
    with tempfile.NamedTemporaryFile(mode="w", dir=target, prefix=".install-", suffix=".json",
                                     encoding="utf-8", errors="replace", delete=False) as stream:
        temporary = Path(stream.name)
        json.dump(value, stream)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        os.replace(temporary, target / JOURNAL)
    finally:
        temporary.unlink(missing_ok=True)


def check_previous(target: Path) -> Path:
    previous = target / ".previous"
    if previous.exists():
        if previous.is_symlink() or previous.is_junction() or not previous.is_dir():
            raise ValueError(release_text("install_backup_shape"))
        if any(path.name not in MANAGED_ENTRIES or path.is_symlink() or path.is_junction()
               for path in previous.iterdir()):
            raise ValueError(release_text("install_backup_unknown"))
    return previous


def recover_install(target: Path) -> None:
    path = target / JOURNAL
    if not path.exists():
        return
    value = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    if (not isinstance(value, dict) or value.get("phase") not in ("replacing", "committed")
            or any(not isinstance(value.get(key), list)
                   or any(not isinstance(name, str) or name not in MANAGED_ENTRIES for name in value[key])
                   or len(value[key]) != len(set(value[key])) for key in ("old", "new"))):
        raise ValueError(release_text("install_recovery_shape"))
    previous = check_previous(target)
    if value["phase"] == "replacing":
        for name in sorted(set(value["old"]) | set(value["new"])):
            backup, current = previous / name, target / name
            if backup.exists():
                if current.exists():
                    remove_created(current, target)
                move_entry(backup, current)
            elif name not in value["old"] and current.exists():
                remove_created(current, target)
    path.unlink()


def replace_product(staged: Path, target: Path, tag: str) -> None:
    previous = check_previous(target)
    old = sorted(path.name for path in target.iterdir() if path.name in MANAGED_ENTRIES)
    if any((target / name).is_symlink() or (target / name).is_junction() for name in old):
        raise ValueError(release_text("install_product_file_link"))
    (staged / ".adesk-installed").write_text(tag, encoding="utf-8", errors="replace")
    new = sorted(path.name for path in staged.iterdir())
    if previous.exists():
        remove_created(previous, target)
    previous.mkdir()
    journal = dict(phase="replacing", old=old, new=new)
    save_journal(target, journal)
    try:
        for name in old:
            move_entry(target / name, previous / name)
        for name in new:
            move_entry(staged / name, target / name)
        journal["phase"] = "committed"
        save_journal(target, journal)
        (target / JOURNAL).unlink()
    except Exception:
        recover_install(target)
        raise


def install_release(source: Path, root: Path, *, expected_tag: str | None = None) -> Path:
    root = Path(root).resolve()
    with zipfile.ZipFile(source) as archive:
        release = read_release(archive)
        tag = release["tag"]
        if expected_tag is not None and tag != expected_tag:
            raise ValueError(release_text("install_server_tag_mismatch"))
        validate_members(archive, tag)
        target = root / "adesk"
        if target.is_symlink() or target.is_junction():
            raise ValueError(release_text("install_target_link"))
        root.mkdir(parents=True, exist_ok=True)
        target.mkdir(exist_ok=True)
        with install_lock(target):
            recover_install(target)
            marker = target / ".adesk-installed"
            if marker.is_file() and marker.read_text(encoding="utf-8", errors="replace") == tag:
                print(release_text("install_current"))
                return target / "ADesk.exe"
            with tempfile.TemporaryDirectory(prefix=".install-", dir=root) as temporary:
                archive.extractall(temporary)
                staged = Path(temporary) / "adesk"
                run([str(staged / "runtime/python.exe"), "-I", "-B", "-c", "import sys; from pathlib import Path; "
                     "sys.path.insert(0, str(Path.cwd().parent)); import adesk.src.app"], cwd=staged)
                replace_product(staged, target, tag)
    return target / "ADesk.exe"


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", type=Path, required=True)
    parser.add_argument("--root", type=Path)
    args = parser.parse_args(argv)
    try:
        root = args.root
        if root is None:
            product = Path(__file__).resolve().parents[1]
            if product.name == "adesk" and (product / "release.json").is_file():
                root = product.parent
            elif not os.environ.get("LOCALAPPDATA"):
                raise ValueError(release_text("install_root_required"))
            else:
                root = Path(os.environ["LOCALAPPDATA"]) / "ADesk-install"
    except ValueError as error:
        print(release_text("install_failed", error=error), file=sys.stderr)
        return 1
    with release_language(root / "adesk" / "records"):
        return _install_from_args(args.zip, root)


def _install_from_args(source, root):
    try:
        check_environment()
        launcher = install_release(source, root)
        print(release_text("install_launcher_path", launcher=launcher))
    except (OSError, ValueError, ImportError, subprocess.SubprocessError, zipfile.BadZipFile) as error:
        print(release_text("install_failed", error=error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
