# -*- coding: utf-8 -*-
from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from .models import UsageWindow
from .parse_helpers import _parse_duration, _parse_percent, _parse_reset


def _first_present(data: dict, *keys: str):
    for key in keys:
        value = data.get(key)
        if value is not None:
            return value
    return None


def _parse_window(data: dict, bucket_id: str, path: str, model, observed_at: datetime) -> UsageWindow:
    duration, dur_status = _parse_duration(_first_present(data, "windowDurationMins", "durationMins"))
    used, remaining, pct_status = _parse_percent(_first_present(data, "usedPercent", "used_percent"))
    resets_at, reset_status = _parse_reset(_first_present(data, "resetsAt", "resetAt", "reset_time"))

    if "invalid" in (dur_status, pct_status, reset_status):
        status = "invalid"
    elif "unavailable" in (dur_status, pct_status):
        status = "unavailable"
    else:
        status = "fresh"

    return UsageWindow(
        bucket_id=bucket_id,
        duration_mins=duration if duration is not None else 0,
        used_percent=used,
        remaining_percent=remaining,
        model=model,
        resets_at=resets_at,
        observed_at=observed_at,
        status=status,
        source_path=path,
    )


def parse_codex_rate_limits_payload(data: dict, observed_at: datetime) -> List[UsageWindow]:
    windows: List[UsageWindow] = []
    if not isinstance(data, dict):
        return windows

    seen_limit_ids = set()
    items = []

    if isinstance(data.get("rateLimitsByLimitId"), dict):
        for limit_id, limit_obj in data["rateLimitsByLimitId"].items():
            if isinstance(limit_obj, dict):
                lid = str(limit_id)
                seen_limit_ids.add(lid)
                items.append((lid, limit_obj, f"rateLimitsByLimitId.{lid}"))

    if isinstance(data.get("rateLimits"), list):
        for idx, limit_obj in enumerate(data["rateLimits"]):
            if isinstance(limit_obj, dict):
                lid = str(limit_obj.get("limitId") or limit_obj.get("id") or f"limit_{idx}")
                if lid not in seen_limit_ids:
                    seen_limit_ids.add(lid)
                    items.append((lid, limit_obj, f"rateLimits[{idx}]"))
    elif isinstance(data.get("rateLimits"), dict):
        limit_obj = data["rateLimits"]
        lid = str(limit_obj.get("limitId") or limit_obj.get("id") or "default")
        if lid not in seen_limit_ids:
            seen_limit_ids.add(lid)
            items.append((lid, limit_obj, "rateLimits"))

    for limit_id, limit_obj, path in items:
        nested_candidates = []
        for k in ("primary", "secondary"):
            if isinstance(limit_obj.get(k), dict):
                nested_candidates.append((k, limit_obj[k]))

        if nested_candidates:
            for sub_key, sub_obj in nested_candidates:
                sub_path = f"{path}.{sub_key}"
                sub_bucket_id = f"{limit_id}:{sub_key}"
                sub_model = sub_obj.get("model") or sub_obj.get("modelName") or limit_obj.get("model") or limit_obj.get("modelName")

                windows.append(_parse_window(sub_obj, sub_bucket_id, sub_path, sub_model, observed_at))
        else:
            model = limit_obj.get("model") or limit_obj.get("modelName")
            windows.append(_parse_window(limit_obj, limit_id, path, model, observed_at))

    return windows


def parse_codex_reset_credits(data: dict, observed_at: datetime) -> Optional[dict]:
    if not isinstance(data, dict):
        return None
    reset = data.get("rateLimitResetCredits")
    if not isinstance(reset, dict):
        return None
    count = reset.get("availableCount")
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        return None
    earliest: Optional[datetime] = None
    credits = reset.get("credits")
    if isinstance(credits, list):
        for credit in credits:
            if not isinstance(credit, dict) or credit.get("status") != "available":
                continue
            expires_at, _ = _parse_reset(credit.get("expiresAt"))
            if expires_at is None or expires_at <= observed_at:
                continue
            if earliest is None or expires_at < earliest:
                earliest = expires_at
    return {"available_count": count, "earliest_expires_at": earliest}
