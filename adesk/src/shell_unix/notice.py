from __future__ import annotations

import html
import logging
import shutil
import subprocess
import sys
import threading

from ..shell.app_window import APP_NAME

logger = logging.getLogger(__name__)

NOTICE_SECONDS = 10
MAC_SCRIPT = (
    "on run argv",
    "display notification (item 2 of argv) with title (item 1 of argv)",
    "end run",
)


def notice_command(title, body):
    title, body = title or APP_NAME, body or " "
    if sys.platform == "darwin":
        lines = [part for line in MAC_SCRIPT for part in ("-e", line)]
        return ["osascript", *lines, "--", title, body]
    return ["notify-send", f"--app-name={APP_NAME}", "--", title, html.escape(body, quote=False)]


def _deliver(command):
    try:
        done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=NOTICE_SECONDS)
        if done.returncode:
            logger.warning("Failed to show notification: %s", done.stderr.decode("utf-8", errors="replace").strip())
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("Failed to show notification: %s", exc)


class SystemNotice:
    def show(self, title, body, on_click=None):
        command = notice_command(title, body)
        if shutil.which(command[0]) is None:
            logger.warning("Notification program is missing: %s", command[0])
            return False
        threading.Thread(target=_deliver, args=(command,), daemon=True, name="system-notice").start()
        return True

    def close(self):
        pass
