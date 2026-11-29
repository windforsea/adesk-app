from __future__ import annotations

import json
from pathlib import Path

from . import agy_conversations

BLOCK_BYTES = 64 * 1024
MAX_SCAN_BYTES = 16 * 1024 * 1024
TOKEN_FIELDS = (("input_tokens", "inputTokens"), ("cache_read_tokens", "cachedReadTokens"),
                ("output_tokens", "outputTokens"))


def _transcript_path(session_id, root):
    if not agy_conversations._valid_id(session_id):
        return None
    base = (Path(root) if root is not None else agy_conversations.agy_root()).resolve()
    brain = base / "brain"
    path = brain / session_id / ".system_generated" / "logs" / "transcript.jsonl"
    return path if path.resolve().is_relative_to(brain.resolve()) else None


def _lines_from_end(stream, size):
    position = size
    carry = b""
    scanned = 0
    while position > 0 and scanned < MAX_SCAN_BYTES:
        step = min(BLOCK_BYTES, position)
        position -= step
        scanned += step
        stream.seek(position)
        parts = (stream.read(step) + carry).split(b"\n")
        carry = parts[0]
        yield from reversed(parts[1:])
    if position == 0:
        yield carry


def _call_usage(row):
    values = {}
    for source, target in TOKEN_FIELDS:
        value = row.get(source)
        if type(value) is not int or value < 0:
            return None
        values[target] = value
    return values


def last_call_usage(session_id, root=None):
    try:
        path = _transcript_path(session_id, root)
        if path is None or not path.is_file():
            return None
        with path.open("rb") as stream:
            size = stream.seek(0, 2)
            first = True
            for line in _lines_from_end(stream, size):
                if first:
                    first = False
                    continue
                if not line.strip():
                    continue
                row = json.loads(line)
                if isinstance(row, dict) and row.get("type") == "PLANNER_RESPONSE":
                    return _call_usage(row)
    except (OSError, ValueError):
        return None
    return None
