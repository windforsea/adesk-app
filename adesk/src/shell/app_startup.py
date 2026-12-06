from __future__ import annotations

import ctypes
import faulthandler
import os
from pathlib import Path
import sys
import tempfile
import time
import traceback

STARTUP_FAILURE_EXIT_CODE = 70
MB_ICONERROR = 0x10
MB_ICONWARNING = 0x30
MB_ICONINFORMATION = 0x40
MB_SETFOREGROUND = 0x10000
MB_TOPMOST = 0x40000


def argv_data_dir(argv):
    for index, value in enumerate(argv):
        if value == "--data-dir" and index + 1 < len(argv):
            return Path(argv[index + 1])
        if value.startswith("--data-dir="):
            return Path(value.split("=", 1)[1])
    return None


def default_data_dir():
    return Path(__file__).resolve().parents[2] / "records"


class StartupLog:

    def __init__(self):
        self.file = None

    def open(self, directory):
        try:
            directory = Path(directory)
            directory.mkdir(parents=True, exist_ok=True)
            self.file = (directory / "startup.log").open("w", encoding="utf-8", errors="replace")
            faulthandler.enable(file=self.file)
        except (OSError, ValueError, RuntimeError):
            if self.file is not None:
                self.file.close()
            self.file = None

    def step(self, name):
        if self.file is None:
            return
        try:
            self.file.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} pid={os.getpid()} {name}\n")
            self.file.flush()
        except (OSError, ValueError):
            pass

    def failure(self, exc):
        lines = str(exc).splitlines()
        self.step(f"실패 {type(exc).__name__}: {lines[0] if lines else ''}")


def show_message_box(title, text, icon, native_api=ctypes):
    native_api.windll.user32.MessageBoxW(None, text, title, icon | MB_SETFOREGROUND | MB_TOPMOST)


def show_startup_error(text, native_api):
    if sys.platform == "win32":
        show_message_box("ADesk", text, MB_ICONERROR, native_api)
    else:
        print(text, file=sys.stderr)


def report_startup_failure(exc, data_dir, *, log, get_data_dir, show_error) -> Path:
    log.failure(exc)
    details = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    directory = default_data_dir()
    try:
        directory = Path(data_dir) if data_dir is not None else get_data_dir()
        directory.mkdir(parents=True, exist_ok=True)
        log_path = directory / "startup_error.log"
        log_path.write_text(details, encoding="utf-8", errors="replace")
    except OSError:
        log_path = Path(tempfile.gettempdir()) / "startup_error.log"
        log_path.write_text(details, encoding="utf-8", errors="replace")
    cause = str(exc).splitlines()[0] if str(exc).splitlines() else type(exc).__name__
    try:
        from ..texts.release_messages import release_language, release_text
        with release_language(directory):
            message = release_text("startup_failure", cause=cause, log_path=log_path)
    except (ImportError, KeyError):
        message = f"{cause}\n\n{log_path}"
    show_error(message)
    return log_path
