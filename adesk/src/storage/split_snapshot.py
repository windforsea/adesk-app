import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from .. import fileio
from . import chat_meta, room_state_files
from .runtime_retention import SPLIT_PROGRESS, backup_dir, new_backup_folder


_ROOM_FILES = ("chat.md", chat_meta.NAME, "state.json", "setting.json")
_ARCHIVE_FILE = re.compile(r"chat\.[0-9]{3,}\.(?:md|meta\.jsonl|state\.json)")


def backup_project(path, version):
    source = fileio.resolve_in_root(path.parent, path.absolute())
    backup = new_backup_folder(path.parent, version)
    shutil.copyfile(source, backup / path.name)
    return backup


def _room_files(folder):
    yield from (folder / name for name in _ROOM_FILES)
    yield from (path for path in folder.iterdir() if _ARCHIVE_FILE.fullmatch(path.name))


def backup_room(backup, folder, *, names=None):
    target = backup / folder.name
    target.mkdir()
    paths = _room_files(folder) if names is None else (folder / name for name in names)
    for path in paths:
        source = fileio.resolve_in_root(folder, path)
        if source.is_file():
            shutil.copyfile(source, target / source.name)


def _progress_path(path):
    return backup_dir(path.parent) / SPLIT_PROGRESS


def has_pending(path):
    marker = _progress_path(path)
    return marker.is_file() or fileio.is_link(marker)


def record_progress(path, backup, room_ids):
    marker = fileio.resolve_in_root(path.parent, _progress_path(path))
    fileio.atomic_json(marker, dict(backup=backup.name, room_ids=room_ids))


def finish(path):
    fileio.resolve_in_root(path.parent, _progress_path(path)).unlink()


def restore_pending(path, *, mark_damaged=False):
    if not has_pending(path):
        return False
    marker = fileio.resolve_in_root(path.parent, _progress_path(path))
    progress = fileio.load_json(marker)
    name = progress.get("backup") if isinstance(progress, dict) else None
    room_ids = progress.get("room_ids") if isinstance(progress, dict) else None
    if (not isinstance(name, str) or not name.startswith("v") or Path(name).name != name
            or not isinstance(room_ids, list) or not room_ids
            or any(not isinstance(room_id, str) for room_id in room_ids)):
        raise ValueError(SPLIT_PROGRESS)
    backup = fileio.resolve_in_root(marker.parent, name)
    restore(path, backup, room_ids, mark_damaged=mark_damaged)
    finish(path)
    return True


def _restore_file(source, target, temporary):
    staged = temporary / target.name
    shutil.copyfile(source, staged)
    fileio.replace_file(staged, target)


def restore(path, backup, room_ids, *, mark_damaged=True):
    with TemporaryDirectory(prefix=".split-restore-", dir=path.parent) as directory:
        temporary = Path(directory)
        for room_id in room_ids:
            folder = room_state_files.room_dir(path.parent, room_id)
            saved = fileio.resolve_in_root(backup, room_id)
            for original in saved.iterdir():
                source = fileio.resolve_in_root(saved, original)
                target = fileio.resolve_in_root(folder, original.name)
                _restore_file(source, target, temporary)
            for current in _room_files(folder):
                target = fileio.resolve_in_root(folder, current)
                if not (saved / current.name).is_file() and target.is_file():
                    target.unlink()
        _restore_file(fileio.resolve_in_root(backup, path.name),
                      fileio.resolve_in_root(path.parent, path), temporary)
    room_state_files.clear_revision_marker(path.parent)
    if mark_damaged:
        for room_id in room_ids:
            setting = room_state_files.room_dir(path.parent, room_id) / "setting.json"
            values = fileio.load_json(setting)
            values["split_damaged"] = True
            fileio.atomic_json(setting, values)
