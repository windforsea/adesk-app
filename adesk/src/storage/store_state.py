from __future__ import annotations

from ..texts import server_text
import unicodedata
from copy import deepcopy

from ..fileio import file_mutex
from ..identity import ensure_agent_ids
from .store_settings import (
    APPEARANCE_DEFAULTS,
    PROJECT_SETTING_KEYS,
    REMOVED_SETTING_KEYS,
    REPORT_SECTION_KEYS,
    SETTINGS_DEFAULTS,
    USAGE_DEFAULTS,
    drop_retired_cards,
    fill_settings_defaults,
    migrate_replaced_models,
    normalize_computer_start_folder,
    normalize_pet,
    normalize_text_scale,
    normalize_user_name,
    normalize_web_names,
    normalize_web_urls,
    remember_ui_language,
    validate_appearance_settings,
    validate_settings,
)


def load_settings(store) -> dict:
    from .store import StoreError, _read_object

    value = _read_object(store.data_dir / "settings.json")
    if value is not None:
        if type(value.get("schema_version")) is not int or value["schema_version"] != 1:
            raise StoreError(server_text(None, "storage_settings_schema"))
        settings = value.get("settings")
        if isinstance(settings, dict):
            for key in REMOVED_SETTING_KEYS:
                settings.pop(key, None)
            migrate_replaced_models(settings)
            drop_retired_cards(settings)
            settings["project_root"] = store.records.pc().get("active_project", settings.get("project_root", ""))
            settings["worker"] = settings["operator_name"] = settings.pop("user_name", "")
            defaulted_keys = SETTINGS_DEFAULTS.keys() - settings.keys()
            fill_settings_defaults(settings)
        try:
            validate_settings(settings)
        except ValueError as exc:
            raise StoreError(server_text(None, "storage_settings_invalid")) from exc
        if "web_urls" in settings and settings["web_urls"] is not None:
            settings["web_urls"] = normalize_web_urls(settings["web_urls"])
        if "web_names" in settings:
            settings["web_names"] = normalize_web_names(settings["web_names"])
        if "text_scale" in settings:
            settings["text_scale"] = normalize_text_scale(settings["text_scale"])
        normalize_pet(settings)
        store._settings_defaulted_keys = defaulted_keys
        remember_ui_language(settings)
        return settings
    store._settings_defaulted_keys = {key for key, value in SETTINGS_DEFAULTS.items() if value is not None}
    remember_ui_language(None)
    return fill_settings_defaults({})


def agent_ids(store, *, writer) -> dict:
    from .store import StoreError, _read_object

    path = store.data_dir / "settings.json"
    with store._mutex, file_mutex(path.with_suffix(".lock")):
        value = _read_object(path)
        if value is None:
            value = {"schema_version": 1, "settings": {"user_name": "", "project_root": "", "agents": []}}
        if value.get("schema_version") != 1 or not isinstance(value.get("settings"), dict):
            raise StoreError(server_text(None, "storage_settings_invalid"))
        settings = value["settings"]
        if "agent_ids" in settings and settings["agent_ids"] is None:
            raise ValueError(server_text(None, "storage_agent_ids_keep"))
        ids = ensure_agent_ids(settings.get("agent_ids"))
        if "agent_ids" not in settings:
            settings["agent_ids"] = ids
            writer(path, value)
        return ids


def _normalize_saved_settings(snapshot):
    if "computer_start_folder" in snapshot:
        snapshot["computer_start_folder"] = normalize_computer_start_folder(
            snapshot["computer_start_folder"], check_exists=False
        )
    name = normalize_user_name(next((snapshot[key] for key in ("user_name", "operator_name", "worker")
                                     if key in snapshot and snapshot[key] is not None), ""))
    snapshot["worker"] = snapshot["operator_name"] = name
    snapshot.pop("user_name", None)
    if "operator_name" in snapshot and isinstance(snapshot["operator_name"], str):
        if not any(ord(c) < 32 or ord(c) == 127 or unicodedata.category(c) == "Cc" for c in snapshot["operator_name"]):
            snapshot["operator_name"] = snapshot["operator_name"].strip()
    if "web_urls" in snapshot and snapshot["web_urls"] is not None:
        snapshot["web_urls"] = normalize_web_urls(snapshot["web_urls"])
    if "web_names" in snapshot:
        snapshot["web_names"] = normalize_web_names(snapshot["web_names"])
    if "text_scale" in snapshot:
        snapshot["text_scale"] = normalize_text_scale(snapshot["text_scale"])
    validate_settings(snapshot)
    if "pet_choice" in snapshot or "pet_enabled" in snapshot:
        normalize_pet(snapshot)


def save_settings(store, settings: dict, *, writer, partial=False, discovered_agents=()) -> dict | None:
    from .store import StoreError, _read_object

    snapshot = deepcopy(settings)
    if not partial:
        _normalize_saved_settings(snapshot)
    path = store.data_dir / "settings.json"
    try:
        with store._mutex, file_mutex(path.with_suffix(".lock")):
            current = _read_object(path)
            if partial:
                latest = load_settings(store)
                if "web_names" in snapshot:
                    snapshot["web_names"] = normalize_web_names(snapshot["web_names"], latest["web_names"])
                if "pet_enabled" in snapshot and "pet_choice" not in snapshot:
                    latest.pop("pet_choice", None)
                if "agents" not in snapshot and discovered_agents:
                    known = {agent["name"] for agent in latest["agents"]}
                    latest["agents"].extend(deepcopy(agent) for agent in discovered_agents
                                            if agent["name"] not in known)
                latest.update(snapshot)
                snapshot = latest
                _normalize_saved_settings(snapshot)
            if current and "report_sections_open" in current.get("settings", {}):
                snapshot["report_sections_open"] = deepcopy(current["settings"]["report_sections_open"])
            for key in (PROJECT_SETTING_KEYS - {"project_root"}).union(REMOVED_SETTING_KEYS):
                snapshot.pop(key, None)
            saved_usage = {key: value for key, value in (current or {}).get("settings", {}).items()
                           if key in USAGE_DEFAULTS}
            validate_settings({**saved_usage, **snapshot})
            existing_ids = (current or {}).get("settings", {}).get("agent_ids")
            if current and "agent_ids" in current["settings"] and existing_ids is None:
                raise ValueError(server_text(None, "storage_agent_ids_keep"))
            if existing_ids is not None:
                snapshot["agent_ids"] = ensure_agent_ids(existing_ids)
            elif "agent_ids" in snapshot:
                snapshot["agent_ids"] = ensure_agent_ids(snapshot["agent_ids"])
            snapshot["user_name"] = snapshot.pop("worker")
            snapshot.pop("operator_name", None)
            snapshot.pop("pc_id", None)
            pc_changes = dict(active_project=snapshot.pop("project_root"))
            from ..project.computer_project import is_computer_project
            recent = [r for r in store.records.pc().get("recent_projects", [])
                      if not is_computer_project(r, store.data_dir)]
            if (pc_changes["active_project"] and pc_changes["active_project"] not in recent
                    and not is_computer_project(pc_changes["active_project"], store.data_dir)):
                recent = [pc_changes["active_project"], *recent]
            pc_changes["recent_projects"] = recent
            if "pc_name" in snapshot:
                pc_changes["name"] = snapshot.pop("pc_name")
            saved = (current or {}).get("settings")
            for key, value in (saved.items() if isinstance(saved, dict) else ()):
                if ((key not in snapshot or (not partial and key in store._settings_defaulted_keys
                                             and snapshot[key] == SETTINGS_DEFAULTS[key]))
                        and key not in PROJECT_SETTING_KEYS and key not in REMOVED_SETTING_KEYS
                        and key not in ("deleted_at", "project_root", "pc_id", "pc_name", "operator_name", "worker")):
                    snapshot[key] = value
            validate_appearance_settings({key: snapshot.get(key, default) for key, default in APPEARANCE_DEFAULTS.items()})
            normalize_pet(snapshot)
            writer(path, {"schema_version": 1, "settings": snapshot})
            store.records.save_pc(pc_changes)
            store._settings_defaulted_keys = set()
            remember_ui_language(snapshot)
            if partial:
                return load_settings(store)
    except (OSError, TimeoutError, TypeError, ValueError) as exc:
        raise StoreError(server_text(None, "storage_settings_save_failed")) from exc


def save_report_section(store, key, opened, *, writer):
    from .store import StoreError, _read_object

    if key not in REPORT_SECTION_KEYS or type(opened) is not bool:
        raise ValueError(server_text(None, "storage_report_section_invalid"))
    path = store.data_dir / "settings.json"
    try:
        with store._mutex, file_mutex(path.with_suffix(".lock")):
            current = _read_object(path)
            if current is None:
                raise ValueError(server_text(None, "storage_settings_save_first"))
            sections = current["settings"].setdefault("report_sections_open", {})
            sections[key] = opened
            writer(path, current)
            return deepcopy(sections)
    except (OSError, TimeoutError, TypeError, ValueError) as exc:
        raise StoreError(server_text(None, "storage_report_section_save_failed")) from exc
