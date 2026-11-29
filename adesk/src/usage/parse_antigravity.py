# -*- coding: utf-8 -*-
from __future__ import annotations

from datetime import datetime
import math
from typing import List, Optional, Tuple

from .models import UsageWindow
from .parse_helpers import _parse_reset


def parse_antigravity_usage_payload(
    data: dict, observed_at: datetime
) -> Tuple[str, List[UsageWindow], Optional[str]]:
    windows: List[UsageWindow] = []
    if not isinstance(data, dict):
        return "error", [], "ANTIGRAVITY_INVALID_JSON"

    if data.get("status") != "SUCCESS":
        return "error", [], "ANTIGRAVITY_STATUS_NOT_SUCCESS"

    num_turns = data.get("num_turns")
    if type(num_turns) is not int or num_turns != 0:
        return "error", [], "ANTIGRAVITY_NONZERO_TURNS"

    cmd = data.get("command")
    if not isinstance(cmd, dict) or cmd.get("name") != "usage":
        return "error", [], "ANTIGRAVITY_COMMAND_NOT_USAGE"

    cmd_data = cmd.get("data")
    if not isinstance(cmd_data, dict):
        return "error", [], "ANTIGRAVITY_MISSING_DATA"

    groups = cmd_data.get("groups")
    if not isinstance(groups, list):
        return "error", [], "ANTIGRAVITY_MISSING_GROUPS"

    for group in groups:
        if not isinstance(group, dict):
            continue
        group_name = str(group.get("name") or "Unknown Group")
        buckets = group.get("buckets")
        if not isinstance(buckets, list):
            continue

        for bucket in buckets:
            if not isinstance(bucket, dict):
                continue

            bucket_id = str(bucket.get("id") or bucket.get("name") or f"{group_name}:{len(windows)}")
            name = str(bucket.get("name") or bucket_id)
            win_type = bucket.get("window")

            if win_type == "weekly":
                duration_mins = 10080
                win_status = "fresh"
            elif win_type == "5h":
                duration_mins = 300
                win_status = "fresh"
            else:
                duration_mins = 0
                win_status = "unavailable"

            frac_raw = bucket.get("remaining_fraction")
            if (
                frac_raw is None
                or isinstance(frac_raw, bool)
                or not isinstance(frac_raw, (int, float))
                or not math.isfinite(frac_raw)
                or not (0.0 <= frac_raw <= 1.0)
            ):
                used_val = None
                rem_val = None
                pct_status = "invalid" if frac_raw is not None else "unavailable"
            else:
                rem_val = round(float(frac_raw) * 100.0, 4)
                used_val = round(max(0.0, 100.0 - rem_val), 4)
                pct_status = "fresh"

            reset_raw = bucket.get("reset_time")
            resets_at, reset_status = _parse_reset(reset_raw)

            if pct_status == "invalid" or reset_status == "invalid":
                status = "invalid"
            elif pct_status == "unavailable" or win_status == "unavailable":
                status = "unavailable"
            else:
                status = "fresh"

            windows.append(
                UsageWindow(
                    bucket_id=bucket_id,
                    duration_mins=duration_mins,
                    used_percent=used_val,
                    remaining_percent=rem_val,
                    model=None,
                    resets_at=resets_at,
                    observed_at=observed_at,
                    status=status,
                    source_path=f"groups.{group_name}.{bucket_id}",
                    name=name,
                    group=group_name,
                )
            )

    return "fresh", windows, None
