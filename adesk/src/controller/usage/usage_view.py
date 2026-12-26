# -*- coding: utf-8 -*-
from __future__ import annotations

from ...texts import server_text
import asyncio
from copy import deepcopy

from ...identity import agent_identity
from ...project.room_recipient import card_profile, validate_agent_profile
from ...storage.store_settings import get_settings, setting_value
from ...storage.store import store_data_dir, store_records
from ...usage import UsageManager
from ...usage.parse_helpers import model_limit_groups_for


class UsagePart:
    PART_DEPENDENCIES = ()
    action_usage_seconds = 15

    def __init__(self, core, parts):
        self.core = core
        self.parts = parts
        self.usage_manager = UsageManager(
            store_data_dir(core.store) / "model-availability.json",
            on_slow_collection=lambda summary: store_records(core.store).error("usage_collection_slow", summary),
        )
        self._discovered_cache = None
        self.on_refresh = None

    def model_choices(self):
        return self.usage_manager.model_choices()

    async def read_action_usage(self, agents):
        try:
            async with asyncio.timeout(self.action_usage_seconds):
                return await self.usage_manager.get_usage_snapshot(agents, refresh=True)
        except TimeoutError:
            return await self.usage_manager.get_usage_snapshot(agents, refresh=False)

    def get_ai_usage_snapshot(self, payload=None):
        return self.core.call(self._get_ai_usage_snapshot(payload))

    async def _get_ai_usage_snapshot(self, payload=None):
        if getattr(self.core, 'closed', False):
            return {"ok": False, "error": "CONTROLLER_CLOSED"}
        try:
            refresh = bool(payload and payload.get("refresh"))
            callback = self.on_refresh if refresh else None
            root = self.core.root if callback else None
            rediscover = refresh and payload.get("rediscover", True) is not False
            if refresh:
                discovered = await self.discover_agents(refresh=True)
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
            if refresh:
                for d in discovered:
                    if d.get("name") == "Codex":
                        codex_exec = d.get("executable") or (self.core.profiles.get(d.get("identity"), {}) or {}).get("executable")
                if not codex_exec:
                    from adesk.src.cli_runner import find_codex_executable
                    codex_exec = find_codex_executable()

            snapshot, _ = await self.usage_manager.get_usage_snapshot(
                discovered,
                refresh=refresh,
                codex_executable=codex_exec,
                force_models=refresh and rediscover,
            )
            if callback and self.core.root == root:
                try:
                    await callback(snapshot)
                except Exception as err:
                    store_records(self.core.store).error("usage_refresh_callback_failed", f"{type(err).__name__}: {err}",
                                                  project_root=root)
            self.core.events.put({
                "type": "AI_USAGE_UPDATED",
                "snapshot": deepcopy(snapshot),
            })
            return {"ok": True, "snapshot": snapshot}
        except Exception as err:
            store_records(self.core.store).error("usage_snapshot_failed", f"{type(err).__name__}: {err}",
                                          project_root=self.core.root)
            return {"ok": False, "error": "USAGE_SNAPSHOT_FAILED"}

    def clear_discovery_cache(self):
        self._discovered_cache = None

    async def discover_agents(self, *, refresh=False):
        if refresh or self._discovered_cache is None:
            worker = get_settings(self.core.state).get("worker") or "작업자"
            self._discovered_cache = await asyncio.to_thread(self._discover, worker)
        return deepcopy(self._discovered_cache)

    def _discover(self, worker):
        agents = self.core.runner.discover(worker)
        apply_login_state = getattr(self.core.runner, "apply_login_state", None)
        return apply_login_state(agents) if apply_login_state else agents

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
