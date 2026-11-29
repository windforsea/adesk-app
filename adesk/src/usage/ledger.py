from __future__ import annotations

from .pricing import normalize_usage, reasoning_tokens


def _usage_call(engine, model, usage, called_at, effort=None) -> dict:
    tokens = normalize_usage(engine, usage)
    tokens["reasoning"] = reasoning_tokens(engine, usage)
    return dict(model=model, effort=effort, called_at=called_at, tokens=tokens,
                max_request_input=usage.get("max_request_input"), session=usage.get("session_id"))
