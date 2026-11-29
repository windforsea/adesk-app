# -*- coding: utf-8 -*-
from __future__ import annotations

from importlib import import_module

from .basics import KST, format_created_at, now_iso, new_uuid

_LAZY_EXPORTS = {
    "ai_mentions": ("..identity", "ai_mentions"),
    "is_human_message": ("..message_rules", "is_human_message"),
    "split_target_sections": (".discussion_text", "split_target_sections"),
    "extract_revision": (".discussion_text", "extract_revision"),
    "extract_disputed_lines": (".discussion_text", "extract_disputed_lines"),
    "ConversationEngine": (".engine", "ConversationEngine"),
    "resolve_mentions": (".mentions", "resolve_mentions"),
    "agent_profiles": (".mentions", "agent_profiles"),
}

__all__ = [
    "ConversationEngine", "KST", "format_created_at",
    "split_target_sections", "extract_revision", "extract_disputed_lines", "resolve_mentions", "agent_profiles",
    "is_human_message", "ai_mentions",
]


def __getattr__(name: str):
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    value = getattr(import_module(module_name, __name__), attr_name)
    globals()[name] = value
    return value
