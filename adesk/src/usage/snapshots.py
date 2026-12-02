# -*- coding: utf-8 -*-
from __future__ import annotations

from ..texts import server_text
import asyncio
from copy import deepcopy
from typing import List, Optional, Tuple

from adesk.src.cli_runner import find_codex_executable
from adesk.src.cli_runner.cli_paths import find_cli_executable

from .common import to_iso_utc
from .models import ProviderUsageSnapshot
from . import common

ANTIGRAVITY_AUTO_USAGE = False


def merge_provider_refresh(cached: list, refreshed: list) -> list:
    by_name = {p.provider: p for p in refreshed}
    cached_names = {p.provider for p in cached}
    return ([by_name.get(p.provider) or deepcopy(p) for p in cached]
            + [p for p in refreshed if p.provider not in cached_names])


class SnapshotMixin:

    def _availability_summary(self):
        cache = self.availability_cache
        return cache.summary() if cache is not None and self.model_availability_check else {}

    async def _refresh_agy_models(self, executable):
        status, models, _, _ = await self._collect_antigravity_usage(executable, timeout=15.0, models_only=True)
        self.availability_cache.update("agy", {model: None for model in models} if models else None,
                                       invalid=status == "fresh" and not models)

    async def _execute_collection(
        self,
        discovered_agents: List[dict],
        codex_executable: Optional[str] = None,
        provider_refresh: bool = False,
        force_models: bool = False,
        manual: bool = False,
    ) -> Tuple[List[ProviderUsageSnapshot], List[str]]:
        now = common.utc_now()
        installed_agents = [a for a in discovered_agents if a.get("installed") is True]
        results = await asyncio.gather(*(
            self._collect_provider(agent, now, codex_executable, provider_refresh, force_models, manual=manual)
            for agent in installed_agents))
        providers_list: List[ProviderUsageSnapshot] = [snap for snap, _ in results]
        partial_errors: List[str] = [error for _, errors in results for error in errors]

        if provider_refresh:
            refreshed = {p.provider for p in providers_list}
            providers_list = merge_provider_refresh(getattr(self, "_cached_snapshots", []), providers_list)
            partial_errors = [e for e in getattr(self, "_cached_partial_errors", []) if e.split(":", 1)[0] not in refreshed] + partial_errors
        self._cached_snapshots = providers_list
        self._cached_partial_errors = partial_errors
        self._last_snapshot_at = now
        return providers_list, partial_errors

    async def _collect_provider(self, agent, now, codex_executable, provider_refresh, force_models, manual: bool = False):
        partial_errors: List[str] = []
        p_name = agent.get("name", "")
        cache = self.availability_cache if self.model_availability_check else None
        cli = {"Codex": "codex", "Antigravity": "agy"}.get(p_name)
        collect_models = bool(cache is not None and cli and (force_models or cache.needs_refresh(cli)))

        if p_name == "Antigravity" and not manual and not ANTIGRAVITY_AUTO_USAGE:
            if collect_models and not hasattr(self, "_mock_antigravity_reader"):
                await self._refresh_agy_models(agent.get("executable") or await asyncio.to_thread(
                    find_cli_executable, "agy"))
            if "Antigravity" in self._last_successful:
                prev_windows, prev_obs, prev_scope = self._last_successful["Antigravity"]
                windows = deepcopy(prev_windows)
                cached = next((p for p in getattr(self, "_cached_snapshots", []) if p.provider == "Antigravity"), None)
                keep_stale = cached is not None and cached.collection_status == "stale"
                for w in windows:
                    if keep_stale:
                        w.status = "stale"
                    else:
                        w.evaluate_status(now)
                return ProviderUsageSnapshot(
                    provider="Antigravity",
                    installed=True,
                    discovery_at=now,
                    source="antigravity_cli",
                    collection_status="stale" if all(w.status == "stale" for w in windows) else "fresh",
                    observed_at=prev_obs,
                    error_code=None,
                    account_scope=prev_scope,
                    windows=windows,
                ), partial_errors
            return ProviderUsageSnapshot(
                provider="Antigravity",
                installed=True,
                discovery_at=now,
                source="antigravity_cli",
                collection_status="unknown",
                observed_at=None,
                error_code=None,
                account_scope=None,
                windows=[],
            ), partial_errors

        if provider_refresh or p_name in ("Codex", "Claude", "Antigravity"):
            last_coll = self._last_collected_at.get(p_name)
            can_collect = (
                (manual and p_name == "Antigravity")
                or last_coll is None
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
                        await self._refresh_agy_models(agent.get("executable") or await asyncio.to_thread(
                            find_cli_executable, "agy"))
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
                        invalid=availability_result.get("invalid", False),
                        **({"plan": availability_result["plan"]} if "plan" in availability_result else {}))
                else:
                    status, windows, err, scope = await self._collect_codex_usage(exe, extra_result=extra_result)
                reset_credits = extra_result.get("reset_credits")

            if err:
                reset_credits = None
                partial_errors.append(f"Codex: {err}")
                if "Codex" in self._last_successful:
                    prev_windows, prev_obs, prev_scope = self._last_successful["Codex"]
                    windows = deepcopy(prev_windows)
                    for w in windows:
                        w.status = "stale"
                    status = "stale"
                    scope = prev_scope
                    now_obs = prev_obs
                else:
                    windows = []
                    status = "error"
                    now_obs = None
            else:
                now_obs = now if status == "fresh" else None
                self._last_successful["Codex"] = (windows, now, scope)

            return ProviderUsageSnapshot(
                provider="Codex",
                installed=True,
                discovery_at=now,
                source="codex_app_server",
                collection_status=status,
                observed_at=now_obs,
                error_code=err,
                account_scope=scope,
                windows=windows,
                reset_credits=reset_credits,
            ), partial_errors

        if p_name in ("Claude", "Antigravity"):
            if p_name == "Claude":
                exe = agent.get("executable") or await asyncio.to_thread(find_cli_executable, "claude")
                if hasattr(self, "_mock_claude_reader"):
                    status, windows, err, scope = await self._mock_claude_reader()
                else:
                    status, windows, err, scope = await self._collect_claude_usage(exe)
                source_str = "claude_cli"
            else:
                exe = agent.get("executable") or await asyncio.to_thread(find_cli_executable, "agy")
                if hasattr(self, "_mock_antigravity_reader"):
                    status, windows, err, scope = await self._mock_antigravity_reader()
                else:
                    status, windows, err, scope = await self._collect_antigravity_usage(exe)
                    if collect_models:
                        await self._refresh_agy_models(exe)
                source_str = "antigravity_cli"

            if err:
                partial_errors.append(f"{p_name}: {err}")
                if p_name in self._last_successful:
                    prev_windows, prev_obs, prev_scope = self._last_successful[p_name]
                    windows = deepcopy(prev_windows)
                    for w in windows:
                        w.status = "stale"
                    status = "stale"
                    scope = prev_scope
                    now_obs = prev_obs
                else:
                    windows = []
                    status = "unavailable" if ("NOT_INSTALLED" in (err or "") or "DISABLED" in (err or "")) else "error"
                    now_obs = None
            else:
                now_obs = now if status == "fresh" else None
                if status == "fresh":
                    self._last_successful[p_name] = (windows, now, scope)

            return ProviderUsageSnapshot(
                provider=p_name,
                installed=True,
                discovery_at=now,
                source=source_str,
                collection_status=status,
                observed_at=now_obs,
                error_code=err,
                account_scope=scope,
                windows=windows,
            ), partial_errors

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
            providers_dict.append(snap.to_dict())
            snapshots.append(snap)

        self._cached_snapshots = snapshots
        self._cached_partial_errors = []
        return {
            "providers": providers_dict,
            "updated_at": to_iso_utc(now),
            "model_availability": self._availability_summary(),
        }, []

    def _build_snapshot_result(self) -> Tuple[dict, List[str]]:
        now = common.utc_now()
        providers_dict = []
        for snap in getattr(self, "_cached_snapshots", []):
            snap_copy = deepcopy(snap)
            for w in snap_copy.windows:
                w.evaluate_status(now)
            providers_dict.append(snap_copy.to_dict())

        return {
            "providers": providers_dict,
            "updated_at": to_iso_utc(self._last_snapshot_at or now),
            "model_availability": self._availability_summary(),
        }, list(getattr(self, "_cached_partial_errors", []) or [])

    async def get_usage_snapshot(
        self,
        discovered_agents: List[dict],
        refresh: bool = False,
        codex_executable: Optional[str] = None,
        provider: Optional[str] = None,
        force_models: bool = False,
        manual: bool = False,
    ) -> Tuple[dict, List[str]]:
        if getattr(self, "_closed", False):
            if getattr(self, "_cached_snapshots", None) is not None:
                return self._build_snapshot_result()
            return self._build_initial_unknown_snapshot(discovered_agents)

        now = common.utc_now()

        if not refresh:
            if getattr(self, "_cached_snapshots", None) is None:
                return self._build_initial_unknown_snapshot(discovered_agents)
            return self._build_snapshot_result()

        if provider and getattr(self, "_cached_snapshots", None) is None:
            self._build_initial_unknown_snapshot(discovered_agents)

        if ((provider or force_models and not getattr(self, "_in_flight_force_models", False))
                and self._in_flight_collect is not None and not self._in_flight_collect.done()):
            await asyncio.shield(self._in_flight_collect)
            return await self.get_usage_snapshot(discovered_agents, refresh=True, codex_executable=codex_executable,
                provider=provider, force_models=force_models, manual=manual)

        async with self._lock:
            if getattr(self, "_closed", False):
                return self._build_snapshot_result()
            if self._in_flight_collect is not None and not self._in_flight_collect.done():
                task_to_await = self._in_flight_collect
            elif (
                provider is None
                and not force_models
                and self._last_snapshot_at is not None
                and (now - self._last_snapshot_at).total_seconds() < 2.0
                and getattr(self, "_cached_snapshots", None) is not None
            ):
                return self._build_snapshot_result()
            else:
                self._in_flight_force_models = force_models
                self._in_flight_collect = asyncio.create_task(
                    self._execute_collection([a for a in discovered_agents if not provider or a.get("name") == provider],
                                             codex_executable, bool(provider), force_models,
                                             **({"manual": True} if manual else {}))
                )
                task_to_await = self._in_flight_collect

        try:
            await task_to_await
        finally:
            if self._in_flight_collect and self._in_flight_collect.done():
                self._in_flight_collect = None

        return self._build_snapshot_result()
