from __future__ import annotations

import os
from pathlib import Path

from .. import fileio
from ..storage import runtime_paths
from ..texts import server_text


def _resolve_folder(root, rel_path, settings) -> Path:
    return fileio.resolve_in_root(
        root,
        rel_path,
        link_error=server_text(settings, "task_temp_path_link"),
        outside_error=server_text(settings, "task_temp_path_outside"),
    )


def _ensure_temp_dir(path, settings, *, touch=False) -> Path:
    if fileio.is_link(path):
        raise ValueError(server_text(settings, "task_temp_directory_link"))
    path.mkdir(parents=True, exist_ok=True)
    if touch:
        os.utime(path, None)
    return path


def make_temporary(root, proposal_id, *, settings=None) -> Path:
    if not runtime_paths.is_full_id(proposal_id):
        raise ValueError(server_text(settings, "task_temp_id_invalid"))
    legacy_folder = _resolve_folder(root, runtime_paths.legacy_plan_dir_rel(proposal_id), settings)
    if os.path.lexists(legacy_folder / "temporary"):
        path = _ensure_temp_dir(legacy_folder / "temporary", settings)
        os.utime(legacy_folder, None)
        return path
    target = _resolve_folder(root, runtime_paths.plan_temp_rel(proposal_id), settings)
    return _ensure_temp_dir(target, settings, touch=True)


def make_request_temporary(root, run_dir, *, settings=None) -> Path:
    folder = _resolve_folder(root, run_dir, settings)
    if not runtime_paths.is_hex_id(folder.name):
        raise ValueError(server_text(settings, "task_temp_id_invalid"))
    if os.path.lexists(folder / "temporary"):
        return _ensure_temp_dir(folder / "temporary", settings)
    target = _resolve_folder(root, runtime_paths.request_temp_rel(folder.name), settings)
    return _ensure_temp_dir(target, settings, touch=True)
