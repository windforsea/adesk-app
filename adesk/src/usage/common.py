# -*- coding: utf-8 -*-
from __future__ import annotations

from ..texts import server_text
import math
from datetime import datetime, timezone, timedelta
from typing import Any, Optional


STALE_THRESHOLD_SECONDS = 600


RING_DURATION_OUTER = 300


RING_DURATION_INNER = 10080


def normalize_group_name(name: Optional[str]) -> str:
    if not isinstance(name, str):
        return ""
    return " ".join(name.split()).lower()


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def to_iso_utc(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.isoformat()


def parse_timestamp(value: Any) -> Optional[datetime]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            if not math.isfinite(value):
                return None
            return datetime.fromtimestamp(value, tz=timezone.utc)
        except (OverflowError, ValueError, OSError):
            return None
    if isinstance(value, str):
        trimmed = value.strip()
        if not trimmed:
            return None
        try:
            epoch = float(trimmed)
            if math.isnan(epoch) or math.isinf(epoch):
                return None
            return datetime.fromtimestamp(epoch, tz=timezone.utc)
        except (ValueError, OverflowError, OSError):
            pass
        try:
            dt = datetime.fromisoformat(trimmed.replace("Z", "+00:00"))
            if dt.tzinfo is None or dt.tzinfo.utcoffset(dt) is None:
                return None
            return dt.astimezone(timezone.utc)
        except (ValueError, TypeError, OverflowError):
            return None
    return None


def format_kst(iso_or_dt: Any) -> str:
    dt: Optional[datetime] = None
    if isinstance(iso_or_dt, datetime):
        dt = iso_or_dt
    elif isinstance(iso_or_dt, str):
        dt = parse_timestamp(iso_or_dt)
    if dt is None:
        return server_text(None, "usage_unavailable")
    kst_tz = timezone(timedelta(hours=9))
    kst_dt = dt.astimezone(kst_tz)
    return kst_dt.strftime("%Y-%m-%d %H:%M KST")
