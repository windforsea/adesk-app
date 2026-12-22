from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

from ..texts import server_text
from . import cli_paths


def agy_root() -> Path:
    return Path.home() / ".gemini" / "antigravity-cli"


def _valid_id(conversation_id) -> bool:
    return (isinstance(conversation_id, str) and not conversation_id.startswith("-")
            and re.fullmatch(r"[0-9A-Za-z_-]{8,128}", conversation_id) is not None)


def conversation_exists(conversation_id, root=None) -> bool:
    if not _valid_id(conversation_id):
        return False
    try:
        base = Path(root) if root is not None else agy_root()
        path = base / "conversations" / f"{conversation_id}.db"
        return path.resolve().is_relative_to(base.resolve()) and path.is_file()
    except OSError:
        return False


def _saved_ids(folder):
    return {path.stem for path in folder.iterdir() if path.suffix == ".db"}


def _remove_brain(base, conversation_id):
    brain = base / "brain" / conversation_id
    if not brain.resolve().is_relative_to(base):
        return server_text(None, "cli_session_cleanup_outside_folder")
    if brain.is_symlink():
        brain.unlink()
    elif brain.is_dir():
        shutil.rmtree(brain)
    return None


def delete_conversation(conversation_id, root=None) -> str | None:
    if not _valid_id(conversation_id):
        return server_text(None, "cli_session_cleanup_id_invalid")
    try:
        base = (Path(root) if root is not None else agy_root()).resolve()
        database = base / "conversations" / f"{conversation_id}.db"
        brain = base / "brain" / conversation_id
        if not database.resolve().is_relative_to(base) or not brain.resolve().is_relative_to(base):
            return server_text(None, "cli_session_cleanup_outside_folder")
        executable = cli_paths.find_cli_executable("agy")
        if not executable:
            return server_text(None, "cli_executable_missing", name="Antigravity")
        saved = _saved_ids(database.parent) if database.parent.is_dir() else set()
        env = cli_paths.cli_environment("Antigravity")
        env["USERPROFILE"] = env["HOME"] = str(base.parent.parent)
        result = subprocess.run(
            [executable, "conversations", "clean", "--yes", conversation_id],
            env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=30,
            encoding="utf-8", errors="replace",
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
        missing = f'conversation "{conversation_id}" not found'
        if result.returncode and not (result.returncode == 1 and result.stderr.strip() in (missing, f"Error: {missing}")):
            return server_text(None, "cli_agy_cleanup_exit", code=result.returncode)
        if database.exists():
            return server_text(None, "cli_session_cleanup_left")
        removed = saved - _saved_ids(database.parent) if saved else set()
        warnings = [_remove_brain(base, item) for item in (conversation_id, *(removed - {conversation_id}))]
        return next(filter(None, warnings), None)
    except subprocess.TimeoutExpired:
        return server_text(None, "cli_agy_cleanup_timeout")
    except (OSError, ValueError, RuntimeError) as err:
        return server_text(None, "cli_session_cleanup_failed", detail=err)
