# -*- coding: utf-8 -*-
from __future__ import annotations

from ...texts import server_text
from ...project.project_lock import project_access
from .. import state_edit

import asyncio
from copy import deepcopy

from ...shell import external_open
from ...shell.external_open import open_url
from ...cli_runner import setup as cli_setup
from ...conversation.desk_memory import preload_frequent_entries, prepare_memory_dir
from ...conversation import desk_rules
from ...conversation.desk_skills import prepare_skills_dir
from ...identity import CLI_NAMES
from ...project.room_recipient import normalize_state_recipients, validate_agent_profile, validate_card_profile
from ...project.rooms_state import all_rooms
from ...storage.store import (StoreError, store_records, normalize_web_urls, normalize_web_names, normalize_text_scale,
                     validate_settings)
from ...storage.store_settings import (
    SOUND_DEFAULTS, get_settings, has_settings, set_state_settings, setting_value, state_settings, ui_language, ui_prefs,
    normalize_agent_card_order,
)


class SettingsPart:
    PART_DEPENDENCIES = ("chat", "hub", "plan_records", "projects", "remote", "usage", "window")

    def __init__(self, core, parts):
        self.core = core
        self.parts = parts
        self.cli_setup_rows = None
        self.cli_setup_jobs = {}
        self.cli_setup_checked = False
        self.cli_setup_language = None
        self.cli_setup_check_key = "settings_cli_checking"

    def sync_open_slots_settings(self, global_settings=None):
        if not hasattr(self.core, 'ensure_slots'):
            return
        self.core.ensure_slots()
        from ...storage.store_settings import app_settings
        source = deepcopy(global_settings if isinstance(global_settings, dict) else get_settings(self.core.state))
        for other_root, slot in self.core.projects.items():
            if not has_settings(slot.state):
                continue
            merged = app_settings(state_settings(slot.state), source)
            merged["project_root"] = setting_value(slot.state, "project_root") or other_root
            if "pc_name" in source:
                merged["pc_name"] = source["pc_name"]
            if "pc_id" in source:
                merged["pc_id"] = source["pc_id"]
            set_state_settings(slot.state, merged)

    def save_report_section(self, key, opened):
        return self.core.call(self._save_report_section(key, opened))

    async def _save_report_section(self, key, opened):
        sections = self.core.store.save_report_section(key, opened)
        state_settings(self.core.state)["report_sections_open"] = sections
        self.sync_open_slots_settings(state_settings(self.core.state))
        self.core.publish()
        return dict(ok=True, report_sections_open=sections)

    def _ensure_cli_setup(self):
        if self.cli_setup_rows is None:
            self.cli_setup_rows = {name: cli_setup.initial_status(name) for name in cli_setup.COMMANDS}

    def _cli_setup_snapshot(self):
        return dict(ok=True, clis=deepcopy(list(self.cli_setup_rows.values())),
                    checking="check" in self.cli_setup_jobs)

    def get_cli_setup(self, refresh=False):
        return self.core.call(self._get_cli_setup(refresh))

    async def _get_cli_setup(self, refresh=False):
        if type(refresh) is not bool:
            raise ValueError(server_text(None, "settings_refresh_bool"))
        self._ensure_cli_setup()
        language = ui_language(None)
        language_changed = self.cli_setup_language != language
        if (refresh or language_changed or not self.cli_setup_checked) and not self.cli_setup_jobs:
            self.cli_setup_language = language
            self.cli_setup_check_key = "settings_cli_checking" if self.cli_setup_checked else "settings_cli_checking_updates"
            for row in self.cli_setup_rows.values():
                row.update(busy=True, message=server_text(None, self.cli_setup_check_key), error="")
            self.cli_setup_jobs["check"] = asyncio.create_task(self._check_cli_setup(not self.cli_setup_checked))
        elif language_changed and "check" in self.cli_setup_jobs:
            for row in self.cli_setup_rows.values():
                if row.get("busy"):
                    row["message"] = server_text(None, self.cli_setup_check_key)
        return self._cli_setup_snapshot()

    def _record_login(self, name):
        record_login = getattr(self.core.runner, "record_login", None)
        if record_login:
            record_login(name, self.cli_setup_rows[name].get("logged_in"))

    def _unverified_login(self, name):
        row = self.cli_setup_rows[name]
        row.update(logged_in=None, login_expiry_notice="", action="login" if row["installed"] else "install")

    def _discard_checks(self):
        discard_checks = getattr(self.core.runner, "discard_checks", None)
        if discard_checks:
            discard_checks()

    async def refresh_agents(self, discovered_agents=None):
        try:
            if discovered_agents is None:
                discovered_agents = await self.parts.usage.discover_agents(refresh=True)
            current_settings = state_settings(self.core.state)
            agents = self.parts.usage.agents(current_settings["worker"],
                                            current_settings["agents"], discovered_agents)
            discovered = {agent["name"]: agent for agent in agents}
            seen = set()
            for agent in current_settings["agents"]:
                seen.add(agent["name"])
                if agent["name"] in discovered:
                    for field in ("installed", "chat_enabled", "task_enabled", "reason"):
                        agent[field] = discovered[agent["name"]][field]
                    agent["capability_note"] = discovered[agent["name"]].get("capability_note", "")
                    if discovered[agent["name"]].get("checking"):
                        agent["checking"] = True
                    else:
                        agent.pop("checking", None)
            for agent in agents:
                if agent["name"] not in seen:
                    current_settings["agents"].append(agent)
            self.sync_open_slots_settings(current_settings)
            self.parts.hub.card_changed()
            self.core.publish()
        except Exception as err:
            store_records(self.core.store).error("settings_cli_refresh_failed",
                server_text(None, "settings_cli_refresh_failed", detail=err), project_root=self.core.root)

    async def _check_cli_setup(self, auto_update=False):
        try:
            names = list(cli_setup.COMMANDS)
            updates = {name: auto_update or self.cli_setup_rows[name].get("update_skip_reason") == "running"
                       for name in names}
            results = await asyncio.gather(*(cli_setup.run_setup(getattr(self.core.runner, 'connections', None), name, update=updates[name]) for name in names),
                                           return_exceptions=True)
            for name, result in zip(names, results):
                if isinstance(result, BaseException):
                    self.cli_setup_rows[name].update(busy=False, message=server_text(None, "settings_cli_status_failed"),
                                                      can_update=False,
                                                      update_available=False, error=server_text(None, "settings_cli_status_failed"))
                    if updates[name]:
                        self.cli_setup_rows[name].update(update_skip_reason="", update_error=server_text(None, "settings_cli_status_failed"))
                    self._unverified_login(name)
                else:
                    if (updates[name]
                            and result.get("version_state") == "automatic" and not result.get("update_error")):
                        self.parts.usage.usage_manager.availability_cache.expire(CLI_NAMES[name])
                    if not updates[name]:
                        result["update_error"] = self.cli_setup_rows[name].get("update_error", "")
                        result["update_skip_reason"] = self.cli_setup_rows[name].get("update_skip_reason", "")
                    self.cli_setup_rows[name] = result
                self._record_login(name)
            self._discard_checks()
            await self.refresh_agents()
            self.cli_setup_checked = True
        finally:
            self.cli_setup_jobs.pop("check", None)

    def run_cli_setup(self, name):
        return self.core.call(self._run_cli_setup(name))

    async def _run_cli_setup(self, name):
        self._ensure_cli_setup()
        if not isinstance(name, str) or name not in self.cli_setup_rows:
            raise ValueError(server_text(None, "cli_unsupported"))
        if "check" in self.cli_setup_jobs or name in self.cli_setup_jobs:
            return dict(ok=False, error=server_text(None, "settings_cli_job_running"))
        if not self.cli_setup_checked:
            return dict(ok=False, error=server_text(None, "settings_cli_check_first"))
        row = self.cli_setup_rows[name]
        action = row["action"]
        if action not in ("install", "login"):
            return dict(ok=False, error=server_text(None, "settings_cli_no_action"))
        row.update(busy=True, error="", message=server_text(None, "settings_cli_installing" if action == "install" else "settings_cli_login"))
        self.cli_setup_jobs[name] = asyncio.create_task(self._finish_cli_setup(name, action))
        return self._cli_setup_snapshot()

    async def _finish_cli_setup(self, name, action):
        def progress(message):
            fields = message if isinstance(message, dict) else {"message": message}
            self.core.loop.call_soon_threadsafe(self.cli_setup_rows[name].update, fields)

        try:
            try:
                result = await cli_setup.run_setup(getattr(self.core.runner, 'connections', None), name, action=action, progress=progress)
            except Exception:
                self.cli_setup_rows[name].update(message=server_text(None, "settings_cli_job_failed"),
                                                 error=server_text(None, "settings_cli_job_incomplete"))
                self._unverified_login(name)
            else:
                self.cli_setup_rows[name] = dict(result, busy=True)
                self.parts.usage.usage_manager.availability_cache.clear(CLI_NAMES[name])
            self._record_login(name)
            self._discard_checks()
            await self.refresh_agents()
        finally:
            self.cli_setup_rows[name]["busy"] = False
            self.cli_setup_jobs.pop(name, None)

    def _store_settings(self, values, *, partial=False):
        try:
            if partial:
                self.core.store.save_settings(values, partial=True)
            else:
                self.core.store.save_settings(values)
        except StoreError as err:
            self.core.record_storage_error(err)
            self.core.publish()
            raise

    def _apply_state_setting(self, key, value):
        if has_settings(self.core.state):
            state_settings(self.core.state)[key] = value
            self.sync_open_slots_settings(state_settings(self.core.state))
        self.core.publish()

    def save_text_scale(self, value):
        return self.core.call(self._save_text_scale(value))

    async def _save_text_scale(self, value):
        scale = normalize_text_scale(value)
        self._store_settings({"text_scale": scale}, partial=True)
        self.core.text_scale = scale
        self._apply_state_setting("text_scale", scale)
        return {"ok": True, "text_scale": scale}

    def save_agent_card_order(self, order):
        return self.core.call(self._save_agent_card_order(order))

    async def _save_agent_card_order(self, order):
        order = normalize_agent_card_order(order)
        self._store_settings({"agent_card_order": order}, partial=True)
        self._apply_state_setting("agent_card_order", list(order))
        return {"ok": True, "agent_card_order": order}

    def save_agent_profile(self, identity, model, effort, card=None):
        return self.core.call(self._save_agent_profile(identity, model, effort, card))

    async def _save_agent_profile(self, identity, model, effort, card=None):
        if not isinstance(identity, str) or not identity.strip():
            raise ValueError(server_text(None, "settings_ai_id_required"))
        agents = deepcopy(setting_value(self.core.state, "agents", []))
        agent = next((a for a in agents if a.get("identity") == identity
                      and a.get("installed") and a.get("chat_enabled")), None)
        if agent is None:
            raise ValueError(server_text(None, "settings_ai_unavailable"))
        if card is None:
            validate_agent_profile(agent, model, effort, choices=self.parts.usage.model_choices())
            agent.update(model=model, effort=effort)
        else:
            validate_card_profile(agent, card, model, effort, choices=self.parts.usage.model_choices())
            agent.setdefault("card_profiles", {})[card] = dict(model=model, effort=effort)
        settings = self.core.store.load_settings()
        saved_agents = deepcopy(settings.get("agents", []))
        target = next((a for a in saved_agents if a.get("identity") == identity), None)
        if target is None:
            target = next((a for a in saved_agents if not a.get("identity") and a.get("name") == agent.get("name")), None)
        if target is not None:
            if card is None:
                target.update(model=model, effort=effort)
            target["card_profiles"] = deepcopy(agent.get("card_profiles", {}))
        else:
            saved_agents = deepcopy(agents)
        settings["agents"] = saved_agents
        self._store_settings(settings)
        self._apply_state_setting("agents", agents)
        return {"ok": True, "agent": deepcopy(agent)}

    def save_settings(self, payload):
        return self.core.call(self.save_settings_async(payload))

    async def save_settings_async(self, payload):
        if not isinstance(payload, dict):
            raise ValueError(server_text(None, "settings_payload_object"))
        discovered = await self.parts.usage.discover_agents()
        async with self.parts.projects.switch_lock:
            return await self.save_settings_locked(payload, discovered=discovered)

    async def save_settings_locked(self, payload, *, discovered=None):
        if not isinstance(payload, dict):
            raise ValueError(server_text(None, "settings_payload_object"))
        if discovered is None:
            discovered = await self.parts.usage.discover_agents()

        changes = {}
        if "web_urls" in payload:
            changes["web_urls"] = normalize_web_urls(payload["web_urls"])
        if "web_names" in payload:
            changes["web_names"] = deepcopy(payload["web_names"])
        if "text_scale" in payload:
            changes["text_scale"] = normalize_text_scale(payload["text_scale"])

        raw_root = payload.get("project_root")
        if raw_root is not None and str(raw_root).strip():
            root = self.core.project_path(raw_root)
        elif self.core.root:
            root = self.core.root
        else:
            root = ""

        switching = bool(root and root != self.core.root)
        block = self.parts.projects.project_switch_block(allow_busy=True) if switching else None
        if block:
            raise RuntimeError(block)
        async with self.core.project_write_lock(root):
            return await self._save_project_settings(payload, changes, root, switching, discovered)

    async def _save_project_settings(self, payload, changes, root, switching, discovered):
        with project_access(self.core, root):
            if switching:
                if self.core.root:
                    self.core.assert_ready()
                candidate = await self.parts.projects.switch_target_state(root)
                target_baseline = deepcopy(candidate)
            else:
                candidate = self.core.snapshot()

            from ...storage.store_settings import normalize_user_name, app_settings, normalize_pet
            latest = self.core.store.load_settings()
            settings = app_settings(state_settings(candidate), latest)
            if "web_names" in changes:
                settings["web_names"] = normalize_web_names(changes["web_names"], current=latest["web_names"])
            for key in ("user_name", "operator_name", "worker"):
                if key in payload and payload[key] is not None:
                    normalize_user_name(payload[key])
            supplied_name = next((payload[key] for key in ("user_name", "operator_name", "worker")
                                  if key in payload and payload[key] is not None), None)
            worker = normalize_user_name(supplied_name) if supplied_name is not None else latest["worker"]
            if supplied_name is not None:
                changes.update(worker=worker, operator_name=worker)

            previous_agents = latest["agents"] or setting_value(self.core.state, "agents", [])
            if "agents" in payload and payload["agents"] is not None:
                selected = deepcopy(payload["agents"])
                for item in selected:
                    if not isinstance(item, dict):
                        continue
                    previous = next((a for a in previous_agents if a.get("name") == item.get("name")), {})
                    item.setdefault("card_profiles", deepcopy(previous.get("card_profiles", {})))
            else:
                selected = previous_agents
            agents = self.parts.usage.agents(worker, selected, deepcopy(discovered))
            if "agents" in payload and payload["agents"] is not None:
                for item in selected:
                    if not isinstance(item, dict) or ("model" not in item and "effort" not in item):
                        continue
                    previous = next((a for a in previous_agents if a.get("name") == item.get("name")), {})
                    base = dict(previous) if previous else {"name": item.get("name")}
                    model = item.get("model", base.get("model"))
                    effort = item.get("effort", base.get("effort") or "medium")
                    if model is not None:
                        validate_agent_profile(base, model, effort, choices=self.parts.usage.model_choices())
                changes["agents"] = agents
            changes["project_root"] = root
            for key in ("model_availability_check", "task_session_auto_reset", "desk_delegation_guide", "attention_flash", "ai_messages", "ai_messages_remote", "desk_memory", "desk_memory_dir", "desk_skills", "desk_skills_dir", "executor_auto", "bench_min_scores",
                        "bench_min_context", "bench_cost_tolerance", "delegation_max_running",
                        "retain_plan_files", "ui_language",
                        "ui_theme", "ui_theme_day_start", "ui_theme_day_end", "pet_enabled", "pet_choice", "pet_scene",
                        *SOUND_DEFAULTS, "usage_warn_percent", "usage_danger_percent", "context_warn_tokens",
                        "step_continue_five_hour", "claude_api_fallback", "hub_last_clone_parent",
                        "task_no_output_alert_seconds", "task_review_interval_seconds", "runtime_retention_days"):
                if key in payload:
                    changes[key] = deepcopy(payload[key])
            if "pc_name" in payload:
                changes["pc_name"] = payload["pc_name"]
            if "computer_start_folder" in payload:
                from ...storage.store_settings import normalize_computer_start_folder
                changes["computer_start_folder"] = normalize_computer_start_folder(payload["computer_start_folder"])
            settings.update({key: value for key, value in changes.items() if key != "web_names"})
            settings.update(worker=worker, operator_name=worker, agents=agents)
            validate_settings(settings)
            memory_touched = "desk_memory" in changes or "desk_memory_dir" in changes
            if memory_touched and settings.get("desk_memory", True) is not False:
                await asyncio.to_thread(prepare_memory_dir, self.core.store.data_dir, settings.copy())
            skills_changed = any(settings.get(key) != latest.get(key) for key in ("desk_skills", "desk_skills_dir"))
            if skills_changed and settings.get("desk_skills", True) is not False:
                await asyncio.to_thread(prepare_skills_dir, self.core.store.data_dir, settings.copy())
            if "pet_enabled" in payload and "pet_choice" not in payload:
                settings.pop("pet_choice", None)
            normalize_pet(settings)
            set_state_settings(candidate, settings)
            normalize_state_recipients(candidate)
            previous_state, previous_root = self.core.state, self.core.root
            if switching:
                self.core.root = root
                self.core.state = target_baseline
                state_edit.reloaded(self.core)

            if root:
                try:
                    set_state_settings(candidate, app_settings(settings, state_settings(previous_state)))
                    before = {room["id"]: room for room in all_rooms(self.core.state)}
                    await state_edit.put_async(self.core, candidate, app=True, project=True,
                                   rooms=[room["id"] for room in all_rooms(candidate) if room != before.get(room["id"])])
                    if not self.parts.projects.slot_busy(root):
                        self.core.pending_owners.clear()
                        self.core.pending_results.clear()
                except BaseException:
                    if switching:
                        self.core.root = previous_root
                    raise

            try:
                saved = self.core.store.save_settings(changes, partial=True, discovered_agents=agents)
            except StoreError as err:
                if switching:
                    self.core.root = previous_root
                self.core.record_storage_error(err)
                if not switching:
                    set_state_settings(self.core.state, app_settings(state_settings(self.core.state), state_settings(previous_state)))
                self.core.publish()
                raise

            if not root:
                self.core.state = candidate
            settings = app_settings(settings, saved)
            settings["agents"] = self.parts.usage.agents(saved["worker"], saved["agents"], discovered)
            set_state_settings(self.core.state, settings)
            self.parts.remote.peers.refresh()
            self.core.web_urls = deepcopy(saved["web_urls"])
            self.core.web_names = deepcopy(saved["web_names"])
            self.core.text_scale = saved["text_scale"]
            self.core.operator_name = saved["worker"]
            self.core.storage_error = None
            self.parts.usage.usage_manager.model_availability_check = settings.get("model_availability_check", True)
            self.sync_open_slots_settings(state_settings(self.core.state))
            if switching:
                self.parts.projects.ensure_project_map()
                if root:
                    await self.parts.chat.reconcile_schedules(root)
                self.parts.hub.schedule_project(root)
            if memory_touched and settings.get("desk_memory") is True:
                preload_frequent_entries(self.core.store.data_dir, settings.copy())
            self.core.publish()
            return {"ok": True}

    def get_common_rules(self):
        return self.core.call(self._get_common_rules())

    async def _get_common_rules(self):
        return await asyncio.to_thread(desk_rules.rules_status, self.core.store.data_dir)

    def open_common_rules(self):
        return self.core.call(self._open_common_rules())

    async def _open_common_rules(self):
        return await asyncio.to_thread(external_open.open_rules_file, desk_rules.rules_path(self.core.store.data_dir))

    def save_ui_prefs(self, prefs):
        return self.core.call(self._save_ui_prefs(prefs))

    async def _save_ui_prefs(self, prefs):
        if not isinstance(prefs, dict):
            raise ValueError(server_text(None, "settings_ui_prefs_object"))
        await state_edit.edit_async(self.core, lambda state: ui_prefs(state).update(prefs), project=True)
        return {"ok": True, "ui_prefs": ui_prefs(self.core.state)}

    def select_folder(self):
        folder_dialog = self.parts.window.folder_dialog
        if callable(folder_dialog):
            res = folder_dialog()
            if isinstance(res, (list, tuple)) and res:
                return {"ok": True, "path": res[0]}
            elif isinstance(res, str) and res:
                return {"ok": True, "path": res}
            return {"ok": False, "cancelled": True}
        return {"ok": False, "error": server_text(None, "settings_folder_dialog_unsupported")}

    def open_external(self, url):
        return self.core.call(self._open_external(url))

    async def _open_external(self, url):
        return open_url(url)

    def reveal_path(self, path):
        return self.core.call(self._reveal_path(path))

    async def _reveal_path(self, path):
        return external_open.reveal_path(path, self.core.root)

    def resolve_artifact(self, payload):
        return self.core.call(self._resolve_artifact(payload))

    def read_artifact_image(self, payload):
        return self.core.call(self._read_artifact_image(payload))

    def read_artifact_text(self, payload):
        return self.core.call(self._read_artifact_text(payload))

    def check_artifacts(self, payload):
        return self.core.call(self._check_artifacts(payload))

    def _artifact_root(self, payload):
        from ...storage.store_settings import normalize_project_root
        if not isinstance(payload, dict):
            raise ValueError(server_text(None, "project_changed_reopen"))
        requested, current = payload.get("project_root"), str(self.core.root or "")
        if (normalize_project_root(requested) if requested else "") != current:
            raise ValueError(server_text(None, "project_changed_reopen"))
        return self.core.root

    async def _artifact_work(self, payload, work, *args):
        result = await asyncio.to_thread(work, *args)
        self._artifact_root(payload)
        return result

    async def _resolve_artifact(self, payload):
        from ...shell.artifact_preview import resolve_target
        root = self._artifact_root(payload)
        target = await self._artifact_work(payload, resolve_target, payload.get("target"), root,
                                           payload.get("path_only") is True)
        return {"ok": True, "target": target}

    async def _read_artifact_image(self, payload):
        import base64
        import mimetypes
        from pathlib import Path
        from ...shell.artifact_preview import resolve_target
        root = self._artifact_root(payload)
        raw = payload.get("target")

        def load():
            target = resolve_target(raw, root)
            if target["kind"] != "image" or target["status"] != "ready":
                raise ValueError(server_text(None, "settings_artifact_image_only"))
            path = Path(target["display_path"])
            limit = 32 * 1024 * 1024
            with path.open("rb") as stream:
                content = stream.read(limit + 1)
            if len(content) > limit:
                raise ValueError(server_text(None, "settings_artifact_image_too_large"))
            return target, path, content

        def encode(target, path, content):
            if resolve_target(raw, root)["display_marker"] != target["display_marker"]:
                raise ValueError(server_text(None, "settings_artifact_image_saving"))
            mime = mimetypes.guess_type(path.name)[0] or "image/png"
            return f"data:{mime};base64," + base64.b64encode(content).decode("ascii")

        target, path, content = await self._artifact_work(payload, load)
        data_url = await self._artifact_work(payload, encode, target, path, content)
        return {"ok": True, "target": target, "data_url": data_url}

    async def _read_artifact_text(self, payload):
        from ...shell.artifact_preview import read_text
        root = self._artifact_root(payload)
        return {"ok": True, **await self._artifact_work(payload, read_text, payload.get("target"), root)}

    async def _check_artifacts(self, payload):
        from ...shell.artifact_preview import resolve_target
        root = self._artifact_root(payload)
        paths = payload.get("targets")
        if not isinstance(paths, list) or len(paths) > 64:
            raise ValueError(server_text(None, "settings_artifact_targets_limit"))

        def check():
            targets = []
            for path in paths:
                try:
                    targets.append(resolve_target(path, root))
                except (ValueError, OSError) as exc:
                    targets.append({"path": path, "status": "error", "error": str(exc)})
            return targets

        return {"ok": True, "targets": await self._artifact_work(payload, check)}
