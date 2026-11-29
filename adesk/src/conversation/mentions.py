# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import List

from ..identity import ai_mentions
from ..storage.store_settings import setting_value
import re


def resolve_mentions(text: str, current_worker: str, candidates: List[str]) -> List[str]:
    raw = ai_mentions(text or "")
    resolved: List[str] = []
    for ai, worker in raw:
        owner = worker if worker is not None else current_worker
        ident = f"{ai}({owner})"
        if ident not in candidates and owner == current_worker:
            ident = next((candidate for candidate in candidates
                          if re.fullmatch(ai + r"\([0-9a-f]{64}\)", candidate)), ident)
        if ident in candidates and ident not in resolved:
            resolved.append(ident)
    return resolved


def agent_profiles(state: dict, overrides: dict | None = None) -> dict:
    agents = {a["identity"]: a for a in setting_value(state, "agents", [])}
    overrides = {} if overrides is None else overrides
    if not isinstance(overrides, dict) or any(key not in agents for key in overrides):
        raise ValueError("모델 설정의 AI 식별자가 유효하지 않습니다.")
    profiles = {}
    for identity, agent in agents.items():
        override = overrides.get(identity, {})
        if not isinstance(override, dict) or set(override) - {"model", "effort"}:
            raise ValueError("모델 설정에는 model과 effort만 허용합니다.")
        profile = {key: override.get(key, agent.get(key)) for key in ("model", "effort")}
        for key, value in profile.items():
            if not isinstance(value, str) or not value.strip() or value == "default":
                raise ValueError(f"{identity}의 {key}를 명시하세요.")
        if profile["effort"] not in {"none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"}:
            raise ValueError("지원하지 않는 사고레벨입니다.")
        profiles[identity] = profile
    return profiles
