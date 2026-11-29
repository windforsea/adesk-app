# -*- coding: utf-8 -*-
from __future__ import annotations

from datetime import datetime
import math
from typing import Any, Optional, Tuple

from ..identity import CLI_PROVIDERS
from .common import parse_timestamp
from .models import match_window


MODEL_LIMIT_GROUPS = (
    {
        "provider": "Claude",
        "group_key": "fable",
        "label": "Fable",
        "models": ["claude-fable-5-2"],
        "required_windows": ["weekly"],
    },
)


def _normalize_group_name(name: Optional[str]) -> str:
    if not isinstance(name, str):
        return ""
    return " ".join(name.split()).lower()


def model_limit_groups_for(provider: Optional[str]) -> list[dict]:
    if not isinstance(provider, str):
        return []
    return [
        {
            **entry,
            "models": list(entry["models"]),
            "required_windows": list(entry["required_windows"]),
        }
        for entry in MODEL_LIMIT_GROUPS
        if entry["provider"] == provider
    ]


def match_model_limit_group(provider: Optional[str], name: Optional[str]) -> Optional[dict]:
    norm = _normalize_group_name(name)
    if not norm or not isinstance(provider, str):
        return None
    for entry in MODEL_LIMIT_GROUPS:
        if entry["provider"] != provider:
            continue
        if norm == entry["group_key"] or norm == entry["label"].lower():
            return {
                **entry,
                "models": list(entry["models"]),
                "required_windows": list(entry["required_windows"]),
            }
    return None


def dedicated_usage_spec(cli: Optional[str], model: Optional[str]) -> Optional[dict]:
    provider, model = CLI_PROVIDERS.get(cli), str(model or "").strip().lower()
    return next((entry for entry in MODEL_LIMIT_GROUPS
                 if entry["provider"] == provider and model in entry["models"]), None)


def select_usage_group(cli: Optional[str], model: Optional[str], groups) -> Optional[str]:
    names = {_normalize_group_name(name): name for name in (groups or {})}
    spec = dedicated_usage_spec(cli, model)
    if spec and spec["group_key"] in names:
        return names[spec["group_key"]]
    if cli != "agy":
        return None
    dedicated = {entry["group_key"] for entry in model_limit_groups_for("Antigravity")}
    matches = [name for norm, name in names.items()
               if norm not in dedicated and matches_antigravity_family(norm, model)]
    return matches[0] if len(matches) == 1 else None


def usage_group_key(candidate, usage=None):
    cli = candidate.get("cli")
    spec = dedicated_usage_spec(cli, candidate.get("model")) if cli == "agy" else None
    if spec is None:
        return cli
    groups = ((usage.get(cli) or {}).get("groups") or {}) if isinstance(usage, dict) else {}
    if groups and spec["group_key"] not in {_normalize_group_name(name) for name in groups}:
        return cli
    return _pool_key(spec)


def usage_window_key(candidate, usage=None):
    key = usage_group_key(candidate, usage)
    cli = candidate.get("cli")
    spec = dedicated_usage_spec(cli, candidate.get("model"))
    groups = ((usage.get(cli) or {}).get("groups") or {}) if isinstance(usage, dict) else {}
    if spec and spec["group_key"] in {_normalize_group_name(name) for name in groups}:
        return f"{key}:{spec['group_key']}"
    return key


def _pool_key(spec: dict) -> str:
    return "agy:" + spec["label"].lower()


def usage_pool_keys() -> set[str]:
    return set(CLI_PROVIDERS) | {_pool_key(spec) for spec in model_limit_groups_for("Antigravity")}


def _parse_duration(raw: Any) -> Tuple[Optional[int], Optional[str]]:
    if raw is None:
        return None, "unavailable"
    if type(raw) is not int or not 0 < raw <= 2147483647:
        return None, "invalid"
    return raw, None


def _parse_percent(raw: Any) -> Tuple[Optional[float], Optional[float], Optional[str]]:
    if raw is None:
        return None, None, "unavailable"
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return None, None, "invalid"
    try:
        value = float(raw)
    except (ValueError, OverflowError):
        return None, None, "invalid"
    if not math.isfinite(value) or value < 0:
        return None, None, "invalid"
    return value, max(0.0, 100.0-value), None


def _parse_reset(raw: Any) -> Tuple[Optional[datetime], Optional[str]]:
    if raw is None:
        return None, None
    if isinstance(raw, bool):
        return None, "invalid"
    dt = parse_timestamp(raw)
    if dt is None:
        return None, "invalid"
    return dt, None


def matches_antigravity_family(group_name: str, model_name: Optional[str]) -> bool:
    if not model_name or not isinstance(model_name, str) or not isinstance(group_name, str):
        return False
    m = model_name.strip().lower()
    g = " ".join(group_name.split()).lower()
    if g == "gemini models":
        return m.startswith("gemini-") or "gemini" in m
    elif "claude" in g or "gpt" in g:
        return (
            m.startswith("claude-")
            or "claude" in m
            or m.startswith("gpt-")
            or "gpt" in m
        )
    return False


def _group_windows_by_name(windows) -> dict[str, list]:
    grouped: dict[str, list] = {}
    for window in windows:
        if window.get("group") and not window.get("detail_only"):
            group = _normalize_group_name(window["group"])
            if group:
                grouped.setdefault(group, []).append(window)
    return grouped


def _build_group_entry(entries, required_windows, *, label=None, models=None):
    data = {"required_windows": list(required_windows)}
    if label is not None:
        data["label"] = label
    if models is not None:
        data["models"] = list(models)
    for key, duration in (("five_hour", 300), ("weekly", 10080)):
        window, status = match_window(entries, duration, lambda entry: entry.get("duration_mins"))
        if key == "five_hour" and status != "unavailable" and key not in data["required_windows"]:
            data["required_windows"].insert(0, key)
        if key not in data["required_windows"]:
            continue
        window = (dict(window, has_data=True) if window is not None else
                  dict(duration_mins=duration, has_data=False, status=status, remaining_percent=None))
        data[key] = window.get("remaining_percent")
        data[key + "_window"] = window
    return data


def antigravity_groups(windows):
    groups = {"gemini models": []}
    for group, entries in _group_windows_by_name(windows).items():
        groups.setdefault(group, []).extend(entries)
    spec_by_key = {item["group_key"]: item for item in model_limit_groups_for("Antigravity")}
    result = {}
    for group, entries in groups.items():
        spec = spec_by_key.get(group)
        if spec:
            result[group] = _build_group_entry(
                entries, spec["required_windows"], label=spec["label"], models=spec["models"]
            )
        else:
            result[group] = _build_group_entry(entries, ["five_hour", "weekly"])
    return result


def provider_usage_groups(provider: Optional[str], windows):
    if provider == "Antigravity":
        return antigravity_groups(windows)
    specs = {item["group_key"]: item for item in model_limit_groups_for(provider)}
    if not specs:
        return {}
    grouped = _group_windows_by_name(windows)
    result = {}
    for group_key, spec in specs.items():
        entries = grouped.get(group_key)
        if entries:
            result[group_key] = _build_group_entry(
                entries, spec["required_windows"], label=spec["label"], models=spec["models"]
            )
    return result
