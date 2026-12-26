from __future__ import annotations

from ..shell.app_resources import resource_dir

PREFIX = "/viewer/"
_SCRIPT = "text/javascript; charset=utf-8"


def read(name):
    folder = resource_dir() / "vendor" / "pdfjs"
    for path in folder.rglob("*"):
        if path.is_file() and path.relative_to(folder).as_posix() == name:
            return path.read_bytes(), _SCRIPT if path.suffix == ".mjs" else "application/octet-stream"
    return None
