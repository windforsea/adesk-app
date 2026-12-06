from __future__ import annotations

import os
import re
from pathlib import Path

from .. import fileio
from ..texts import server_text


def _plan_directory(root, proposal_id, settings) -> Path:
    if not isinstance(proposal_id, str) or not re.fullmatch(r"[0-9a-f]{32}", proposal_id):
        raise ValueError(server_text(settings, "task_temp_id_invalid"))
    return fileio.resolve_in_root(
        root,
        Path("adk") / "chat" / "runtime" / "plans" / proposal_id,
        link_error=server_text(settings, "task_temp_path_link"),
        outside_error=server_text(settings, "task_temp_path_outside"),
    )


def _inner_temporary(folder, settings) -> Path:
    path = folder / "temporary"
    if fileio.is_link(path):
        raise ValueError(server_text(settings, "task_temp_directory_link"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def make_temporary(root, proposal_id, *, settings=None) -> Path:
    folder = _plan_directory(root, proposal_id, settings)
    path = _inner_temporary(folder, settings)
    os.utime(folder, None)
    return path


def make_request_temporary(root, run_dir, *, settings=None) -> Path:
    folder = fileio.resolve_in_root(
        root,
        run_dir,
        link_error=server_text(settings, "task_temp_path_link"),
        outside_error=server_text(settings, "task_temp_path_outside"),
    )
    return _inner_temporary(folder, settings)
