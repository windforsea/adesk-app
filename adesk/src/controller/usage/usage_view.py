# -*- coding: utf-8 -*-
from __future__ import annotations

from ...texts import server_text
import asyncio
from copy import deepcopy

from ...identity import agent_identity
from ...project.room_recipient import card_profile, validate_agent_profile
from ...storage.store_settings import get_settings, setting_value
from ...usage import UsageManager
from ...usage.parse_helpers import model_limit_groups_for


class UsagePart:
    PART_DEPENDENCIES = ()

    def __init__(self, core, parts):
        self.core = core
        self.parts = parts
        self.usage_manager = UsageManager(core.store.data_dir / "model-availability.json")
        self._discovered_cache = None

    def get_ai_usage_snapshot(self, payload=None):
        return self.core.call(self._get_ai_usage_snapshot(payload))

    async def _get_ai_usage_snapshot(self, payload=None):
        if getattr(self.core, 'closed', False):
            return {"ok": False, "error": "CONTROLLER_CLOSED"}
        try:
            refresh = bool(payload and payload.get("refresh"))
            rediscover = refresh and payload.get("rediscover", True) is not False
            raw_provider = payload.get("provider") if isinstance(payload, dict) else None
            worker = setting_value(self.core.state, "worker") or "작업자"

            if refresh and (rediscover or self._discovered_cache is None):
                self._discovered_cache = await asyncio.to_thread(self.core.runner.discover, worker)
                discovered = self._discovered_cache
            else:
                if self._discovered_cache is not None:
                    discovered = self._discovered_cache
                else:
                    discovered = []
                    for a in setting_value(self.core.state, "agents", []):
                        discovered.append({
                            "name": a.get("name") or a.get("identity", "").split("(")[0],
                            "identity": a.get("identity"),
                            "installed": bool(a.get("installed")),
                            "executable": None,
                        })

            codex_exec = None
            discovered = deepcopy(discovered)
            saved_agents = setting_value(self.core.state, "agents", [])
            for discovered_agent in discovered:
                saved_agent = next((a for a in saved_agents if a.get("name") == discovered_agent.get("name")), None)
                if saved_agent:
                    discovered_agent["identity"] = saved_agent["identity"]
                if saved_agent and saved_agent.get("model"):
                    discovered_agent["model"] = saved_agent["model"]
            provider = None
            if raw_provider is not None and raw_provider != "":
                discovered_names = {d.get("name") for d in discovered if d.get("name")}
                if not isinstance(raw_provider, str) or raw_provider not in discovered_names:
                    return {"ok": False, "error": "INVALID_PROVIDER"}
                provider = raw_provider
            if refresh and provider in (None, "Codex"):
                for d in discovered:
                    if d.get("name") == "Codex":
                        codex_exec = d.get("executable") or (self.core.profiles.get(d.get("identity"), {}) or {}).get("executable")
                if not codex_exec:
                    from adesk.src.cli_runner import find_codex_executable
                    codex_exec = find_codex_executable()

            snapshot, partial_errors = await self.usage_manager.get_usage_snapshot(
                discovered,
                refresh=refresh,
                codex_executable=codex_exec,
                provider=provider,
                force_models=refresh and rediscover,
                manual=bool(provider),
            )
            self.core.events.put({
                "type": "AI_USAGE_UPDATED",
                "snapshot": deepcopy(snapshot),
                "partial_errors": list(partial_errors),
            })
            return {"ok": True, "snapshot": snapshot, "partial_errors": partial_errors}
        except Exception as err:
            self.core.store.records.error("usage_snapshot_failed", f"{type(err).__name__}: {err}",
                                          project_root=self.core.root)
            return {"ok": False, "error": "USAGE_SNAPSHOT_FAILED"}

    async def discover_agents(self):
        worker = get_settings(self.core.state).get("worker") or "작업자"
        return await asyncio.to_thread(self.core.runner.discover, worker)

    def agents(self, worker, selected, discovered=None):
        overrides = {item["name"]: item for item in selected}
        agents = self.core.runner.discover(worker or "작업자") if discovered is None else discovered
        for agent in agents:
            override = overrides.get(agent["name"], {})
            agent.update(identity=self.core.agent_ids[agent["name"]],
                         display_identity=agent_identity(agent["name"], worker or "작업자"))
            for field in ("model", "effort"):
                if field in override:
                    value = override[field]
                    if not isinstance(value, str) or not value.strip() or value == "default":
                        raise ValueError(server_text(None, "settings_agent_field_required", name=agent["name"], field=field))
                    agent[field] = value.strip()
            if "model" in override or "effort" in override:
                validate_agent_profile(agent, agent.get("model"), agent.get("effort"))
            agent["card_profiles"] = deepcopy(override.get("card_profiles", {}))
            for group in model_limit_groups_for(agent["name"]):
                key = group["group_key"]
                agent["card_profiles"][key] = card_profile(agent, key)
        return agents
