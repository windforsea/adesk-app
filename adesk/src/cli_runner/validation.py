# -*- coding: utf-8 -*-
from __future__ import annotations

from ..texts import server_text
import re

from ..identity import validate_agent_id as _validate_agent_id
from ..identity import validate_uuid_hex as _validate_uuid_hex


def resolve_effective_model(model: str, effort: str) -> str:
    if model.lower().startswith("gemini-"):
        match = re.search(r"-(low|medium|high|xhigh|max)$", model, re.IGNORECASE)
        if match:
            existing_suffix = match.group(1).lower()
            if effort.lower() != existing_suffix:
                raise ValueError(
                    server_text(None, "cli_model_effort_conflict", suffix=existing_suffix, effort=effort) +
                    f"model={model!r}, effort={effort!r}"
                )
            return model
        return f"{model}-{effort}"
    return model
