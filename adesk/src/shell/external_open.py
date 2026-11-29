from __future__ import annotations

from ..texts import server_text
import os
import re
import subprocess
import sys
import webbrowser
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import urlparse

from ..fileio import resolve_in_root

MAX_URL_CHARS = 2048
MAX_PATH_CHARS = 1024
_URL_FORBIDDEN = re.compile(r"[\x00-\x20\x7f]")


def open_url(url: Any) -> Dict[str, Any]:
    if not isinstance(url, str) or not url or len(url) > MAX_URL_CHARS or _URL_FORBIDDEN.search(url):
        raise ValueError(server_text(None, "shell_url_unopenable"))
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError(server_text(None, "shell_url_scheme"))
    if not webbrowser.open(url):
        raise RuntimeError(server_text(None, "shell_browser_failed"))
    return {"ok": True}


def resolve_in_project(raw: Any, project_root: Optional[str]) -> Path:
    if not isinstance(raw, str) or not raw.strip() or len(raw) > MAX_PATH_CHARS or "\x00" in raw:
        raise ValueError(server_text(None, "shell_path_unopenable"))
    if not project_root:
        raise ValueError(server_text(None, "shell_project_required"))
    target = resolve_in_root(
        project_root,
        raw.strip(),
        link_error=server_text(None, "shell_path_link"),
        outside_error=server_text(None, "shell_path_outside_project"),
    )
    if not target.exists():
        raise FileNotFoundError(server_text(None, "shell_path_missing", path=raw.strip()))
    return target


def reveal_path(raw: Any, project_root: Optional[str]) -> Dict[str, Any]:
    if sys.platform != "win32":
        raise RuntimeError(server_text(None, "shell_reveal_windows_only"))
    target = resolve_in_project(raw, project_root)
    if target.is_dir():
        os.startfile(str(target))
    else:
        subprocess.Popen(["explorer", "/select," + str(target)])
    return {"ok": True, "path": str(target), "kind": "dir" if target.is_dir() else "file"}
