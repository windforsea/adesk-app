REMOVED_INPUT_KEYS = ("participants", "max_turns", "target")
REMOVED_BLOCK_NAMES = ("status", "desk", "git")


def message(value):
    payload = value.get("input_payload")
    if isinstance(payload, dict):
        for key in REMOVED_INPUT_KEYS:
            payload.pop(key, None)
    if "deliveries" in value:
        value.pop("delivery", None)
    return value


def room(value):
    sessions = value.get("chat_sessions")
    if isinstance(sessions, dict):
        for record in sessions.values():
            blocks = record.get("blocks") if isinstance(record, dict) else None
            if isinstance(blocks, dict):
                for name in REMOVED_BLOCK_NAMES:
                    blocks.pop(name, None)
    return value
