# -*- coding: utf-8 -*-
from __future__ import annotations

from datetime import datetime, timezone, timedelta
import math
import re
from typing import List, Optional, Tuple
import zoneinfo

from .common import parse_timestamp
from .models import UsageWindow
from .parse_helpers import _window_status, match_model_limit_group


ENGLISH_MONTHS = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}


CLAUDE_LINE_RE = re.compile(
    r"^\s*(?P<label>[^:]+?)\s*:\s*(?P<percent>[0-9]+(?:\.[0-9]+)?|\d+)%\s*used(?:\s*\u00b7\s*(?!resets\b)[^\u00b7]*?)*(?:\s*[\u00b7\-\,\.]?\s*resets\s*(?P<reset>.+?))?\s*$",
    re.IGNORECASE,
)


CLAUDE_RESET_RE = re.compile(
    r"^\s*(?P<month>[a-zA-Z]+)\s+(?P<day>\d{1,2})(?:,?\s+(?P<year>\d{4}))?,?\s+(?P<hour>\d{1,2})(?::(?P<min>\d{2}))?\s*(?P<ampm>am|pm)(?:\s*\((?P<tz>[^)]+)\))?\s*$",
    re.IGNORECASE,
)


def create_tz_datetime_fail_closed(
    year: int, month: int, day: int, hour: int, minute: int, tz: zoneinfo.ZoneInfo
) -> Optional[datetime]:
    try:
        dt0 = datetime(year, month, day, hour, minute, fold=0, tzinfo=tz)
        dt1 = datetime(year, month, day, hour, minute, fold=1, tzinfo=tz)
        if dt0.utcoffset() != dt1.utcoffset():
            return None
        utc = dt0.astimezone(timezone.utc)
        back = utc.astimezone(tz)
        if (back.year, back.month, back.day, back.hour, back.minute) != (year, month, day, hour, minute):
            return None
        return utc
    except Exception:
        return None


def parse_claude_reset_time(
    reset_str: str, observed_at: datetime, duration_mins: int
) -> Tuple[Optional[datetime], str]:
    m = CLAUDE_RESET_RE.match(reset_str.strip())
    if not m:
        return None, "invalid"

    month_name = m.group("month").lower()
    if month_name not in ENGLISH_MONTHS:
        return None, "invalid"
    month = ENGLISH_MONTHS[month_name]

    try:
        day = int(m.group("day"))
        hour12 = int(m.group("hour"))
        min_str = m.group("min")
        minute = int(min_str) if min_str is not None else 0
        ampm = m.group("ampm").lower()
    except (ValueError, TypeError):
        return None, "invalid"

    if not (1 <= day <= 31) or not (1 <= hour12 <= 12) or not (0 <= minute <= 59):
        return None, "invalid"

    hour24 = (hour12 % 12) + (12 if ampm == "pm" else 0)

    tz_str = m.group("tz")
    if not tz_str:
        return None, "invalid"

    try:
        tz = zoneinfo.ZoneInfo(tz_str.strip())
    except Exception:
        return None, "invalid"

    local_observed = observed_at.astimezone(tz)
    if m.group("year"):
        year = int(m.group("year"))
    elif local_observed.month == 12 and month == 1:
        year = local_observed.year + 1
    elif local_observed.month == 1 and month == 12:
        year = local_observed.year - 1
    else:
        year = local_observed.year

    dt_utc = create_tz_datetime_fail_closed(year, month, day, hour24, minute, tz)
    if dt_utc is None:
        return None, "invalid"

    if dt_utc <= observed_at:
        return dt_utc, "expired"

    max_horizon = timedelta(minutes=duration_mins) if duration_mins > 0 else timedelta(days=7)

    if dt_utc > observed_at + max_horizon:
        return None, "invalid"

    return dt_utc, "fresh"


def parse_claude_limits(info: dict, observed_at: datetime) -> List[UsageWindow]:
    data = info.get("unifiedWindows")
    if not isinstance(data, dict):
        return []
    windows = []
    for key, bucket, duration in (("five_hour", "claude_session", 300), ("seven_day", "claude_weekly", 10080)):
        item = data.get(key)
        if not isinstance(item, dict):
            return []
        ratio = item.get("utilization")
        reset = item.get("resetsAt")
        if type(ratio) not in (int, float) or not 0 <= ratio <= 1 or type(reset) not in (int, float):
            return []
        resets_at = parse_timestamp(reset)
        if resets_at is None:
            return []
        used = ratio * 100
        windows.append(UsageWindow(bucket, duration, used, 100 - used, resets_at=resets_at,
                                   observed_at=observed_at, group="Claude Models",
                                   source_path=f"unifiedWindows.{key}"))
    return windows


def parse_claude_usage_text(text: str, observed_at: datetime) -> List[UsageWindow]:
    windows: List[UsageWindow] = []
    if not isinstance(text, str):
        return windows

    for raw_line in text.strip().splitlines():
        line = raw_line.strip()
        if not line:
            continue
        m = CLAUDE_LINE_RE.match(line)
        if not m:
            continue

        label = m.group("label").strip()
        pct_str = m.group("percent")
        reset_str = m.group("reset")

        try:
            pct_val = float(pct_str)
            if not math.isfinite(pct_val) or not (0.0 <= pct_val <= 100.0):
                pct_val = None
        except (ValueError, TypeError, OverflowError):
            pct_val = None

        if pct_val is None:
            used_percent = None
            remaining_percent = None
            pct_status = "invalid"
        else:
            used_percent = pct_val
            remaining_percent = round(max(0.0, 100.0 - pct_val), 4)
            pct_status = "fresh"

        label_lower = label.lower()
        detail_only = False
        group = "Claude Models"
        if re.fullmatch(r"(?:current\s+)?(?:session|5[-\s]?h(?:our)?(?:\s+(?:limit|session))?)", label_lower):
            bucket_id = "claude_session"
            duration_mins = 300
        elif label_lower == "current week (all models)":
            bucket_id = "claude_weekly"
            duration_mins = 10080
        elif "week" in label_lower:
            bucket_id = f"claude_{re.sub(r'[^a-zA-Z0-9_]+', '_', label_lower)}"
            duration_mins = 10080
            paren_match = re.search(r"\(([^()]+)\)\s*$", label)
            matched_group = match_model_limit_group("Claude", paren_match.group(1)) if paren_match else None
            if matched_group:
                group = matched_group["label"]
            else:
                detail_only = True
        else:
            bucket_id = f"claude_{re.sub(r'[^a-zA-Z0-9_]+', '_', label_lower)}"
            duration_mins = 0
            detail_only = True

        if reset_str is None:
            resets_at, reset_status = None, "fresh"
        else:
            resets_at, reset_status = parse_claude_reset_time(reset_str.strip(), observed_at, duration_mins)

        windows.append(
            UsageWindow(
                bucket_id=bucket_id,
                duration_mins=duration_mins,
                used_percent=used_percent,
                remaining_percent=remaining_percent,
                model=None,
                resets_at=resets_at,
                observed_at=observed_at,
                status=_window_status(pct_status, reset_status),
                source_path=f"claude_cli.{bucket_id}",
                name=label,
                group=group,
                detail_only=detail_only,
            )
        )

    return windows
