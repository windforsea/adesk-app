from __future__ import annotations

from ..identity import CLI_NAMES, is_valid_agent_id
from ..storage.store_settings import get_settings
from ..texts import server_text
from .basics import all_messages

MAX_AI_MESSAGE_CHAIN = 6
PEER_ID_LENGTH = 63
_OPTIONAL_TEXT_KEYS = ("pc", "sender_effort")


def is_incoming_ai_message(message):
    return (message.get("ai_message") or {}).get("direction") == "in"


def is_peer_record(record):
    return bool(record.get("pc") and record["project_root"].startswith("pc:"))


def source_label(record):
    prefix = f"{record['pc']} › " if record.get("pc") else ""
    return f"{prefix}{record['project']} › {record['room']} › {record['agent']}"


def find_record(messages, delivery_id, direction):
    return next((m for m in messages if (record := m.get("ai_message"))
                 and record["delivery_id"] == delivery_id and record["direction"] == direction), None)


def incoming_round(state, run):
    if not run:
        return 0
    saved = run.get("ai_message_round")
    highest = saved if type(saved) is int and saved > 0 else 0
    run_id = run.get("id")
    room_id = run.get("room_id")
    if not run_id or not isinstance(state, dict):
        return highest
    for message in all_messages(state):
        if room_id and message.get("room_id") != room_id:
            continue
        record = message.get("ai_message")
        if not record or record.get("direction") != "in":
            continue
        number = record.get("round")
        if type(number) is not int or number <= highest:
            continue
        if any(item.get("run_id") == run_id and item.get("status") not in ("failed", "cancelled")
               for item in message.get("deliveries") or ()):
            highest = number
    return highest


def _nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def validate_ai_message(message):
    record = message["ai_message"]
    items = message.get("deliveries", [])
    if (not isinstance(record, dict)
            or record.get("direction") not in ("in", "out")
            or record.get("status") not in ("saved", "queued", "delivered", "failed", "unknown")
            or not isinstance(record.get("reason"), str)
            or type(record.get("round")) is not int or record["round"] < 1
            or not all(_nonempty(record.get(k)) for k in (
                "delivery_id", "project_root", "room_id", "project", "agent", "model", "target_id"))
            or not isinstance(record.get("room"), str)
            or record["agent"] not in CLI_NAMES
            or not all(is_valid_agent_id(message.get(k)) for k in ("sender", "target"))
            or not _nonempty(message.get("text")) or not _nonempty(message.get("model"))
            or any(k in message for k in ("request_id", "remote", "forwarded_from", "title_assignment"))
            or not isinstance(items, list) or len(items) > 1
            or items and (record["direction"] != "in" or not isinstance(items[0], dict)
                          or items[0].get("agent_id") != message["target"])
            or any(k in record and not _nonempty(record[k]) for k in _OPTIONAL_TEXT_KEYS)):
        raise ValueError(server_text(None, "ai_message_invalid"))
    peer = message["sender" if record["direction"] == "in" else "target"]
    if peer.split("(", 1)[0] != record["agent"]:
        raise ValueError(server_text(None, "ai_message_invalid"))


def set_result(record, status, reason=""):
    previous = record["status"]
    if (previous == "delivered" or previous == "failed" and status != "delivered"
            or previous == "unknown" and status in ("queued", "saved")
            or previous == "queued" and status == "saved"
            or (previous, record["reason"]) == (status, reason)):
        return False
    record.update(status=status, reason=reason)
    return True


def can_queue(message):
    return "ai_message" not in message or message["ai_message"]["status"] in ("saved", "queued")


def refresh_result(message):
    record = message["ai_message"]
    if record["direction"] != "in" or not message.get("deliveries"):
        return False
    item = message["deliveries"][0]
    if item["status"] in ("completed", "same_turn", "next_turn"):
        return set_result(record, "delivered")
    status = "failed" if item["status"] in ("failed", "cancelled") else "queued"
    return set_result(record, status, item.get("reason", ""))


def recover_messages(state):
    changed = False
    for message in all_messages(state):
        record = message.get("ai_message")
        if not record or record["status"] not in ("saved", "queued"):
            continue
        refresh_result(message)
        if record["status"] in ("saved", "queued"):
            set_result(record, "unknown", server_text(get_settings(state), "ai_message_unknown"))
        changed = True
    return changed
