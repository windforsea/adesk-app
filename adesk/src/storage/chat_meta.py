import json
from pathlib import Path

from .. import fileio


NAME = "chat.meta.jsonl"


def meta_path(folder, chat_name=None):
    name = NAME if chat_name is None else Path(chat_name).with_suffix(".meta.jsonl")
    return Path(folder) / name


def entry_line(entry):
    return json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n"


def append(path, entry):
    fileio.append_line(path, entry_line(entry))


def read(path):
    try:
        text = Path(path).read_bytes().decode("utf-8", errors="replace")
    except FileNotFoundError:
        return {}
    entries = {}
    for line in text.split("\n"):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and isinstance(entry.get("id"), str) and isinstance(entry.get("message"), dict):
            entries[(entry["id"], entry.get("transaction"))] = entry
    return entries
