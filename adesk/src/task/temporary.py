from __future__ import annotations

import os
from pathlib import Path

from .. import fileio
from ..storage import runtime_paths
from ..texts import server_text


def _link_error(settings):
    return server_text(settings, "task_temp_path_link")


def _outside_error(settings):
    return server_text(settings, "task_temp_path_outside")


def _inner_temporary(folder, settings) -> Path:
    path = folder / "temporary"
    if fileio.is_link(path):
        raise ValueError(server_text(settings, "task_temp_directory_link"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def _new_temporary(root, rel_path, settings) -> Path:
    path = fileio.resolve_in_root(
        root,
        rel_path,
        link_error=_link_error(settings),
        outside_error=_outside_error(settings),
    )
    if fileio.is_link(path):
        raise ValueError(server_text(settings, "task_temp_directory_link"))
    path.mkdir(parents=True, exist_ok=True)
    os.utime(path, None)
    return path


def make_temporary(root, proposal_id, *, settings=None) -> Path:
    if not runtime_paths.is_full_id(proposal_id):
        raise ValueError(server_text(settings, "task_temp_id_invalid"))
    legacy_folder = fileio.resolve_in_root(
        root,
        runtime_paths.legacy_plan_dir_rel(proposal_id),
        link_error=_link_error(settings),
        outside_error=_outside_error(settings),
    )
    if os.path.lexists(legacy_folder / "temporary"):
        path = _inner_temporary(legacy_folder, settings)
        os.utime(legacy_folder, None)
        return path
    return _new_temporary(root, runtime_paths.plan_temp_rel(proposal_id), settings)


def make_request_temporary(root, run_dir, *, settings=None) -> Path:
    folder = fileio.resolve_in_root(
        root,
        run_dir,
        link_error=_link_error(settings),
        outside_error=_outside_error(settings),
    )
    if not runtime_paths.is_hex_id(folder.name):
        raise ValueError(server_text(settings, "task_temp_id_invalid"))
    if os.path.lexists(folder / "temporary"):
        return _inner_temporary(folder, settings)
    return _new_temporary(root, runtime_paths.request_temp_rel(folder.name), settings)
