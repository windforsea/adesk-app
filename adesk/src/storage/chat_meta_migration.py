import json
import shutil

from . import chat_meta, chat_storage, room_state_files, state_migration
from .. import fileio


FAILURES = (OSError, ValueError, UnicodeError)


def _read(path):
    return path.read_bytes().decode("utf-8")


def _inline(text):
    return [record for record in chat_storage.scan_records(text)["records"]
            if record["end"] and "message" in record["metadata"]]


def pending(base, rooms):
    folders = []
    for rid in rooms:
        try:
            folder = room_state_files.room_dir(base, rid)
            if _inline(_read(folder / "chat.md")):
                folders.append(folder)
        except FAILURES:
            continue
    return folders


def backup(path, folders, version):
    target = state_migration.backup_folder(path, version)
    for folder in folders:
        (target / folder.name).mkdir()
        for name in ("chat.md", chat_meta.NAME):
            if (folder / name).is_file():
                shutil.copyfile(folder / name, target / folder.name / name)
    return target


def prepare(path, rooms, version):
    try:
        folders = pending(path.parent, rooms)
        if folders:
            backup(path, folders, version)
        return folders
    except FAILURES:
        return []


def _line(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def convert(folder):
    path = folder / "chat.md"
    text = _read(path)
    records = _inline(text)
    if not records:
        return False
    meta = chat_meta.meta_path(folder)
    entries = chat_meta.read(meta)
    parts, cursor = [], 0
    for record in records:
        metadata = record["metadata"]
        hidden = {key: metadata[key] for key in ("order", "transaction") if key in metadata}
        entry = dict(id=record["id"], **({"transaction": metadata["transaction"]} if "transaction" in metadata else {}))
        entry.update({key: value for key, value in metadata.items() if key not in ("order", "transaction")})
        entries[(entry["id"], entry.get("transaction"))] = entry
        start, stop = record["hidden"]
        parts += [text[cursor:start], chat_storage.HIDDEN + _line(hidden).replace("-->", "\\u002d\\u002d>") + " -->"]
        cursor = stop
    parts.append(text[cursor:])
    fileio.atomic_text(meta, "".join(_line(entry) + "\n" for entry in entries.values()))
    fileio.atomic_text(path, "".join(parts))
    return True


def convert_all(folders):
    converted = []
    for folder in folders:
        try:
            if convert(folder):
                converted.append(folder)
        except FAILURES:
            continue
    return converted
