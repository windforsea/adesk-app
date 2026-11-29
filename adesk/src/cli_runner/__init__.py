# -*- coding: utf-8 -*-
from __future__ import annotations

from .capabilities import (
    check_antigravity_capability,
    check_claude_capability,
    check_codex_capability,
    find_codex_executable,
)
from .conversation import ConversationMixin, SessionResumeError
from .core import RunnerCore
from .defaults import (
    DEFAULT_ENGINE_EFFORTS,
    DEFAULT_ENGINE_MODELS,
    DEFAULT_TIMEOUT_SECONDS,
)
from .discovery import DiscoveryMixin
from .live_input import DeliveryResult, InterruptResult, LiveInputMixin
from .process import ProcessMixin
from .progress import (
    PROGRESS_MAX_CHARS,
    PROGRESS_MAX_COUNT,
    ClaudeProgressTracker,
    CodexProgressTracker,
    extract_claude_message,
)
from .task_run import TaskRunMixin
from .validation import resolve_effective_model, _validate_agent_id, _validate_uuid_hex


class CliRunner(DiscoveryMixin, ConversationMixin, TaskRunMixin, LiveInputMixin, ProcessMixin, RunnerCore):
    pass


__all__ = [
    "CliRunner",
    "DeliveryResult",
    "InterruptResult",
    "SessionResumeError",
    "ClaudeProgressTracker",
    "CodexProgressTracker",
    "DEFAULT_ENGINE_EFFORTS",
    "DEFAULT_ENGINE_MODELS",
    "DEFAULT_TIMEOUT_SECONDS",
    "PROGRESS_MAX_CHARS",
    "PROGRESS_MAX_COUNT",
    "check_antigravity_capability",
    "check_claude_capability",
    "check_codex_capability",
    "find_codex_executable",
    "resolve_effective_model",
    "_validate_agent_id",
    "_validate_uuid_hex",
    "extract_claude_message",
]
