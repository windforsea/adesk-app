# -*- coding: utf-8 -*-
from __future__ import annotations

from datetime import datetime, timedelta
from typing import List, Optional

from .common import (
    RING_DURATION_INNER,
    RING_DURATION_OUTER,
    STALE_THRESHOLD_SECONDS,
    format_kst,
    to_iso_utc,
    utc_now,
)

ANTIGRAVITY_COMMON_GROUP = "gemini models"


def _is_antigravity_common_group(group: Optional[str]) -> bool:
    if not isinstance(group, str):
        return False
    return " ".join(group.split()).lower() == ANTIGRAVITY_COMMON_GROUP


def match_window(windows, duration, duration_of=lambda window: window.duration_mins):
    matches = [window for window in windows if duration_of(window) == duration]
    if len(matches) == 1:
        return matches[0], None
    return None, "ambiguous" if matches else "unavailable"


def _null_ring(duration: int, status: str) -> dict:
    return {
        "duration_mins": duration,
        "has_data": False,
        "status": status,
        "remaining_percent": None,
        "used_percent": None,
        "resets_at": None,
        "resets_at_kst": None,
        "is_exceeded": False,
        "is_ambiguous": False,
        "is_null": True,
    }


class UsageWindow:

    def __init__(
        self,
        bucket_id: str,
        duration_mins: int,
        used_percent: Optional[float] = None,
        remaining_percent: Optional[float] = None,
        model: Optional[str] = None,
        resets_at: Optional[datetime] = None,
        observed_at: Optional[datetime] = None,
        status: str = "fresh",
        source_path: str = "",
        name: Optional[str] = None,
        group: Optional[str] = None,
        detail_only: bool = False,
    ):
        self.bucket_id = str(bucket_id)
        self.duration_mins = int(duration_mins)
        self.used_percent = float(used_percent) if used_percent is not None else None
        self.remaining_percent = float(remaining_percent) if remaining_percent is not None else None
        self.model = str(model) if model else None
        self.resets_at = resets_at
        self.observed_at = observed_at or utc_now()
        self.status = status
        self.source_path = str(source_path)
        self.name = str(name) if name is not None else None
        self.group = str(group) if group is not None else None
        self.detail_only = bool(detail_only)

    def roll_over(self, now: datetime) -> None:
        if not self.resets_at or now < self.resets_at:
            return
        self.used_percent = 0.0
        self.remaining_percent = 100.0
        if self.duration_mins >= RING_DURATION_INNER:
            step = timedelta(minutes=self.duration_mins)
            self.resets_at += step * ((now - self.resets_at) // step + 1)
        else:
            self.resets_at = None

    def evaluate_status(self, now: Optional[datetime] = None) -> str:
        if self.status in ("invalid", "unavailable", "ambiguous"):
            return self.status
        ref = now or utc_now()
        self.roll_over(ref)
        if self.observed_at and (ref - self.observed_at).total_seconds() > STALE_THRESHOLD_SECONDS:
            self.status = "stale"
            return "stale"
        return self.status

    def to_dict(self) -> dict:
        self.evaluate_status()
        return {
            "bucket_id": self.bucket_id,
            "duration_mins": self.duration_mins,
            "name": self.name,
            "group": self.group,
            "detail_only": self.detail_only,
            "model": self.model,
            "used_percent": self.used_percent,
            "remaining_percent": self.remaining_percent,
            "resets_at": to_iso_utc(self.resets_at),
            "resets_at_kst": format_kst(self.resets_at) if self.resets_at else None,
            "observed_at": to_iso_utc(self.observed_at),
            "observed_at_kst": format_kst(self.observed_at),
            "status": self.status,
            "source_path": self.source_path,
        }


class ProviderUsageSnapshot:

    def __init__(
        self,
        provider: str,
        installed: bool,
        discovery_at: Optional[datetime] = None,
        source: str = "",
        collection_status: str = "unavailable",
        observed_at: Optional[datetime] = None,
        error_code: Optional[str] = None,
        account_scope: Optional[str] = None,
        windows: Optional[List[UsageWindow]] = None,
        reset_credits: Optional[dict] = None,
    ):
        self.provider = str(provider)
        self.installed = bool(installed)
        self.discovery_at = discovery_at or utc_now()
        self.source = str(source)
        self.collection_status = str(collection_status)
        self.observed_at = observed_at
        self.error_code = str(error_code) if error_code else None
        self.account_scope = str(account_scope) if account_scope else None
        self.windows = windows or []
        self.reset_credits = reset_credits

    def get_ring_data(self, target_duration: int) -> dict:
        candidates = [w for w in self.windows if not getattr(w, "detail_only", False)]
        has_window = any(w.duration_mins == target_duration for w in candidates)
        if not has_window or not self.installed or self.collection_status in ("unsupported", "unavailable"):
            return _null_ring(target_duration, "unavailable" if has_window else self.collection_status)

        if self.provider == "Antigravity":
            candidates = [w for w in candidates if _is_antigravity_common_group(w.group)]
        else:
            from .parse_helpers import match_model_limit_group
            candidates = [
                w for w in candidates
                if not (w.group and match_model_limit_group(self.provider, w.group))
            ]

        w, status = match_window(candidates, target_duration)
        if status == "unavailable":
            return _null_ring(target_duration, status)
        if status == "ambiguous":
            matches = [c for c in candidates if c.duration_mins == target_duration]
            return dict(_null_ring(target_duration, status), has_data=True, is_null=False, is_ambiguous=True,
                        is_exceeded=any(c.used_percent is not None and c.used_percent > 100 for c in matches))

        w.evaluate_status()
        if w.status in ("invalid", "unavailable"):
            return _null_ring(target_duration, w.status)

        return {
            "duration_mins": target_duration,
            "has_data": True,
            "status": w.status,
            "remaining_percent": w.remaining_percent,
            "used_percent": w.used_percent,
            "resets_at": to_iso_utc(w.resets_at),
            "resets_at_kst": format_kst(w.resets_at) if w.resets_at else None,
            "is_exceeded": w.used_percent is not None and w.used_percent > 100.0,
            "is_ambiguous": w.status == "ambiguous",
            "is_null": w.remaining_percent is None,
            "observed_at": to_iso_utc(w.observed_at),
        }

    def to_dict(self) -> dict:
        now = utc_now()
        for w in self.windows:
            w.evaluate_status(now)
        return {
            "provider": self.provider,
            "installed": self.installed,
            "discovery_at": to_iso_utc(self.discovery_at),
            "source": self.source,
            "collection_status": self.collection_status,
            "observed_at": to_iso_utc(self.observed_at),
            "observed_at_kst": format_kst(self.observed_at) if self.observed_at else None,
            "error_code": self.error_code,
            "account_scope": self.account_scope,
            "windows": [w.to_dict() for w in self.windows],
            "rings": {
                "outer": self.get_ring_data(RING_DURATION_OUTER),
                "inner": self.get_ring_data(RING_DURATION_INNER),
            },
            "usage_groups": self._usage_groups(),
            "reset_credits": None if self.reset_credits is None else {
                "available_count": self.reset_credits["available_count"],
                "earliest_expires_at": to_iso_utc(self.reset_credits.get("earliest_expires_at")),
            },
        }

    def _usage_groups(self):
        from .parse_helpers import provider_usage_groups
        return provider_usage_groups(self.provider, [w.to_dict() for w in self.windows])
