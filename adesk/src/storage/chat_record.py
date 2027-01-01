from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import re
import threading

from ..texts import CATALOGS, server_text


TIME_ID = r"\d{8}T\d{6}\.\d{6}Z"
UUID_ID = r"[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}"
MESSAGE_ID = "(?:" + TIME_ID + "|" + UUID_ID + ")"
HEADER = re.compile(
    r"^### (?:(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)) \| ([^|\r\n]+) \| (" + MESSAGE_ID + r")"
    r"|(" + MESSAGE_ID + r")((?: \| [^\r\n]*?)?))(?: \[(message|update|completion)\])?\r?$", re.MULTILINE)
SKIPPED = ("text", "_order", "storage_incomplete")
DETAIL_SECTIONS = (("chat_record_committed", (("evidence", "committed_files"),)),
                   ("chat_record_unverified", (("evidence", "unverified"),)),
                   ("chat_record_open", (("details", "open_issues"), ("evidence", "open_issues"))),
                   ("chat_record_deviations", (("details", "deviations"), ("evidence", "deviations"))))
DETAIL_KEYS = {container + "." + key: title for title, paths in DETAIL_SECTIONS for container, key in paths}
SESSION = re.compile(r"세션(?: (?!새 세션|이어 쓰기)(?P<id>\S+))?(?: (?P<mode>새 세션|이어 쓰기)(?:\((?P<reason>.*)\))?)?")
MODES = {"new": "새 세션", "resume": "이어 쓰기"}
_TIME_FORMAT = "%Y%m%dT%H%M%S.%fZ"
_lock = threading.Lock()
_last = None


def new_id(moment=None):
    global _last
    moment = (moment or datetime.now(timezone.utc)).astimezone(timezone.utc)
    with _lock:
        if _last is not None and moment <= _last:
            moment = _last + timedelta(microseconds=1)
        _last = moment
    return moment.strftime(_TIME_FORMAT)


def new_stamp():
    identifier = new_id()
    return identifier, id_to_created_at(identifier)


def ai_message_record(room_id, sender, model, target, text, record):
    message_id, created_at = new_stamp()
    return dict(id=message_id, room_id=room_id, sender=sender, model=model, target=target,
                text=text, status="completed", created_at=created_at, ai_message=record)


def notice_message(room_id, text, purpose, **fields):
    message_id, created_at = new_stamp()
    if purpose is not None:
        fields["purpose"] = purpose
    return dict(id=message_id, room_id=room_id, sender="ADesk", text=text, status="completed",
                created_at=created_at, system_notice=True, **fields)


def is_time_id(value):
    return isinstance(value, str) and re.fullmatch(TIME_ID, value) is not None


def id_to_created_at(record_id):
    if record_id[9:11] == "24" or not record_id.isascii():
        return datetime.strptime(record_id, _TIME_FORMAT).replace(tzinfo=timezone.utc).isoformat()
    return datetime.fromisoformat(record_id).isoformat()


def created_at_to_id(created_at):
    moment = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    return moment.astimezone(timezone.utc).strftime(_TIME_FORMAT)


def ensure_record_id(value):
    if isinstance(value, str) and re.fullmatch(MESSAGE_ID, value):
        return value
    return new_id()


def record_id(match):
    return match[3] or match[4]


def _line_text(value):
    return re.sub(r"[|\r\n]", " ", str(value))


def header_values(message):
    values = {key: message[key] for key in ("sender", "model", "effort", "user_message_id", "session_id")
              if isinstance(message.get(key), str) and message[key]}
    session = message.get("chat_session")
    if isinstance(session, dict):
        values.update({"chat_session." + key: session[key] for key in ("session_id", "mode", "reason")
                       if isinstance(session.get(key), str) and session[key]})
    return values


def format_header(identifier, values, kind):
    sender = values.get("sender", "ADesk")
    agent = re.fullmatch(r"([^()|\r\n]+)\(([0-9a-fA-F]{4})[0-9a-fA-F]{60}\)", sender)
    if agent:
        sender = f"{agent[1]}({agent[2]})"
    parts = [identifier, _line_text(sender)]
    if "model" in values:
        parts.append(_line_text(values["model"]) + (f" ({_line_text(values['effort'])})" if "effort" in values else ""))
    if "user_message_id" in values:
        parts.append("답: " + _line_text(values["user_message_id"]))
    scoped = any(key.startswith("chat_session.") for key in values)
    session = values.get("chat_session.session_id" if scoped else "session_id")
    field = "세션" + (" " + _line_text(session) if session else "")
    mode = MODES.get(values.get("chat_session.mode"))
    if mode:
        reason = values.get("chat_session.reason")
        field += " " + mode + (f"({_line_text(reason)})" if reason else "")
    if field != "세션":
        parts.append(field)
    return "### " + " | ".join(parts) + f" [{kind}]"


def parse_header(rest):
    fields = rest[3:].split(" | ") if rest.startswith(" | ") else []
    values = {"sender": fields[0]} if fields else {}
    for field in fields[1:]:
        session = SESSION.fullmatch(field)
        if field.startswith("답: "):
            values["user_message_id"] = field[3:]
        elif session and field != "세션":
            mode = next((key for key, label in MODES.items() if label == session["mode"]), None)
            prefix = "chat_session." if mode else ""
            if mode:
                values["chat_session.mode"] = mode
            if session["id"]:
                values[prefix + "session_id"] = session["id"]
            if session["reason"] is not None:
                values["chat_session.reason"] = session["reason"]
        elif "model" not in values:
            model = re.fullmatch(r"(.*) \(([^()]*)\)", field)
            values["model"] = model[1] if model else field
            if model:
                values["effort"] = model[2]
    return values


def detail_sections(message):
    containers = {name: message.get(name) if isinstance(message.get(name), dict) else {}
                  for name in ("evidence", "details")}
    sections, sources = [], {}
    for title_key, paths in DETAIL_SECTIONS:
        title = server_text(None, title_key)
        path = next((p for p in paths if p[1] in containers[p[0]]), None)
        items = containers[path[0]][path[1]] if path else []
        lines = [item if isinstance(item, str) else json.dumps(item, ensure_ascii=False) for item in (items or [])]
        sections.append("#### " + title + "\n" + ("\n".join("- " + line for line in lines) or server_text(None, "chat_record_empty")))
        if path:
            sources[path[0] + "." + path[1]] = title
    return "\n\n".join(sections), sources


def parse_details(text):
    result, current = {}, None
    for line in text.replace("\r\n", "\n").split("\n"):
        if line.startswith("#### "):
            current = line[5:]
            result[current] = []
        elif current is not None and line.startswith("- "):
            result[current].append(line[2:])
    return result


def decode(identifier, rest, metadata, text, details_text, room_name):
    message = deepcopy(metadata["message"])
    if metadata.get("plain"):
        return message
    for key, value in parse_header(rest).items():
        if key.startswith("chat_session."):
            if isinstance(message.get("chat_session"), dict):
                message["chat_session"].setdefault(key[len("chat_session."):], value)
        else:
            message.setdefault(key, value)
    message.setdefault("id", identifier)
    message.setdefault("room_id", room_name)
    if is_time_id(identifier):
        message.setdefault("created_at", id_to_created_at(identifier))
    details = None
    for name in metadata.get("derived", []):
        container, _, key = name.partition(".")
        if name == "raw_text":
            message["raw_text"] = text
        elif container == "call" and isinstance(message.get("call"), dict) and key in message:
            message["call"][key] = deepcopy(message[key])
        elif name in DETAIL_KEYS and isinstance(message.get(container), dict):
            details = parse_details(details_text) if details is None else details
            title_key = DETAIL_KEYS[name]
            message[container][key] = next(
                (details[table[title_key]] for table in CATALOGS.values() if table.get(title_key) in details), [])
    return message


def _pop_header_value(meta, key):
    if key.startswith("chat_session."):
        meta["chat_session"].pop(key[len("chat_session."):], None)
    else:
        meta.pop(key, None)


def encode_hidden(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("-->", "\\u002d\\u002d>")


def encode(message, identifier, room_name, *, order=0, transaction=None, previous_message_id=None):
    fields = {key: deepcopy(value) for key, value in message.items() if key not in SKIPPED}
    body = str(message.get("text", ""))
    kind = "completion" if message.get("plan_result") or message.get("evidence") else "message"
    details_text, sources = detail_sections(message) if kind == "completion" else ("", {})
    values = header_values(message)
    if previous_message_id is not None and values.get("user_message_id") == previous_message_id:
        values.pop("user_message_id")
    header = format_header(identifier, values, kind)
    meta, derived = deepcopy(fields), []
    parsed = parse_header(HEADER.fullmatch(header)[5])
    for key, value in values.items():
        if key not in ("sender", "user_message_id") and parsed.get(key) == value:
            _pop_header_value(meta, key)
    if meta.get("id") == identifier:
        meta.pop("id")
    if meta.get("room_id") == room_name:
        meta.pop("room_id")
    if is_time_id(identifier) and meta.get("created_at") == id_to_created_at(identifier):
        meta.pop("created_at")
    if "text" in message and "raw_text" in meta and meta["raw_text"] == body:
        meta.pop("raw_text")
        derived.append("raw_text")
    call = meta.get("call")
    if isinstance(call, dict):
        for key in ("model", "effort"):
            if key in call and key in message and call[key] == message[key]:
                call.pop(key)
                derived.append("call." + key)
    listed = parse_details(details_text)
    for name, title in sources.items():
        container, _, key = name.partition(".")
        if listed.get(title) == meta[container][key]:
            meta[container].pop(key)
            derived.append(name)
    metadata = dict(message=meta)
    if "text" not in message:
        metadata["has_text"] = False
    if derived:
        metadata["derived"] = derived
    if decode(identifier, HEADER.fullmatch(header)[5], metadata, body, details_text, room_name) != fields:
        metadata = dict(metadata, message=fields, plain=True)
        metadata.pop("derived", None)
    if kind == "completion":
        body += f"\n<!-- adesk:details:{identifier} -->\n" + details_text
    hidden = dict(order=order)
    entry = dict(id=identifier)
    if transaction is not None:
        hidden["transaction"] = entry["transaction"] = transaction
    entry.update(metadata)
    encoded = encode_hidden(hidden)
    return f"{header}\n<!-- adesk:message {encoded} -->\n{body}\n<!-- adesk:end:{identifier} -->\n", entry


def text_changed(stored, current):
    return ("text" in stored) != ("text" in current) or stored.get("text") != current.get("text")


def message_patch(stored, current, patch):
    patch = deepcopy(patch) if isinstance(patch, dict) else {}
    unset = set(patch.pop("_unset", []))
    for key in stored.keys() | current.keys():
        if key in SKIPPED:
            continue
        if key in current:
            if key not in stored or stored[key] != current[key]:
                patch[key] = deepcopy(current[key])
                unset.discard(key)
        else:
            patch.pop(key, None)
            unset.add(key)
    if unset:
        patch["_unset"] = sorted(unset)
    return patch


def apply_patch(message, patch):
    if not isinstance(patch, dict):
        raise ValueError(server_text(None, "chat_record_status_not_object"))
    for key, value in patch.items():
        if key == "_unset":
            for name in value:
                message.pop(name, None)
        else:
            message[key] = deepcopy(value)
    return message


def deliveries(message, *, run_id=None, agent_id=None):
    return [item for item in message.get("deliveries", [])
            if (run_id is None or item.get("run_id", message.get("run_id")) == run_id)
            and (agent_id is None or item.get("agent_id", agent_id) == agent_id)]
