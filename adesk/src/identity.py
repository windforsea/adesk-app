# -*- coding: utf-8 -*-
import re
import secrets
import uuid

CLI_NAMES = {"Codex": "codex", "Claude": "claude", "Antigravity": "agy", "Grok": "grok"}
CLI_PROVIDERS = {cli: name for name, cli in CLI_NAMES.items()}


def _text(key, /, **values):
    from .texts import server_text

    return server_text(None, key, **values)


def operator_name(settings, default="사용자"):
    settings = settings if isinstance(settings, dict) else {}
    return next((value.strip() for key in ("operator_name", "worker")
                 if isinstance(value := settings.get(key), str) and value.strip()), default)


def complete_agent_ids(ids):
    completed = dict(ids)
    used = {identity.split("(", 1)[1][:-1] for identity in completed.values()}
    for name in CLI_NAMES:
        if name in completed:
            continue
        token = secrets.token_hex(32)
        while token in used:
            token = secrets.token_hex(32)
        used.add(token)
        completed[name] = agent_identity(name, token)
    return completed


def ensure_agent_ids(value=None):
    if value is None:
        return complete_agent_ids({})
    if (not isinstance(value, dict) or set(value) not in (set(CLI_NAMES), set(CLI_NAMES) - {"Grok"})
            or any(not isinstance(identity, str) or re.fullmatch(name + r"\([0-9a-f]{64}\)", identity) is None
                   for name, identity in value.items())
            or len({identity.split("(", 1)[1] for identity in value.values()}) != len(value)):
        raise ValueError(_text("identity_saved_invalid"))
    return dict(value)


def find_agent(agents, identity):
    return next((agent for agent in agents if agent.get("identity") == identity), None)


def canonical_ai(value):
    base = str(value or "").split("(", 1)[0].strip().lower()
    aliases = {key: name for name, cli in CLI_NAMES.items() for key in (name.lower(), cli)}
    if base not in aliases:
        raise ValueError(_text("identity_cli_invalid"))
    return aliases[base]


_FORBIDDEN_WORKER_CHARS = "()\r\n\t"


def agent_identity(ai, worker):
    worker = str(worker or "").strip()
    if not worker or any(c in worker for c in _FORBIDDEN_WORKER_CHARS):
        raise ValueError(_text("identity_worker_invalid"))
    return f"{canonical_ai(ai)}({worker})"


def validate_agent_id(agent_id) -> str:
    if not isinstance(agent_id, str) or not agent_id:
        raise ValueError(_text("identity_agent_missing", agent_id=agent_id))
    if agent_id != agent_id.strip():
        raise ValueError(_text("identity_agent_space", agent_id=agent_id))
    if not agent_id.endswith(")") or "(" not in agent_id:
        raise ValueError(_text("identity_agent_shape", agent_id=agent_id))
    base_ai, rest = agent_id[:-1].split("(", 1)
    if base_ai not in CLI_NAMES:
        raise ValueError(_text("identity_agent_cli", agent_id=agent_id))
    worker = rest.strip()
    if not worker or any(c in worker for c in _FORBIDDEN_WORKER_CHARS) or rest != worker:
        raise ValueError(_text("identity_agent_worker", agent_id=agent_id))
    if agent_id != agent_identity(base_ai, worker):
        raise ValueError(_text("identity_agent_canonical", agent_id=agent_id))
    return agent_id


def is_valid_agent_id(agent_id) -> bool:
    try:
        validate_agent_id(agent_id)
        return True
    except ValueError:
        return False


def validate_uuid_hex(val, field_name: str = "ID") -> str:
    if not isinstance(val, str) or not val or not val.strip():
        raise ValueError(_text("identity_uuid_missing", field_name=field_name, val=val))
    if val != val.strip() or any(c.isspace() for c in val):
        raise ValueError(_text("identity_uuid_invalid", field_name=field_name, val=val))
    if "/" in val or "\\" in val or ".." in val:
        raise ValueError(_text("identity_uuid_traversal", field_name=field_name, val=val))
    if len(val) != 32 or "-" in val or val != val.lower():
        raise ValueError(_text("identity_uuid_invalid", field_name=field_name, val=val))
    try:
        parsed = uuid.UUID(hex=val)
        if parsed.hex != val:
            raise ValueError
    except Exception as err:
        raise ValueError(_text("identity_uuid_invalid", field_name=field_name, val=val)) from err
    return val


AI_MENTION_NAMES = {
    "Antigravity": "antigravity 안티그래비티 안티그라비티 안티그래 안티 anti agy 에이지 안티야 안티님 안티봇 안티짱 안티코드 안티양 안티군 앤티 안티아 안티씨 안티선생 안티선생님 antigravity봇".split(),
    "Claude": "claude 클로드 클로 clo cla 클로디 클로드야 클로드님 클로봇 클로드코드 클로드짱 클로드군 클로드양 클로드씨 클로드선생 클로드선생님 claude봇".split(),
    "Grok": "grok 그록".split(),
    "Codex": "codex 코덱스 코덱 코덱시 cod cdx gpt 지피티 코덱스야 코덱스님 코덱봇 코덱스코드 코덱스짱 코덱군 코덱양 코덱씨 코덱선생 codex봇".split(),
}


_MENTION_TOKEN = r"@([^\s@(),.:;!?]+)(?:\(([^()\r\n]+)\))?"


def ai_mentions(text):
    aliases = {name: ai for ai, names in AI_MENTION_NAMES.items() for name in names}
    mentions = []
    for run in re.finditer(r"(?<![\w@])(?:" + _MENTION_TOKEN + r")+", text or ""):
        for match in re.finditer(_MENTION_TOKEN, run.group(0)):
            ai = aliases.get(match.group(1).lower())
            if ai:
                mentions.append((ai, match.group(2)))
    return mentions


