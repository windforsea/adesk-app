from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

SHORT_ID_LEN = 12
REQUEST_DIR = "r"
TEMP_DIR = "t"
PLAN_TEMP_DIR = "p"
PROGRAM_REQUESTS_DIR = "pr"
LEGACY_PLANS_DIR = "plans"

_FULL_ID = re.compile(r"[0-9a-f]{32}")
_SHORT_ID = re.compile(r"[0-9a-f]{12}")


def short_id(identifier: str) -> str:
    return identifier[:SHORT_ID_LEN]


def is_full_id(value: object) -> bool:
    return isinstance(value, str) and bool(_FULL_ID.fullmatch(value))


def is_short_id(value: object) -> bool:
    return isinstance(value, str) and bool(_SHORT_ID.fullmatch(value))


def is_hex_id(value: object) -> bool:
    return is_short_id(value) or is_full_id(value)


def legacy_runtime_dir(base: str | Path, agent_id: str, request_id: str) -> Path:
    agent_hash = hashlib.sha256(agent_id.encode("utf-8")).hexdigest()
    return Path(base) / agent_hash[:20] / request_id


def new_runtime_dir(base: str | Path, request_id: str) -> Path:
    return Path(base) / REQUEST_DIR / short_id(request_id)


def runtime_dir_candidates(base: str | Path, agent_id: str, request_id: str) -> tuple[Path, Path]:
    return (legacy_runtime_dir(base, agent_id, request_id), new_runtime_dir(base, request_id))


def resolve_runtime_dir(base: str | Path, agent_id: str, request_id: str) -> Path:
    legacy = legacy_runtime_dir(base, agent_id, request_id)
    if os.path.lexists(legacy):
        return legacy
    return new_runtime_dir(base, request_id)


def request_temp_rel(request_id: str) -> Path:
    return Path("adk") / "chat" / "runtime" / TEMP_DIR / short_id(request_id)


def plan_temp_rel(proposal_id: str) -> Path:
    return Path("adk") / "chat" / "runtime" / PLAN_TEMP_DIR / short_id(proposal_id)


def legacy_plan_dir_rel(proposal_id: str) -> Path:
    return Path("adk") / "chat" / "runtime" / LEGACY_PLANS_DIR / proposal_id


def program_requests_dir(temp_root: str | Path) -> Path:
    return Path(temp_root) / PROGRAM_REQUESTS_DIR


def attachment_directories(folder: Path):
    for directory in folder.iterdir():
        if len(directory.name) == len(folder.name) and is_hex_id(directory.name):
            yield directory


def matches_attachment(directory: Path, ident: object) -> bool:
    return is_full_id(ident) and ident.startswith(directory.name)


def attachment_rooms(base: Path, room_id: str) -> tuple[Path, Path]:
    return base / room_id, base / short_id(room_id)


def attachment_dir(base: Path, room_id: str, attachment_id: str) -> Path:
    legacy, current = attachment_rooms(base, room_id)
    original = legacy / attachment_id
    if os.path.lexists(original):
        return original
    return current / short_id(attachment_id)


def deleted_backup_name(stamp: str, room_id: str, attachment_id: str) -> str:
    return f"deleted-{stamp}-{short_id(room_id)}-{short_id(attachment_id)}"


def deleted_backups(base: Path, room_name: str):
    pattern = re.compile(rf"deleted-\d{{8}}T\d{{12}}Z-{room_name}-[0-9a-f]{{{len(room_name)}}}")
    for folder in base.glob(f"deleted-*-{room_name}-*"):
        if pattern.fullmatch(folder.name):
            yield folder


def reset_stamp(stamp: str, identifier: str) -> str:
    return f"{stamp}-{identifier[:8]}"
