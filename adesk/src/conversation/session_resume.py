from __future__ import annotations

import hashlib
import re
from copy import deepcopy
from typing import Optional
from pathlib import Path

from ..identity import canonical_ai
from .basics import is_settled_reply
from ..project.rooms_state import find_room
from ..storage.store_settings import setting_value
from ..usage.parse_helpers import model_limit_groups_for


def session_slot(agent_id, model):
    for group in model_limit_groups_for(canonical_ai(agent_id)):
        if model in group["models"]:
            return f"{agent_id}#{group['group_key']}"
    return agent_id


BLOCK_NAMES = ("board", "step_start")
PIECE_NAME = re.compile(r"piece\.[a-z0-9_]+")
PROMPT_POLICY_VERSION = 3
COMPACTION_DROP_RATIO = 0.5
RECORD_KEYS = frozenset({
    "session_id", "model", "effort", "started_at", "updated_at",
    "cursor_message_id", "last_request_id", "blocks", "context_tokens",
    "context_estimated", "calls",
})
MESSAGE_SESSION_KEYS = frozenset({"mode", "context_tokens", "estimated"})
OPTIONAL_RECORD_KEYS = frozenset({"cwd", "pc_id", "prompt_policy_version", "origin", "context_usage", "boundary_id"})


def validate_context_usage(value) -> None:
    if (not isinstance(value, dict) or set(value) - {
            "input_tokens", "cache_read_tokens", "cache_write_tokens", "output_tokens"}
            or any(type(tokens) is not int or tokens < 0 for tokens in value.values())):
        raise ValueError("대화 세션의 context_usage는 0 이상의 정수 토큰 항목 객체여야 합니다.")


def block_key(value) -> Optional[str]:
    if value is None or not str(value).strip():
        return None
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()


def eligible(run, request) -> bool:
    return request.get("kind") != "task" and (
        run.get("kind") == "mention"
        or run.get("kind") == "discussion" and request.get("stage") in (1, 3, 4))


def get_record(room, slot, model):
    record = room.get("chat_sessions", {}).get(slot)
    if record is not None and record.get("model") == model:
        return record
    return room.get("chat_sessions_other", {}).get(slot, {}).get(model)


def slot_records(room, slot):
    current = room.get("chat_sessions", {}).get(slot)
    return ([current] if current is not None else []) + list(room.get("chat_sessions_other", {}).get(slot, {}).values())


def all_records(room):
    for slot, record in room.get("chat_sessions", {}).items():
        yield slot, record
    for slot, records in room.get("chat_sessions_other", {}).items():
        for record in records.values():
            yield slot, record


def _drop_other(room, slot, model=None):
    others = room.get("chat_sessions_other")
    if others is None or slot not in others:
        return
    if model is None:
        others.pop(slot)
    else:
        others[slot].pop(model, None)
        if not others[slot]:
            others.pop(slot)
    if not others:
        room.pop("chat_sessions_other", None)


def store_record(room, slot, record):
    sessions = room.setdefault("chat_sessions", {})
    current = sessions.get(slot)
    if current is not None and current.get("model") != record["model"]:
        room.setdefault("chat_sessions_other", {}).setdefault(slot, {})[current["model"]] = current
    _drop_other(room, slot, record["model"])
    sessions[slot] = record
    unmark_cleared(room, slot)


def unmark_cleared(room, agent_id):
    cleared = room.get("chat_session_cleared", [])
    if agent_id in cleared:
        cleared.remove(agent_id)
        if not cleared:
            room.pop("chat_session_cleared", None)


def clear_record(room, agent_id):
    cleared = room.setdefault("chat_session_cleared", [])
    if agent_id not in cleared:
        cleared.append(agent_id)
    drop_record(room, agent_id)


def drop_record(room, slot, model=None):
    sessions = room.get("chat_sessions")
    if sessions is not None and (model is None or (sessions.get(slot) or {}).get("model") == model):
        sessions.pop(slot, None)
        if not sessions:
            room.pop("chat_sessions", None)
    _drop_other(room, slot, model)


def diff_messages(state, room_id, record) -> Optional[list]:
    messages = [message for message in state["messages"] if message.get("room_id") == room_id]
    cursor = next((index for index, message in enumerate(messages)
                   if message.get("id") == record["cursor_message_id"]), None)
    if cursor is None:
        return None
    return [message for message in messages[cursor + 1:]
            if is_settled_reply(message)
            and message.get("purpose") != "context_clear"
            and not (message.get("request_id") is not None
                     and message.get("request_id") == record["last_request_id"])]


def plan_call(state, request, model, effort, blocks, *, execution=None, slot=None) -> dict:
    if execution is not None:
        if not execution.get("session_id"):
            return {"mode": "new", "reason": "실행의 CLI 세션 ID가 없습니다."}
        if execution.get("agent_id") != request["agent_id"] or execution.get("model") != model:
            return {"mode": "new", "reason": "기존 실행 AI·모델이 다릅니다."}
        if execution.get("session_pc_id") != setting_value(state, "pc_id"):
            return {"mode": "new", "reason": "다른 PC의 실행 세션입니다."}
        if execution.get("session_cwd") != (request.get("work_root") or request.get("project_root")):
            return {"mode": "new", "reason": "기존 실행의 프로젝트 경로가 다릅니다."}
        return {"mode": "resume", "session_id": execution["session_id"],
                "record": {"blocks": deepcopy(execution.get("usage_blocks", {}))}}
    room = find_room(state, request["room_id"])
    if room is None:
        raise ValueError("세션을 재개할 대화방이 없습니다.")
    slot = slot or request["agent_id"]
    record = get_record(room, slot, model)
    if record is None:
        if slot in room.get("chat_session_cleared", []):
            return {"mode": "new", "reason": "boundary"}
        return {"mode": "new", "reason": "model" if slot_records(room, slot) else "none"}
    if request.get("kind") != "task" and record.get("prompt_policy_version") != PROMPT_POLICY_VERSION:
        return {"mode": "new", "reason": "prompt_policy"}
    pc_id = setting_value(state, "pc_id")
    if pc_id and record.get("pc_id") != pc_id:
        return {"mode": "new", "reason": "pc"}
    cwd = request.get("work_root") or request.get("project_root") or setting_value(state, "project_root")
    if (request.get("work_root") or str(request["agent_id"]).split("(", 1)[0].strip().lower() == "claude") and (
            "cwd" not in record or record["cwd"] != (Path(cwd).as_posix() if cwd else None)):
        return {"mode": "new", "reason": "cwd"}
    diff = diff_messages(state, request["room_id"], record)
    if diff is None:
        return {"mode": "new", "reason": "cursor"}
    changed = {}
    for name in BLOCK_NAMES:
        block = blocks.get(name, {})
        if block_key(block.get("key")) != record["blocks"].get(name) and block.get("text"):
            changed[name] = block["text"]
    return {"mode": "resume", "session_id": record["session_id"],
            "record": deepcopy(record), "diff": diff, "changed_blocks": changed}


def usage_blocks(previous_blocks, blocks):
    result = dict(previous_blocks)
    for name, block in blocks.items():
        key = block_key(block.get("key"))
        if name.startswith("piece.") and key is None:
            result.pop(name, None)
        else:
            result[name] = key
    return result


def blocks_for_failed_call(previous_blocks, sent_blocks, *, has_output=False):
    if has_output:
        return dict(sent_blocks or {})
    return {name: block for name, block in (sent_blocks or {}).items()
            if not name.startswith("piece.")}


def _context_compacted(previous, measured_tokens, measured, *, compacted=False) -> bool:
    if compacted:
        return True
    if not previous or not measured or previous.get("context_estimated", True):
        return False
    prev_tokens = previous.get("context_tokens")
    return (isinstance(prev_tokens, int) and not isinstance(prev_tokens, bool)
            and prev_tokens > 0 and measured_tokens < prev_tokens * COMPACTION_DROP_RATIO)


def record_after_call(*, previous, session_id, model, effort, blocks,
                      cursor_message_id, request_id, measured_tokens, now, cwd=None,
                      context_usage=None, pc_id=None, compacted=False) -> dict:
    measured = isinstance(measured_tokens, int) and not isinstance(measured_tokens, bool) and measured_tokens >= 0
    if context_usage is not None:
        validate_context_usage(context_usage)
    saved = dict.fromkeys(BLOCK_NAMES)
    saved.update((previous or {}).get("blocks", {}))
    saved["board"] = None
    merged = usage_blocks(saved, blocks)
    if _context_compacted(previous, measured_tokens, measured, compacted=compacted):
        merged = {name: value for name, value in merged.items() if not name.startswith("piece.")}
    record = {
        "session_id": session_id,
        "model": model,
        "effort": effort,
        "started_at": previous["started_at"] if previous else now,
        "updated_at": now,
        "cursor_message_id": cursor_message_id,
        "last_request_id": request_id,
        "blocks": merged,
        "context_tokens": measured_tokens if measured else 0,
        "context_estimated": not measured,
        "calls": previous["calls"] + 1 if previous else 1,
    }
    if measured and context_usage is not None:
        record["context_usage"] = deepcopy(context_usage)
    policy = previous.get("prompt_policy_version") if previous else PROMPT_POLICY_VERSION
    if policy is not None:
        record["prompt_policy_version"] = policy
    if cwd is not None:
        record["cwd"] = cwd
    if pc_id is not None:
        record["pc_id"] = pc_id
    return record


def message_session(mode, record) -> dict:
    return {"mode": mode, "context_tokens": record["context_tokens"],
            "estimated": record["context_estimated"]}


def validate_room_sessions(room) -> None:
    cleared = room.get("chat_session_cleared", [])
    if not isinstance(cleared, list) or any(not isinstance(key, str) or not key for key in cleared):
        raise ValueError("대화방의 초기화한 세션 칸은 비어 있지 않은 문자열 목록이어야 합니다.")
    sessions = room.get("chat_sessions", {})
    if not isinstance(sessions, dict):
        raise ValueError("대화방의 chat_sessions는 객체여야 합니다.")
    for agent_id, record in sessions.items():
        if not isinstance(agent_id, str) or not agent_id.strip():
            raise ValueError("chat_sessions의 에이전트 ID는 비어 있지 않은 문자열이어야 합니다.")
        validate_record(record)
    others = room.get("chat_sessions_other", {})
    if not isinstance(others, dict):
        raise ValueError("대화방의 chat_sessions_other는 객체여야 합니다.")
    for slot, records in others.items():
        if not isinstance(slot, str) or not slot.strip() or not isinstance(records, dict) or not records:
            raise ValueError("chat_sessions_other는 세션 칸마다 비어 있지 않은 모델별 기록 객체여야 합니다.")
        for model, record in records.items():
            validate_record(record)
            if model != record["model"]:
                raise ValueError("chat_sessions_other의 모델 키가 기록의 model과 다릅니다.")


def validate_record(record) -> None:
    if (not isinstance(record, dict) or not RECORD_KEYS <= set(record)
            or set(record) - RECORD_KEYS - OPTIONAL_RECORD_KEYS):
        raise ValueError("대화 세션 레코드의 키가 유효하지 않습니다.")
    if "origin" in record and record["origin"] != "discussion":
        raise ValueError("대화 세션의 origin은 discussion이어야 합니다.")
    if "cwd" in record and (not isinstance(record["cwd"], str) or not record["cwd"].strip()):
        raise ValueError("대화 세션의 cwd는 비어 있지 않은 문자열이어야 합니다.")
    if "prompt_policy_version" in record and (type(record["prompt_policy_version"]) is not int
                                               or record["prompt_policy_version"] < 1):
        raise ValueError("대화 세션의 prompt_policy_version은 양의 정수여야 합니다.")
    if "pc_id" in record and (not isinstance(record["pc_id"], str) or re.fullmatch(r"[0-9a-f]{16}", record["pc_id"]) is None):
        raise ValueError("대화 세션의 PC 번호가 유효하지 않습니다.")
    for key in ("session_id", "model", "effort", "started_at", "updated_at",
                "cursor_message_id", "last_request_id"):
        if not isinstance(record[key], str) or not record[key].strip():
            raise ValueError(f"대화 세션의 {key}는 비어 있지 않은 문자열이어야 합니다.")
    blocks = record["blocks"]
    if (not isinstance(blocks, dict) or "board" not in blocks
            or any(not isinstance(name, str) or not PIECE_NAME.fullmatch(name)
                   for name in set(blocks) - set(BLOCK_NAMES))):
        raise ValueError("대화 세션의 blocks 키가 유효하지 않습니다.")
    for value in blocks.values():
        if value is not None and (not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None):
            raise ValueError("대화 세션의 블록 키는 소문자 64자리 hex 또는 None이어야 합니다.")
    if type(record["context_tokens"]) is not int or record["context_tokens"] < 0:
        raise ValueError("대화 세션의 context_tokens는 0 이상의 정수여야 합니다.")
    if type(record["context_estimated"]) is not bool:
        raise ValueError("대화 세션의 context_estimated는 불리언이어야 합니다.")
    if "context_usage" in record:
        validate_context_usage(record["context_usage"])
    if type(record["calls"]) is not int or record["calls"] < 1:
        raise ValueError("대화 세션의 calls는 1 이상의 정수여야 합니다.")


def validate_message_session(value) -> None:
    if (not isinstance(value, dict) or not MESSAGE_SESSION_KEYS <= set(value)
            or set(value) - MESSAGE_SESSION_KEYS - {"reason", "session_id"}):
        raise ValueError("메시지의 chat_session 키가 유효하지 않습니다.")
    for key in ("reason", "session_id"):
        if key in value and (not isinstance(value[key], str) or not value[key].strip()):
            raise ValueError(f"메시지의 chat_session {key}은 비어 있지 않은 문자열이어야 합니다.")
    if value["mode"] not in ("new", "resume"):
        raise ValueError("메시지의 chat_session mode는 new 또는 resume이어야 합니다.")
    if type(value["context_tokens"]) is not int or value["context_tokens"] < 0:
        raise ValueError("메시지의 chat_session context_tokens는 0 이상의 정수여야 합니다.")
    if type(value["estimated"]) is not bool:
        raise ValueError("메시지의 chat_session estimated는 불리언이어야 합니다.")
