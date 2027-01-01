from __future__ import annotations

import os
from pathlib import Path
import stat

from ..texts import server_text

HIDDEN_ATTRIBUTES = getattr(stat, "FILE_ATTRIBUTE_HIDDEN", 0) | getattr(stat, "FILE_ATTRIBUTE_SYSTEM", 0)


def _listed(entry):
    if entry.name.startswith("."):
        return False
    try:
        if not entry.is_dir(follow_symlinks=False) or entry.is_junction():
            return False
        info = entry.stat(follow_symlinks=False)
    except OSError:
        return False
    return not getattr(info, "st_file_attributes", 0) & HIDDEN_ATTRIBUTES


def _row(path, name=None):
    return dict(name=name or str(path), path=str(path))


def _roots():
    drives = os.listdrives() if os.name == "nt" else ["/"]
    return [_row(drive) for drive in drives] + [_row(Path.home())]


def list_folders(path=""):
    if not path:
        return dict(ok=True, path="", parent=None, folders=_roots())
    if not isinstance(path, str) or not os.path.isabs(path):
        return dict(ok=False, error=server_text(None, "remote_folder_missing"))
    current = Path(os.path.normpath(path))
    try:
        with os.scandir(current) as entries:
            names = sorted((entry.name for entry in entries if _listed(entry)), key=str.casefold)
    except PermissionError:
        return dict(ok=False, error=server_text(None, "remote_folder_denied"))
    except (OSError, ValueError):
        return dict(ok=False, error=server_text(None, "remote_folder_missing"))
    parent = "" if current.parent == current else str(current.parent)
    return dict(ok=True, path=str(current), parent=parent,
                folders=[_row(current / name, name) for name in names])
