from __future__ import annotations

import asyncio
import base64
import binascii
import hmac
import json
import re
import unicodedata

from ..storage.attachments import MAX_ATTACHMENTS, MAX_FILE_BYTES, MAX_IMAGE_BYTES, validate_metadata
from ..storage.chat_record import MESSAGE_ID, created_at_to_id, is_time_id
from ..texts import server_text
from .invite import normalize_code

VERSION = 2
LOOPBACK = "127.0.0.1"
MAX_LINE = 1024 * 1024
TEXT_LIMIT = 512 * 1024
PING_INTERVAL = 15
IDLE_TIMEOUT = 45
CHUNK_SIZE = 256 * 1024
MAX_CHUNKS = -(-max(MAX_FILE_BYTES, MAX_IMAGE_BYTES) // CHUNK_SIZE)
REJECTION_TEXT_KEYS = {
    "auth": "hub_auth_failed",
    "repo": "hub_repo_mismatch",
    "invalid": "hub_protocol_invalid",
    "forbidden": "hub_delete_forbidden",
}


class ProtocolError(ValueError):
    pass


class LineTooLong(ProtocolError):
    pass


def authentication_mac(code, nonce):
    return hmac.digest(normalize_code(code).encode("ascii"), nonce.encode("ascii"), "sha256").hex()


def _string(value):
    if not isinstance(value, str):
        raise ProtocolError()
    value.encode("utf-8")
    return value


def _nonempty(value):
    if not _string(value):
        raise ProtocolError()
    return value


def _name(value):
    if len(_nonempty(value)) > 40 or any(unicodedata.category(char) == "Cc" for char in value):
        raise ProtocolError()
    return value


def _hex(pattern):
    def validate(value):
        if not re.fullmatch(pattern, _string(value)):
            raise ProtocolError()
        return value
    return validate


def _integer(value):
    if type(value) is not int or value < 0:
        raise ProtocolError()
    return value


def _boolean(value):
    if type(value) is not bool:
        raise ProtocolError()
    return value


def _one_of(*values):
    def validate(value):
        if value not in values:
            raise ProtocolError()
        return value
    return validate


def _fields(value, fields):
    if not isinstance(value, dict):
        raise ProtocolError()
    return {key: check(value[key]) for key, check in fields.items()}


def _list_of(check):
    def validate(value):
        if not isinstance(value, list):
            raise ProtocolError()
        return [check(item) for item in value]
    return validate


_pc_id = _hex(r"[0-9a-f]{16}")
_commit = _hex(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
_message_id = _hex(MESSAGE_ID)
_attachment_id = _hex(r"[0-9a-f]{32}")


def _chunk_data(value):
    if len(_string(value)) > -(-CHUNK_SIZE // 3) * 4:
        raise ProtocolError()
    try:
        base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ProtocolError() from exc
    return value


def _attachment(value):
    validate_metadata(value)
    keys = ("id", "name", "kind", "mime", "size", "thumb", "text_chars")
    return {key: value[key] for key in keys if key in value}


def _message(value):
    result = _fields(value, {
        "id": _message_id, "sender": _nonempty, "text": _string,
        "created_at": _nonempty, "kind": _one_of("human", "ai"),
        "attachments": _list_of(_attachment),
    })
    if len(result["attachments"]) > MAX_ATTACHMENTS:
        raise ProtocolError()
    if is_time_id(result["id"]) and created_at_to_id(result["created_at"]) != result["id"]:
        raise ProtocolError()
    if result["kind"] == "ai":
        result["ai"] = _nonempty(value["ai"])
    return result


def _agent(value):
    return _fields(value, {"name": _nonempty, "identity": _nonempty})


def _branch(value):
    result = _fields(value, {
        "branch": _nonempty, "head": _hex(r"[0-9a-f]{4,64}"), "subject": _string,
        "ahead": _integer, "behind": _integer, "dirty": _integer, "unpushed": _integer,
        "pushed": _boolean, "at": _nonempty,
    })
    if len(result["subject"]) > 120:
        raise ProtocolError()
    return result


def check_card(card, agents):
    if card and not any(agent["identity"] == card for agent in agents):
        raise ProtocolError()
    return card


def _participant(value):
    result = _fields(value, {
        "pc_id": _pc_id, "name": _name, "ai": _list_of(_agent), "online": _boolean,
        "running": _list_of(_nonempty), "card": _string,
    })
    check_card(result["card"], result["ai"])
    result["branch"] = None if value["branch"] is None else _branch(value["branch"])
    return result


_JOIN_FIELDS = {
    "version": _integer, "mac": _hex(r"[0-9a-f]{64}"), "purpose": _one_of("join", "repo_info"),
    "pc_id": _pc_id, "name": _name, "ai": _list_of(_agent), "card": _string, "last_seq": _integer,
}
_ATTACHMENT = {"message_id": _message_id, "attachment_id": _attachment_id}
_CHUNK = {**_ATTACHMENT, "index": _integer, "total": _integer, "data": _chunk_data}
_COMMON = {"ping": {}, "bye": {"reason": _nonempty}}
_FROM_CLIENT = {
    **_COMMON,
    "hello": _JOIN_FIELDS,
    "message": {"message": _message},
    "delete": {"message_id": _message_id},
    "run_status": {"ai": _nonempty, "activity": _one_of("running", "idle")},
    "branch_status": {"branch": _branch},
    "card_status": {"card": _string},
    "base_updated": {"commit": _commit},
    "attachment_request": _ATTACHMENT,
    "attachment_chunk": _CHUNK,
}
_FROM_HOST = {
    **_COMMON,
    "challenge": {"version": _integer, "nonce": _hex(r"[0-9a-f]{32}")},
    "reject": {
        "code": _one_of("version", *REJECTION_TEXT_KEYS), "message": _nonempty,
    },
    "repo_info": {"remote_url": _nonempty, "base": _nonempty, "root_commit": _commit},
    "welcome": {
        "version": _integer, "host_name": _name, "base": _nonempty, "base_commit": _commit,
        "last_seq": _integer, "deleted_ids": _list_of(_message_id),
        "participants": _list_of(_participant),
    },
    "participants": {"participants": _list_of(_participant)},
    "message": {"message": _message, "seq": _integer, "pc_id": _pc_id},
    "delete": {**_FROM_CLIENT["delete"], "pc_id": _pc_id},
    "base_updated": {**_FROM_CLIENT["base_updated"], "pc_id": _pc_id, "name": _name},
    "attachment_chunk": {**_CHUNK, "pc_id": _pc_id},
    "attachment_missing": _ATTACHMENT,
}


def validate_packet(value, *, from_host):
    try:
        kind = value["type"]
        fields = (_FROM_HOST if from_host else _FROM_CLIENT)[kind]
        result = {"type": kind, **_fields(value, fields)}
        if kind == "hello":
            check_card(result["card"], result["ai"])
        if kind == "hello" and result["purpose"] == "join":
            result["root_commit"] = _commit(value["root_commit"])
        if from_host and kind == "message" and not result["seq"]:
            raise ProtocolError()
        if kind == "attachment_chunk" and not result["index"] < result["total"] <= MAX_CHUNKS:
            raise ProtocolError()
        if from_host and kind == "message" and "name" in value:
            result["name"] = _name(value["name"])
        return result
    except (KeyError, TypeError, ValueError) as exc:
        raise ProtocolError() from exc


def attachment_chunks(message_id, attachment_id, data):
    total = max(1, -(-len(data) // CHUNK_SIZE))
    for index in range(total):
        piece = data[index * CHUNK_SIZE:(index + 1) * CHUNK_SIZE]
        yield dict(type="attachment_chunk", message_id=message_id, attachment_id=attachment_id,
                   index=index, total=total, data=base64.b64encode(piece).decode("ascii"))


def chunk_bytes(packet):
    return base64.b64decode(packet["data"])


def _json_line(value):
    return (json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n").encode("utf-8")


def _fit_message(value, settings):
    original = value["message"]
    text = original["text"].encode("utf-8")[:TEXT_LIMIT].decode("utf-8", errors="ignore")
    suffix = "\n\n" + server_text(settings, "hub_message_truncated")
    message = dict(original, text=suffix)
    packet = dict(value, message=message)
    budget = MAX_LINE - len(_json_line(packet))
    if budget < 0:
        raise LineTooLong()
    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        if len(_json_line(text[:middle])) - 3 <= budget:
            low = middle
        else:
            high = middle - 1
    message["text"] = text[:low] + suffix
    return _json_line(packet)


def encode_packet(value, *, settings=None):
    line = _json_line(value)
    if len(line) <= MAX_LINE:
        return line
    if value["type"] == "message":
        return _fit_message(value, settings)
    raise LineTooLong()


def _reject_constant(_):
    raise ProtocolError()


async def read_packet(reader, timeout=IDLE_TIMEOUT):
    try:
        line = await asyncio.wait_for(reader.readuntil(b"\n"), timeout)
    except asyncio.LimitOverrunError as exc:
        raise LineTooLong() from exc
    if len(line) > MAX_LINE:
        raise LineTooLong()
    try:
        value = json.loads(line.decode("utf-8"), parse_constant=_reject_constant)
    except (ValueError, RecursionError) as exc:
        raise ProtocolError() from exc
    if not isinstance(value, dict):
        raise ProtocolError()
    return value


async def write_line(writer, line, timeout):
    writer.write(line)
    await asyncio.wait_for(writer.drain(), timeout)


async def close_stream(writer, timeout):
    writer.close()
    try:
        await asyncio.wait_for(writer.wait_closed(), timeout)
    except (OSError, TimeoutError):
        writer.transport.abort()


async def run_ping(send, interval):
    while True:
        await asyncio.sleep(interval)
        await send({"type": "ping"})
