from __future__ import annotations

import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata

if __package__:
    from . import install_release as installer
    from ..src.texts.release_messages import release_language, release_text
    from ..src import app_update as local
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.path.append(str(Path(__file__).resolve().parents[1] / "src"))
    import install_release as installer
    from release_messages import release_language, release_text
    import app_update as local

HELPERS = (
    ("scripts", "update_release.py"), ("scripts", "install_release.py"), ("src", "app_update.py"),
    ("src/texts", "release_messages.py"), ("src/storage", "ui_locale.py"),
)
SHCNE_UPDATEITEM, SHCNE_ASSOCCHANGED = 0x00002000, 0x08000000
SHCNF_IDLIST, SHCNF_PATHW = 0x0000, 0x0005
MB_ICONERROR, MB_ICONINFORMATION, MB_SETFOREGROUND, MB_TOPMOST = 0x10, 0x40, 0x10000, 0x40000
WM_CLOSE = 0x0010
NOTES_MAX_ITEMS, NOTES_MAX_LENGTH = 20, 200


def check_worker_python(product: Path) -> None:
    if Path(sys.executable).resolve().is_relative_to(Path(product).resolve()):
        raise ValueError(release_text("update_python_inside"))


def restart_app(product: Path) -> None:
    launcher = product / "ADesk.exe"
    if not launcher.is_file():
        raise FileNotFoundError(release_text("update_launcher_missing", launcher=launcher))
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen([str(launcher)], cwd=product, creationflags=flags, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def refresh_shell_icons(product: Path) -> None:
    if sys.platform == "win32":
        import ctypes
        shell = ctypes.windll.shell32
        shell.SHChangeNotify(SHCNE_UPDATEITEM, SHCNF_PATHW, str(product / "ADesk.exe"), None)
        shell.SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, None, None)


def alert(text: str) -> None:
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, release_text("update_failure_title"), MB_ICONERROR | MB_SETFOREGROUND | MB_TOPMOST)
    else:
        print(release_text("update_failure_text", text=text), file=sys.stderr)


def read_notes(path: Path) -> list[str]:
    try:
        if not path.is_file() or path.is_symlink():
            return []
        with path.open("r", encoding="utf-8", errors="replace") as stream:
            text = stream.read(65536)
    except OSError:
        return []
    items = []
    for line in text.splitlines():
        cleaned = "".join(
            ch for ch in line
            if ord(ch) >= 32 and ord(ch) != 127 and unicodedata.category(ch) not in ("Cc", "Zl", "Zp")
        ).strip()
        if cleaned:
            items.append(cleaned[:NOTES_MAX_LENGTH])
            if len(items) >= NOTES_MAX_ITEMS:
                break
    return items


def format_notes_text(version: str, notes: list[str]) -> str:
    header = release_text("update_notes_header", version=version)
    body = "\n".join(f"• {item}" for item in notes)
    return f"{header}\n\n{body}"


class _NotesWindow:

    def __init__(self, text: str):
        self.text = text
        self.title = release_text("update_notes_title")
        self.ready = threading.Event()
        self.thread_id: int | None = None
        self.thread = threading.Thread(target=self._run, name="adesk-update-notes", daemon=True)

    def start(self) -> None:
        self.thread.start()
        self.ready.wait(timeout=1.0)

    def _run(self) -> None:
        try:
            import ctypes
            try:
                self.thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
            except Exception:
                self.thread_id = self.thread.native_id
            finally:
                self.ready.set()
            ctypes.windll.user32.MessageBoxW(
                None,
                self.text,
                self.title,
                MB_ICONINFORMATION | MB_SETFOREGROUND | MB_TOPMOST,
            )
        except Exception:
            self.ready.set()

    def close(self) -> None:
        try:
            import ctypes
            from ctypes import wintypes
            self.ready.wait(timeout=1.0)
            thread_id = self.thread_id
            if not thread_id or not self.thread.is_alive():
                return
            user32 = ctypes.windll.user32
            callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            for _ in range(25):
                if not self.thread.is_alive():
                    return
                handles = []

                def visit(hwnd, _lparam):
                    handles.append(hwnd)
                    return True

                user32.EnumThreadWindows(thread_id, callback_type(visit), 0)
                if handles:
                    for hwnd in handles:
                        user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
                    break
                time.sleep(0.02)
            self.thread.join(timeout=2.0)
        except Exception:
            pass

    def wait(self) -> None:
        try:
            self.thread.join()
        except Exception:
            pass


def open_notes_window(version: str, notes: list[str]) -> _NotesWindow | None:
    if sys.platform != "win32" or not notes:
        return None
    try:
        import ctypes
        if getattr(ctypes, "windll", None) is None:
            return None
        window = _NotesWindow(format_notes_text(version, notes))
        window.start()
        return window
    except Exception:
        return None


def write_result(product: Path, status: str, version: str, previous: str | None, error: str) -> None:
    local.runtime_directory(product)
    local.write_json(local.update_result_path(product), dict(
        status=status, version=version, previous=previous, error=error,
        finished_at=datetime.now(timezone.utc).isoformat()))


def run_worker(product: Path, source: Path, version: str) -> int:
    with release_language(product / "records"):
        return _run_worker(product, source, version)


def _run_worker(product: Path, source: Path, version: str) -> int:
    marker = product / ".adesk-installed"
    previous = marker.read_text(encoding="utf-8", errors="replace").strip() if marker.is_file() else None
    directory = local.runtime_directory(product)
    notes_window = None
    with local.lock_file(directory / "update.lock"):
        notes_path = directory / "notes.txt"
        notes = read_notes(notes_path)
        closed = False
        error = ""
        try:
            local.verify_archive(source, version)
            if notes:
                notes_window = open_notes_window(version, notes)
            with local.lock_file(directory / "transition.lock"), local.stopped_app(directory):
                closed = True
                installer.install_release(source, product.parent, expected_tag=version)
        except Exception as problem:
            error = release_text("update_worker_failed", problem=problem)
            if notes_window is not None:
                notes_window.close()
        if not error:
            try:
                local.ensure_updater(product)
            except Exception:
                pass
            try:
                refresh_shell_icons(product)
            except Exception:
                pass
        try:
            write_result(product, "failure" if error else "success", version, previous, error)
        except (OSError, ValueError):
            pass
        try:
            source.unlink(missing_ok=True)
        except OSError:
            pass
        try:
            notes_path.unlink(missing_ok=True)
        except OSError:
            pass
    if closed:
        try:
            restart_app(product)
        except (OSError, subprocess.SubprocessError) as problem:
            if notes_window is not None:
                notes_window.close()
            alert(release_text("update_restart_failed", status=error or release_text("update_completed"), problem=problem))
            return 1
    if notes_window is not None and not error:
        notes_window.wait()
    return 1 if error else 0


def bootstrap(product: Path, source: Path, version: str) -> int:
    previous = Path.cwd()
    with tempfile.TemporaryDirectory(prefix="adesk-update-") as temporary:
        workspace = Path(temporary)
        for folder, name in HELPERS:
            shutil.copyfile(product / folder / name, workspace / name)
        try:
            os.chdir(workspace)
            return subprocess.run([sys.executable, "-I", "-B", str(workspace / "update_release.py"), "--worker",
                                   "--product", str(product), "--zip", str(source), "--version", version],
                                  cwd=workspace, check=False,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode
        finally:
            os.chdir(previous)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=release_text("update_description"))
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--bootstrap", action="store_true")
    mode.add_argument("--worker", action="store_true")
    parser.add_argument("--product", type=Path, required=True)
    parser.add_argument("--zip", type=Path, required=True)
    parser.add_argument("--version", required=True)
    args = parser.parse_args(argv)
    product, source = args.product.resolve(), args.zip.resolve()
    try:
        check_worker_python(product)
        if args.bootstrap:
            return bootstrap(product, source, args.version)
        return run_worker(product, source, args.version)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        with release_language(product / "records"):
            print(release_text("update_failure_exit", error=error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
