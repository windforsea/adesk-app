import json
from pathlib import Path
import re
import shutil

from .. import fileio


NAME = "chat.meta.jsonl"
COMPACT_LINE_RATIO = 1.5
ARCHIVE_NAME_PATTERN = r"chat\.([0-9]{3,})\.md"


def numbered_archives(folder):
    return ((int(match[1]), path.name) for path in Path(folder).glob("chat.*.md")
            if (match := re.fullmatch(ARCHIVE_NAME_PATTERN, path.name)) and path.is_file())


def archive_names(folder):
    return [name for _, name in sorted(numbered_archives(folder))]


def meta_path(folder, chat_name=None):
    name = NAME if chat_name is None else Path(chat_name).with_suffix(".meta.jsonl")
    return Path(folder) / name


def entry_line(entry):
    return json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n"


def append(path, entry):
    fileio.append_line(path, entry_line(entry))


def _read_text(path):
    try:
        return Path(path).read_bytes().decode("utf-8", errors="replace")
    except FileNotFoundError:
        return None


def _valid_entry(entry):
    return isinstance(entry, dict) and isinstance(entry.get("id"), str) and isinstance(entry.get("message"), dict)


def read(path):
    entries = {}
    text = _read_text(path)
    if text is None:
        return entries
    for line in text.split("\n"):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if _valid_entry(entry):
            entries[(entry["id"], entry.get("transaction"))] = entry
    return entries


def needs_compact(path, message_count):
    text = _read_text(path)
    if text is None:
        return False
    lines = sum(1 for line in text.split("\n") if line.strip())
    return lines > message_count and lines >= message_count * COMPACT_LINE_RATIO


def compact(path, active_keys, committed_txs, *, backup_path=None):
    path = Path(path)
    text = _read_text(path)
    if text is None:
        return False
    raw_lines = [line for line in text.split("\n") if line.strip()]
    active_count = len(active_keys)
    if not raw_lines or len(raw_lines) <= active_count or len(raw_lines) < active_count * COMPACT_LINE_RATIO:
        return False
    kept = {}
    for line in raw_lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not _valid_entry(entry):
            continue
        tx = entry.get("transaction")
        key = (entry["id"], tx)
        is_committed = tx is None or tx in committed_txs
        if is_committed and key not in active_keys:
            continue
        kept.pop(key, None)
        kept[key] = entry
    if any(key in active_keys and key not in kept for key in read(path)):
        return False
    if len(kept) >= len(raw_lines):
        return False
    if backup_path is not None:
        target = Path(backup_path() if callable(backup_path) else backup_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
    fileio.atomic_text(path, "".join(entry_line(entry) for entry in kept.values()))
    return True
