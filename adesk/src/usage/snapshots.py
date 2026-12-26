# -*- coding: utf-8 -*-
from __future__ import annotations

from ..texts import server_text
import asyncio
import math
from contextlib import contextmanager
from copy import deepcopy
from typing import List, Optional, Tuple

from adesk.src.cli_runner import find_codex_executable
from adesk.src.cli_runner.capabilities import find_grok_executable
from adesk.src.cli_runner.cli_paths import find_cli_executable
from ..executor.model_choices import default_choices, selectable_models

from .common import RING_DURATION_INNER, RING_DURATION_OUTER, to_iso_utc
from .models import ProviderUsageSnapshot, match_window
from .parse_claude import parse_claude_limits
from .parse_codex import parse_codex_rate_limits_payload
from .parse_helpers import dedicated_usage_spec
from . import common

_SLOW_COLLECTION_SECONDS = 25
_ACTIVE_STATUSES = ("fresh", "stale")
BOTH_WINDOWS = ("five_hour", "weekly")
_WEEKLY_ONLY_PROVIDERS = ("Grok",)


def _ring(rings, duration):
    return match_window(rings, duration, lambda ring: ring.get("duration_mins"))[0]


def provider_required_windows(provider):
    if provider.get("provider") in _WEEKLY_ONLY_PROVIDERS:
        return ["weekly"]
    if provider.get("collection_status") not in _ACTIVE_STATUSES:
        return list(BOTH_WINDOWS)
    rings = [ring for ring in (provider.get("rings") or {}).values() if isinstance(ring, dict)]
    five_hour, weekly = _ring(rings, RING_DURATION_OUTER), _ring(rings, RING_DURATION_INNER)
    five_hour_absent = (five_hour is None or (five_hour.get("has_data") is False
                                              and five_hour.get("status") in _ACTIVE_STATUSES))
    remaining = (weekly or {}).get("remaining_percent")
    weekly_valid = (weekly is not None and weekly.get("has_data") is not False
                    and weekly.get("status") in _ACTIVE_STATUSES
                    and isinstance(remaining, (int, float)) and not isinstance(remaining, bool)
                    and math.isfinite(remaining))
    return ["weekly"] if five_hour_absent and weekly_valid else list(BOTH_WINDOWS)


def _provider_dict(snap):
    data = snap.to_dict()
    data["required_windows"] = provider_required_windows(data)
    notice = _limit_notice(data)
    if notice:
        data["limit_notice"] = notice
    return data


def _limit_notice(data):
    if data["provider"] not in _WEEKLY_ONLY_PROVIDERS:
        return None
    weekly = data["rings"]["inner"]
    if weekly.get("remaining_percent") == 0:
        return "exhausted"
    return {"error": "failed", "unavailable": "not_provided"}.get(data["collection_status"])


def merge_provider_refresh(cached: list, refreshed: list) -> list:
    by_name = {p.provider: p for p in refreshed}
    cached_names = {p.provider for p in cached}
    return ([by_name.get(p.provider) or deepcopy(p) for p in cached]
            + [p for p in refreshed if p.provider not in cached_names])


async def _find_agy_executable(agent):
    return agent.get("executable") or await asyncio.to_thread(find_cli_executable, "agy")


class SnapshotMixin:

    def apply_usage_limits(self, provider, limits, *, model=None, billing=None):
        if (provider not in ("Claude", "Codex") or not isinstance(limits, dict) or billing == "api"
                or dedicated_usage_spec(provider.lower(), model)):
            return False
        collection = self._in_flight_collect
        if collection is not None and not collection.done() and provider in self._in_flight_scope[1]:
            return False
        snap = next((s for s in getattr(self, "_cached_snapshots", ()) if s.provider == provider), None)
        if snap is None or snap.collection_status not in _ACTIVE_STATUSES:
            return False
        now = common.utc_now()
        if provider == "Claude":
            windows = parse_claude_limits(limits, now)
            expected = {"claude_session", "claude_weekly"}
        else:
            windows = parse_codex_rate_limits_payload({"rateLimits": limits}, now)
            expected = {"codex:primary", "codex:secondary"}
        updates = {w.bucket_id: w for w in windows if w.status == "fresh" and w.resets_at is not None}
        if (updates.keys() != expected or not expected.issubset(w.bucket_id for w in snap.windows)
                or {w.duration_mins for w in updates.values()} != {RING_DURATION_OUTER, RING_DURATION_INNER}):
            return False
        snap.windows = [updates.get(w.bucket_id, w) for w in snap.windows]
        snap.observed_at = now
        self._last_successful[provider] = (snap.windows, now, snap.account_scope)
        return True

    def _availability_summary(self):
        cache = self.availability_cache
        return cache.summary() if cache is not None and self.model_availability_check else {}

    def model_choices(self):
        cache = self.availability_cache if self.model_availability_check else None
        return selectable_models(default_choices(), cache.saved_lists() if cache is not None else {})

    async def _refresh_agy_models(self, executable):
        status, models, _, _ = await self._collect_antigravity_usage(executable, timeout=15.0, models_only=True)
        self.availability_cache.update("agy", {model: None for model in models} if models else None,
                                       invalid=status == "fresh" and not models)

    async def _refresh_listed_models(self, provider, collect, executable):
        status, parsed, *_ = await collect(executable)
        models, details = parsed or (None, None)
        self.availability_cache.update(provider, models, details=details,
                                       invalid=status == "fresh" and not parsed)

    async def _refresh_claude_models(self, executable):
        await self._refresh_listed_models("claude", self._collect_claude_models, executable)

    async def _refresh_grok_models(self, executable):
        await self._refresh_listed_models("grok", self._collect_grok_models, executable)

    async def _execute_collection(
        self,
        discovered_agents: List[dict],
        codex_executable: Optional[str] = None,
        provider_refresh: bool = False,
        force_models: bool = False,
        reused_providers: frozenset[str] = frozenset(),
    ) -> Tuple[List[ProviderUsageSnapshot], List[str]]:
        now = common.utc_now()
        installed_agents = [a for a in discovered_agents if a.get("installed") is True]
        cached = {snap.provider: snap for snap in getattr(self, "_cached_snapshots", [])}
        cached_errors = getattr(self, "_cached_partial_errors", [])
        loop = asyncio.get_running_loop()
        timings = {}

        @contextmanager
        def measure(label):
            start = loop.time()
            timings[label] = (start, None)
            try:
                yield
            finally:
                timings[label] = (start, loop.time())

        def report_slow():
            elapsed = loop.time()
            summary = ", ".join(
                f"{label} {elapsed - start:.1f}초 진행 중" if end is None
                else f"{label} {end - start:.1f}초 종료"
                for label, (start, end) in timings.items()
            )
            loop.run_in_executor(None, self._on_slow_collection, summary)

        async def collect(agent):
            name = agent.get("name", "")
            if name in reused_providers and name in cached:
                return cached[name], [error for error in cached_errors if error.split(":", 1)[0] == name]
            with measure(name):
                return await self._collect_provider(agent, now, codex_executable, provider_refresh, force_models, measure)

        timer = loop.call_later(_SLOW_COLLECTION_SECONDS, report_slow) if self._on_slow_collection else None
        try:
            async with asyncio.timeout(60):
                results = await asyncio.gather(*(collect(agent) for agent in installed_agents))
        finally:
            if timer is not None:
                timer.cancel()
        providers_list: List[ProviderUsageSnapshot] = [snap for snap, _ in results]
        partial_errors: List[str] = [error for _, errors in results for error in errors]

        if provider_refresh:
            refreshed = {p.provider for p in providers_list}
            providers_list = merge_provider_refresh(getattr(self, "_cached_snapshots", []), providers_list)
            partial_errors = [e for e in cached_errors if e.split(":", 1)[0] not in refreshed] + partial_errors
        self._cached_snapshots = providers_list
        self._cached_partial_errors = partial_errors
        self._last_snapshot_at = now
        self._last_full_provider_names = (
            None if provider_refresh else frozenset(p.provider for p in providers_list)
        )
        return providers_list, partial_errors

    async def _collect_provider(self, agent, now, codex_executable, provider_refresh, force_models, measure):
        partial_errors: List[str] = []
        p_name = agent.get("name", "")
        cache = self.availability_cache if self.model_availability_check else None
        cli = {"Codex": "codex", "Claude": "claude", "Antigravity": "agy", "Grok": "grok"}.get(p_name)
        collect_models = bool(cache is not None and cli and (force_models or cache.needs_refresh(cli)))

        if provider_refresh or p_name in ("Codex", "Claude", "Antigravity", "Grok"):
            last_coll = self._last_collected_at.get(p_name)
            can_collect = (
                last_coll is None
                or (now - last_coll).total_seconds() >= 60.0
                or (p_name == "Codex" and collect_models)
            )

            if not can_collect:
                cached = next((p for p in getattr(self, "_cached_snapshots", []) if p.provider == p_name), None)
                if cached is not None:
                    snap = deepcopy(cached)
                    for window in snap.windows:
                        window.evaluate_status(now)
                    if snap.error_code:
                        partial_errors.append(f"{p_name}: {snap.error_code}")
                    if collect_models and p_name == "Antigravity" and not hasattr(self, "_mock_antigravity_reader"):
                        with measure("Antigravity 모델 목록"):
                            await self._refresh_agy_models(await _find_agy_executable(agent))
                    if collect_models and p_name == "Claude" and not hasattr(self, "_mock_claude_reader"):
                        with measure("Claude 모델 목록"):
                            await self._refresh_claude_models(agent.get("executable"))
                    if (collect_models and p_name == "Grok" and not snap.error_code
                            and not hasattr(self, "_mock_grok_reader")):
                        with measure("Grok 모델 목록"):
                            await self._refresh_grok_models(agent.get("executable"))
                    return snap, partial_errors
            self._last_collected_at[p_name] = common.utc_now()

        if p_name == "Codex":
            exe = codex_executable or agent.get("executable") or await asyncio.to_thread(find_codex_executable)
            reset_credits = None
            if hasattr(self, "_mock_codex_reader"):
                status, windows, err, scope = await self._mock_codex_reader()
            else:
                availability_result = {} if collect_models else None
                extra_result = {}
                if collect_models:
                    status, windows, err, scope = await self._collect_codex_usage(
                        exe, availability_result=availability_result, extra_result=extra_result)
                    cache.update("codex", availability_result.get("models"),
                        details=availability_result.get("details"),
                        invalid=availability_result.get("invalid", False),
                        **({"plan": availability_result["plan"]} if "plan" in availability_result else {}))
                else:
                    status, windows, err, scope = await self._collect_codex_usage(exe, extra_result=extra_result)
                reset_credits = extra_result.get("reset_credits")

            return self._finish_provider_snapshot(
                p_name, now, "codex_app_server", status, windows, err, scope,
                cache_nonfresh=True, reset_credits=reset_credits,
            )

        if p_name in ("Claude", "Antigravity"):
            if p_name == "Claude":
                exe = agent.get("executable") or await asyncio.to_thread(find_cli_executable, "claude")
                if hasattr(self, "_mock_claude_reader"):
                    status, windows, err, scope = await self._mock_claude_reader()
                else:
                    status, windows, err, scope = await self._collect_claude_usage(exe)
                    if collect_models:
                        with measure("Claude 모델 목록"):
                            await self._refresh_claude_models(exe)
                source_str = "claude_cli"
            else:
                exe = await _find_agy_executable(agent)
                if hasattr(self, "_mock_antigravity_reader"):
                    status, windows, err, scope = await self._mock_antigravity_reader()
                else:
                    with measure("Antigravity 사용량"):
                        status, windows, err, scope = await self._collect_antigravity_usage(exe)
                    if collect_models:
                        with measure("Antigravity 모델 목록"):
                            await self._refresh_agy_models(exe)
                source_str = "antigravity_cli"

            return self._finish_provider_snapshot(
                p_name, now, source_str, status, windows, err, scope, classify_unavailable=True,
            )

        if p_name == "Grok":
            exe = agent.get("executable") or await asyncio.to_thread(find_grok_executable)
            if hasattr(self, "_mock_grok_reader"):
                status, windows, err, scope = await self._mock_grok_reader()
            else:
                with measure("Grok 사용량"):
                    status, windows, err, scope = await self._collect_grok_usage(exe)
                if collect_models and not err:
                    with measure("Grok 모델 목록"):
                        await self._refresh_grok_models(exe)
            return self._finish_provider_snapshot(
                p_name, now, "grok_cli", status, windows, err, scope, classify_unavailable=True,
            )

        return ProviderUsageSnapshot(
            provider=p_name,
            installed=True,
            discovery_at=now,
            source="discovered",
            collection_status="unavailable",
            observed_at=None,
            error_code=server_text(None, "usage_provider_unsupported"),
            account_scope=None,
            windows=[],
        ), partial_errors

    def _finish_provider_snapshot(
        self, provider, now, source, status, windows, err, scope, *,
        classify_unavailable=False, cache_nonfresh=False, reset_credits=None,
    ):
        partial_errors = []
        if err:
            reset_credits = None
            partial_errors.append(f"{provider}: {err}")
            if provider in self._last_successful:
                prev_windows, observed_at, scope = self._last_successful[provider]
                windows = deepcopy(prev_windows)
                for window in windows:
                    window.status = "stale"
                status = "stale"
            else:
                windows = []
                status = "error"
                if classify_unavailable and ("NOT_INSTALLED" in err or "DISABLED" in err):
                    status = "unavailable"
                observed_at = None
        else:
            observed_at = now if status == "fresh" else None
            if status == "fresh" or cache_nonfresh:
                self._last_successful[provider] = (windows, now, scope)

        return ProviderUsageSnapshot(
            provider=provider,
            installed=True,
            discovery_at=now,
            source=source,
            collection_status=status,
            observed_at=observed_at,
            error_code=err,
            account_scope=scope,
            windows=windows,
            reset_credits=reset_credits,
        ), partial_errors

    def _build_initial_unknown_snapshot(self, discovered_agents: List[dict]) -> Tuple[dict, List[str]]:
        now = common.utc_now()
        providers_dict = []
        snapshots = []
        for agent in discovered_agents:
            if not agent.get("installed"):
                continue
            p_name = agent.get("name", "")
            snap = ProviderUsageSnapshot(
                provider=p_name,
                installed=True,
                discovery_at=now,
                source="discovered_initial",
                collection_status="unknown",
                observed_at=None,
                error_code=None,
                account_scope=None,
                windows=[],
            )
            providers_dict.append(_provider_dict(snap))
            snapshots.append(snap)

        self._cached_snapshots = snapshots
        self._cached_partial_errors = []
        return {
            "providers": providers_dict,
            "updated_at": to_iso_utc(now),
            "model_availability": self._availability_summary(),
            "model_choices": self.model_choices(),
        }, []

    def _build_snapshot_result(self) -> Tuple[dict, List[str]]:
        now = common.utc_now()
        providers_dict = []
        for snap in getattr(self, "_cached_snapshots", []):
            snap_copy = deepcopy(snap)
            for w in snap_copy.windows:
                w.evaluate_status(now)
            providers_dict.append(_provider_dict(snap_copy))

        return {
            "providers": providers_dict,
            "updated_at": to_iso_utc(self._last_snapshot_at or now),
            "model_availability": self._availability_summary(),
            "model_choices": self.model_choices(),
        }, list(getattr(self, "_cached_partial_errors", []) or [])

    async def get_usage_snapshot(
        self,
        discovered_agents: List[dict],
        refresh: bool = False,
        codex_executable: Optional[str] = None,
        provider: Optional[str] = None,
        force_models: bool = False,
    ) -> Tuple[dict, List[str]]:
        if getattr(self, "_closed", False):
            if getattr(self, "_cached_snapshots", None) is not None:
                return self._build_snapshot_result()
            return self._build_initial_unknown_snapshot(discovered_agents)

        if not refresh:
            if getattr(self, "_cached_snapshots", None) is None:
                return self._build_initial_unknown_snapshot(discovered_agents)
            return self._build_snapshot_result()

        if provider and getattr(self, "_cached_snapshots", None) is None:
            self._build_initial_unknown_snapshot(discovered_agents)

        agents = [a for a in discovered_agents if not provider or a.get("name") == provider]
        names = frozenset(a.get("name", "") for a in agents if a.get("installed") is True)
        reused = set()
        while True:
            async with self._lock:
                if getattr(self, "_closed", False):
                    return self._build_snapshot_result()
                collection = self._in_flight_collect
                if collection is not None and not collection.done():
                    scope, running_names, forced = self._in_flight_scope
                    compatible = not force_models or forced
                    shared = scope == provider and running_names == names and compatible
                elif (
                    provider is None and not force_models and not reused
                    and getattr(self, "_last_full_provider_names", None) == names
                    and self._last_snapshot_at is not None
                    and (common.utc_now() - self._last_snapshot_at).total_seconds() < 2.0
                ):
                    return self._build_snapshot_result()
                else:
                    options = {}
                    if reused:
                        options["reused_providers"] = frozenset(reused)
                    collection = asyncio.create_task(self._execute_collection(
                        agents, codex_executable, bool(provider), force_models, **options))
                    collection.add_done_callback(self._collection_finished)
                    self._in_flight_collect = collection
                    self._in_flight_scope = (provider, names, force_models)
                    shared = True

            await asyncio.shield(collection)
            if shared:
                return self._build_snapshot_result()
            if provider is None and scope is not None and compatible:
                reused.update(names & running_names)

    def _collection_finished(self, collection):
        if self._in_flight_collect is collection:
            self._in_flight_collect = None
        if not collection.cancelled():
            collection.exception()
