from ..texts import server_text
from copy import deepcopy
from datetime import datetime, timezone

from ..cli_runner import claude_api_billing
from ..identity import CLI_PROVIDERS
from ..storage.store_settings import is_finite_number
from ..usage.common import parse_timestamp
from ..usage.parse_helpers import dedicated_usage_spec, select_usage_group, usage_group_key, usage_window_key
from .model_bench import DEFAULT_COST_TOLERANCE, cost_j_reason, rank_cost_candidates, surplus_factor


DEFAULT_THRESHOLDS = {"five_hour": 5, "weekly": 5}
INVALID_WINDOW_STATUSES = {"expired", "invalid", "unavailable", "ambiguous"}


def _stale_note(windows, now):
    stale = [window for window in windows if isinstance(window, dict) and window.get("status") == "stale"]
    if not stale:
        return ""
    observed = [time for time in (parse_timestamp(window.get("observed_at")) for window in stale) if time]
    if not observed:
        return server_text(None, "executor_stale_previous")
    return server_text(None, "executor_stale_minutes", minutes=max(0, int((now - min(observed)).total_seconds() // 60)))


def _usage_note(usage, executor, now):
    remaining = candidate_usage(usage or {}, executor)
    required = remaining.get("required_windows", ("five_hour", "weekly"))
    note = _stale_note([remaining.get(key + "_window") for key in required], now)
    return server_text(None, "executor_usage_note", note=note) if note else ""


def step_continue_usage(usage, executor, five_hour, weekly, *, now=None, settings=None, custom=False):
    if claude_api_billing.ignores_subscription(settings, executor):
        return dict(allowed=True, blocked=False, reason=server_text(settings, "executor_claude_api"), windows=deepcopy(candidate_usage(usage, executor)))
    remaining = candidate_usage(usage, executor)
    now = now if now is not None else datetime.now(timezone.utc)
    reasons, values = [], []
    blocked = bool(remaining.get("unavailable_reason"))
    if blocked:
        reasons.append(remaining["unavailable_reason"])
    for key, label, threshold in (("five_hour", server_text(settings, "executor_window_five_hour"), five_hour),
                                   ("weekly", server_text(settings, "executor_window_weekly"), weekly)):
        if key not in remaining.get("required_windows", ("five_hour", "weekly")):
            continue
        window = remaining.get(key + "_window") or {}
        percent = remaining.get(key)
        reset = window.get("resets_at")
        notes = [text for text in (_stale_note([window], now), server_text(settings, "executor_reset", reset=reset) if reset else "") if text]
        suffix = f" ({', '.join(notes)})" if notes else ""
        if (not window or window.get("status") in INVALID_WINDOW_STATUSES or window.get("has_data") is False
                or not is_finite_number(percent) or not 0 <= percent <= 100):
            reasons.append(server_text(settings, "executor_window_status", label=label, status=window.get("status") or "unavailable",
                                       suffix=suffix))
        else:
            values.append(server_text(settings, "executor_window_value", label=label, percent=percent, threshold=threshold, suffix=suffix))
            if custom and percent == 0:
                blocked = True
                provider = CLI_PROVIDERS.get(executor["cli"], executor["cli"])
                reasons.append(server_text(settings, "chat_usage_exhausted", agent=provider,
                                           limit=f" ({label})", reset=suffix))
            elif percent < threshold:
                blocked = True
                reasons.append(server_text(settings, "executor_window_low", label=label, percent=percent, threshold=threshold,
                                           suffix=suffix))
    return dict(allowed=not reasons, blocked=blocked,
                reason=" · ".join(dict.fromkeys(reasons or values)) or server_text(settings, "executor_usage_split"),
                windows=deepcopy(remaining))


def candidate_usage(usage, candidate):
    cli, model = candidate["cli"], candidate.get("model")
    remaining = usage.get(cli) or {}
    groups = remaining.get("groups") or {}
    name = select_usage_group(cli, model, groups)
    if cli == "agy":
        return groups[name] if name else {}
    spec = dedicated_usage_spec(cli, model)
    if spec is None:
        return remaining
    if name is None:
        if remaining.get("collection_status") == "fresh":
            return dict(remaining, unavailable_reason=server_text(None, "executor_dedicated_missing", label=spec["label"]))
        return remaining
    return _with_dedicated(remaining, groups[name])


def _with_dedicated(general, group):
    combined = {key: value for key, value in general.items() if key != "groups"}
    for key in group.get("required_windows", ()):
        window_key = key + "_window"
        options = []
        for source in (general, group):
            percent = window_percent(source, key)
            window = source.get(window_key) or {}
            status = window.get("status")
            if (status in INVALID_WINDOW_STATUSES or window.get("has_data") is False
                    or percent is None or not 0 <= percent <= 100):
                status = status if status in INVALID_WINDOW_STATUSES else "unavailable"
                combined[key] = None
                combined[window_key] = dict(window, status=status, has_data=False, remaining_percent=None)
                label = server_text(None, "executor_window_" + key)
                combined["unavailable_reason"] = server_text(None, "executor_window_status", label=label,
                                                             status=status, suffix="")
                break
            options.append((percent, window))
        else:
            combined[key], window = min(options, key=lambda item: item[0])
            combined.pop(window_key, None)
            if window:
                combined[window_key] = window
    return combined


def window_percent(remaining, key):
    percent = remaining.get(key)
    if percent is None and isinstance(remaining.get(key + "_window"), dict):
        percent = remaining[key + "_window"].get("remaining_percent")
    return percent if is_finite_number(percent) else None


def is_low_usage(usage, candidate, thresholds=DEFAULT_THRESHOLDS, *, settings=None):
    if claude_api_billing.ignores_subscription(settings, candidate):
        return False
    if not isinstance(candidate, dict) or not isinstance(usage, dict) or not usage:
        return False
    remaining = candidate_usage(usage, candidate)
    required = remaining.get("required_windows", ("five_hour", "weekly"))
    limits = thresholds if isinstance(thresholds, dict) else DEFAULT_THRESHOLDS
    if remaining.get("unavailable_reason"):
        return True
    for key in ("five_hour", "weekly"):
        if key not in required:
            continue
        percent = window_percent(remaining, key)
        limit = limits.get(key, DEFAULT_THRESHOLDS[key])
        if percent is not None and percent <= limit:
            return True
    return False


def _weekly_surplus(remaining, now):
    weekly = remaining.get("weekly_window") or {}
    duration = weekly.get("duration_mins")
    if (not is_finite_number(duration) or duration <= 0
            or weekly.get("status") in INVALID_WINDOW_STATUSES or weekly.get("has_data") is False):
        return None
    percent = window_percent(remaining, "weekly")
    if percent is None or not 0 <= percent <= 100:
        return None
    reset = weekly.get("resets_at")
    try:
        reset = datetime.fromisoformat(reset) if isinstance(reset, str) else reset
        if not isinstance(reset, datetime) or reset.tzinfo is None:
            return None
        minutes = (reset - now).total_seconds() / 60
    except (ValueError, TypeError):
        return None
    if minutes <= 0:
        return None
    return percent - minutes / duration * 100, minutes


def candidate_usage_status(usage, candidate, thresholds=DEFAULT_THRESHOLDS, *, weekly_per_five_hour=None, now=None,
                           floor=None, settings=None):
    remaining = candidate_usage(usage or {}, candidate)
    thresholds = thresholds if isinstance(thresholds, dict) else DEFAULT_THRESHOLDS
    now = now if now is not None else datetime.now(timezone.utc)
    required = remaining.get("required_windows", ("five_hour", "weekly"))
    five_hour = window_percent(remaining, "five_hour") if "five_hour" in required else None
    if (five_hour is None or not 0 <= five_hour <= 100
            or (remaining.get("five_hour_window") or {}).get("status") in INVALID_WINDOW_STATUSES):
        five_hour = 100
    surplus = _weekly_surplus(remaining, now)
    short_limit = floor if floor is not None else thresholds.get("five_hour", DEFAULT_THRESHOLDS["five_hour"])
    excluded = five_hour < short_limit
    available = five_hour
    if surplus is not None:
        weekly = window_percent(remaining, "weekly")
        ratio = (weekly_per_five_hour or {}).get(usage_group_key(candidate, usage))
        available = min(five_hour, weekly / ratio * 100 if ratio is not None else weekly)
        excluded = excluded or (min(five_hour, weekly / ratio * 100) < short_limit if ratio is not None
                                else weekly < thresholds.get("weekly", DEFAULT_THRESHOLDS["weekly"]))
    reason = remaining.get("unavailable_reason")
    excluded = (excluded or bool(reason)) and not claude_api_billing.ignores_subscription(settings, candidate)
    return dict(excluded=excluded, surplus=surplus, remaining=available,
                **({"reason": reason} if reason and excluded else {}))


def _executor(candidate):
    return {key: candidate[key] for key in ("cli", "model", "effort", "context_cap") if key in candidate}


def pick_executor(table, difficulty, usage, thresholds, source, fetched_at=None,
                  *, now=None, candidates=None, weekly_per_five_hour=None, floor=None, settings=None):
    row = (table.get(difficulty) or {}) if isinstance(table, dict) else {}
    first, second = deepcopy(row.get("first")), deepcopy(row.get("second"))
    thresholds = thresholds if isinstance(thresholds, dict) else DEFAULT_THRESHOLDS
    now = now if now is not None else datetime.now(timezone.utc)
    candidates = (candidates if candidates is not None else row.get("candidates")) if source == "벤치 추천" else None
    chosen = None
    parts = []
    if candidates is not None:
        eligible, factors, unknown, excluded_reasons = [], {}, set(), []
        for candidate in candidates:
            status = candidate_usage_status(usage, candidate, thresholds,
                                            weekly_per_five_hour=weekly_per_five_hour, now=now, floor=floor, settings=settings)
            surplus = status["surplus"]
            window_key = usage_window_key(candidate, usage)
            if status.get("reason") and status["reason"] not in excluded_reasons:
                excluded_reasons.append(status["reason"])
            if not status["excluded"]:
                eligible.append(candidate)
                if surplus is None:
                    factors[window_key] = 1
                    unknown.add(window_key)
                else:
                    weekly = window_percent(candidate_usage(usage or {}, candidate), "weekly")
                    factors[window_key] = surplus_factor(weekly, weekly - surplus[0])
        ranked_first, ranked_second = rank_cost_candidates(
            eligible, row.get("minimum"), row.get("floor"),
            row.get("cost_tolerance", DEFAULT_COST_TOLERANCE), factors, usage=usage)
        first = deepcopy(_executor(ranked_first[0])) if ranked_first else None
        second = deepcopy(_executor(ranked_second[0])) if ranked_second else None
        if first is None:
            chosen = "direct"
            parts.append(server_text(None, "executor_no_recommendation") if candidates and not eligible else server_text(None, "executor_none_for_difficulty"))
            parts.extend(excluded_reasons)
        else:
            parts.append(cost_j_reason(ranked_first[1]))
            if usage_window_key(first, usage) in unknown:
                parts.append(server_text(None, "executor_usage_unknown"))
            parts.append(_usage_note(usage, first, now))
            parts.append(server_text(None, "executor_first"))
            chosen = "first"
    elif first is None:
        parts.append(server_text(None, "executor_none_for_difficulty"))
    else:
        remaining = candidate_usage(usage, first)
        if window_percent(remaining, "five_hour") is None and window_percent(remaining, "weekly") is None:
            parts.append(server_text(None, "executor_usage_unknown"))
        low = is_low_usage(usage, first, thresholds, settings=settings)
        chosen = "second" if low and second is not None else "first"
        parts.append(_usage_note(usage, second if chosen == "second" else first, now))
        parts.append(server_text(None, "executor_second") if chosen == "second" else server_text(None, "executor_first"))
    return dict(difficulty=difficulty, first=first, second=second, chosen=chosen,
                reason=" · ".join(part for part in parts if part), source=source, fetched_at=fetched_at)
