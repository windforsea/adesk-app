REMOVED_INPUT_KEYS = ("participants", "max_turns", "target")
REMOVED_BLOCK_NAMES = (
    "status", "desk", "git",
    "structure", "common_rules", "skills", "chat_guide", "applicant_guide", "task_guide", "marker_format",
)


def message(value):
    payload = value.get("input_payload")
    if isinstance(payload, dict):
        for key in REMOVED_INPUT_KEYS:
            payload.pop(key, None)
    if "deliveries" in value:
        value.pop("delivery", None)
    return value


def _clean_record(record):
    blocks = record.get("blocks") if isinstance(record, dict) else None
    if isinstance(blocks, dict):
        for name in REMOVED_BLOCK_NAMES:
            blocks.pop(name, None)


def room(value):
    sessions = value.get("chat_sessions")
    if isinstance(sessions, dict):
        for record in sessions.values():
            _clean_record(record)
    others = value.get("chat_sessions_other")
    if isinstance(others, dict):
        for records in others.values():
            if isinstance(records, dict):
                for record in records.values():
                    _clean_record(record)
    return value
