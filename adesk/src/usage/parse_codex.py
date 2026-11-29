# -*- coding: utf-8 -*-
from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from .models import UsageWindow
from .parse_helpers import _parse_duration, _parse_percent, _parse_reset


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

                dur_raw = sub_obj.get("windowDurationMins") if sub_obj.get("windowDurationMins") is not None else sub_obj.get("durationMins")
                dur_val, dur_status = _parse_duration(dur_raw)

                used_raw = sub_obj.get("usedPercent") if sub_obj.get("usedPercent") is not None else sub_obj.get("used_percent")
                used_val, rem_val, pct_status = _parse_percent(used_raw)

                reset_raw = sub_obj.get("resetsAt") if sub_obj.get("resetsAt") is not None else (
                    sub_obj.get("resetAt") if sub_obj.get("resetAt") is not None else sub_obj.get("reset_time")
                )
                resets_at, reset_status = _parse_reset(reset_raw)

                if dur_status == "invalid" or pct_status == "invalid" or reset_status == "invalid":
                    status = "invalid"
                elif dur_status == "unavailable" or pct_status == "unavailable":
                    status = "unavailable"
                else:
                    status = "fresh"

                duration_mins = dur_val if dur_val is not None else 0
                windows.append(UsageWindow(
                    bucket_id=sub_bucket_id,
                    duration_mins=duration_mins,
                    used_percent=used_val,
                    remaining_percent=rem_val,
                    model=sub_model,
                    resets_at=resets_at,
                    observed_at=observed_at,
                    status=status,
                    source_path=sub_path,
                ))
        else:
            model = limit_obj.get("model") or limit_obj.get("modelName")
            dur_raw = limit_obj.get("windowDurationMins") if limit_obj.get("windowDurationMins") is not None else limit_obj.get("durationMins")
            dur_val, dur_status = _parse_duration(dur_raw)

            used_raw = limit_obj.get("usedPercent") if limit_obj.get("usedPercent") is not None else limit_obj.get("used_percent")
            used_val, rem_val, pct_status = _parse_percent(used_raw)

            reset_raw = limit_obj.get("resetsAt") if limit_obj.get("resetsAt") is not None else (
                limit_obj.get("resetAt") if limit_obj.get("resetAt") is not None else limit_obj.get("reset_time")
            )
            resets_at, reset_status = _parse_reset(reset_raw)

            if dur_status == "invalid" or pct_status == "invalid" or reset_status == "invalid":
                status = "invalid"
            elif dur_status == "unavailable" or pct_status == "unavailable":
                status = "unavailable"
            else:
                status = "fresh"

            duration_mins = dur_val if dur_val is not None else 0
            windows.append(UsageWindow(
                bucket_id=limit_id,
                duration_mins=duration_mins,
                used_percent=used_val,
                remaining_percent=rem_val,
                model=model,
                resets_at=resets_at,
                observed_at=observed_at,
                status=status,
                source_path=path,
            ))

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
