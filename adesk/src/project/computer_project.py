from __future__ import annotations

from pathlib import Path

from ..storage.store_settings import normalize_project_root


def computer_project_root(data_dir: str | Path) -> str:
    return normalize_project_root(Path(data_dir) / "computer")


def is_computer_project(project_root: str | Path, data_dir: str | Path) -> bool:
    return bool(project_root) and normalize_project_root(project_root) == computer_project_root(data_dir)
