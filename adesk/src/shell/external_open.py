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

from ..fileio import is_link, resolve_in_root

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


_DEVICE_NAME = re.compile(r"^(con|prn|aux|nul|com[0-9\u00b9\u00b2\u00b3]|lpt[0-9\u00b9\u00b2\u00b3]|conin\$|conout\$)(\.|$)", re.I)
_DRIVE_RELATIVE = re.compile(r"^[A-Za-z]:(?!/)")


def _in_project(candidate: Path, project_root) -> bool:
    if not candidate.is_absolute():
        return True
    if not project_root:
        return False
    base = Path(project_root).absolute()
    return candidate.is_relative_to(base) or candidate.is_relative_to(base.resolve())


def checked_local_path(raw: Any, project_root: Optional[str | Path], *, link_error: Optional[str] = None) -> Path:
    if not isinstance(raw, str) or not raw.strip() or len(raw) > MAX_PATH_CHARS or "\x00" in raw:
        raise ValueError(server_text(None, "shell_path_unopenable"))
    text = raw.strip().replace("\\", "/")
    if text.startswith("//") or ":" in text[2:]:
        raise ValueError(server_text(None, "shell_path_unc"))
    if _DRIVE_RELATIVE.match(text):
        raise ValueError(server_text(None, "shell_path_drive_relative"))
    link_error = link_error or server_text(None, "shell_path_link")
    candidate = Path(text)
    if _in_project(candidate, project_root):
        if not project_root:
            raise ValueError(server_text(None, "shell_project_required"))
        return resolve_in_root(project_root, candidate, link_error=link_error,
                               outside_error=server_text(None, "shell_path_outside_project"))
    if ".." in candidate.parts:
        raise ValueError(server_text(None, "shell_path_unopenable"))
    if any(_DEVICE_NAME.match(part) for part in candidate.parts[1:]):
        raise ValueError(server_text(None, "shell_path_unc"))
    for part in (candidate, *candidate.parents):
        if is_link(part):
            raise ValueError(link_error)
    resolved = candidate.resolve()
    if str(resolved).replace("\\", "/").startswith("//"):
        raise ValueError(server_text(None, "shell_path_unc"))
    if os.path.normcase(str(resolved)) != os.path.normcase(str(candidate)):
        raise ValueError(link_error)
    return resolved


def reveal_path(raw: Any, project_root: Optional[str]) -> Dict[str, Any]:
    if sys.platform != "win32":
        raise RuntimeError(server_text(None, "shell_reveal_windows_only"))
    if not project_root:
        raise ValueError(server_text(None, "shell_project_required"))
    target = checked_local_path(raw, project_root)
    if not target.exists():
        raise FileNotFoundError(server_text(None, "shell_path_missing", path=raw.strip()))
    if target.is_dir():
        os.startfile(str(target))
    else:
        subprocess.Popen(["explorer", "/select," + str(target)])
    return {"ok": True, "path": str(target), "kind": "dir" if target.is_dir() else "file"}
