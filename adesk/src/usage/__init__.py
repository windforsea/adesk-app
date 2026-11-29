# -*- coding: utf-8 -*-
from __future__ import annotations

from .collectors import CollectorsMixin, _get_executable_signature
from .common import (
    RING_DURATION_INNER,
    RING_DURATION_OUTER,
    STALE_THRESHOLD_SECONDS,
    format_kst,
    parse_timestamp,
    to_iso_utc,
)
from .core import UsageCore
from .models import ProviderUsageSnapshot, UsageWindow
from .parse_antigravity import parse_antigravity_usage_payload
from .parse_claude import (
    CLAUDE_LINE_RE,
    CLAUDE_RESET_RE,
    ENGLISH_MONTHS,
    create_tz_datetime_fail_closed,
    parse_claude_reset_time,
    parse_claude_usage_text,
)
from .parse_codex import parse_codex_rate_limits_payload
from .parse_helpers import _parse_duration, _parse_percent, _parse_reset, matches_antigravity_family
from .snapshots import SnapshotMixin, merge_provider_refresh


class UsageManager(SnapshotMixin, CollectorsMixin, UsageCore):
    pass


__all__ = [
    "CLAUDE_LINE_RE",
    "CLAUDE_RESET_RE",
    "ENGLISH_MONTHS",
    "RING_DURATION_INNER",
    "RING_DURATION_OUTER",
    "STALE_THRESHOLD_SECONDS",
    "ProviderUsageSnapshot",
    "UsageManager",
    "UsageWindow",
    "create_tz_datetime_fail_closed",
    "format_kst",
    "matches_antigravity_family",
    "merge_provider_refresh",
    "parse_antigravity_usage_payload",
    "parse_claude_reset_time",
    "parse_claude_usage_text",
    "parse_codex_rate_limits_payload",
    "parse_timestamp",
    "to_iso_utc",
]
