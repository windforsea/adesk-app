from __future__ import annotations

import ipaddress
import math
import os
import re
import unicodedata
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from ..identity import CLI_PROVIDERS, agent_identity, ensure_agent_ids, is_valid_agent_id
from . import ui_locale
from .store_sound import SOUND_DEFAULTS, validate_sound_settings


def is_finite_number(value: object) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def has_control_chars(text: str) -> bool:
    return any(unicodedata.category(c) in ("Cc", "Cf") for c in text)


def _has_cc_chars(text: str) -> bool:
    return any(unicodedata.category(c) == "Cc" for c in text)


DEFAULT_WEB_URLS = {
    "left": "https://www.google.com/",
    "right": "https://gemini.google.com/app",
}

PET_DEFAULTS = dict(pet_enabled=True, pet_choice="ai")
PET_CHOICES = ("cream", "white", "ai", "none")
PET_SCENES = ("meadow", "winter")
STEP_DEFAULTS = dict(step_continue_five_hour=20, claude_api_fallback=False)
TASK_TIME_DEFAULTS = dict(task_no_output_alert_seconds=900, task_review_interval_seconds=1800)
USAGE_DEFAULTS = dict(usage_warn_percent=40, usage_danger_percent=20)
APPEARANCE_DEFAULTS = dict(ui_theme="system", ui_theme_day_start="07:00", ui_theme_day_end="19:00")

DEFAULT_WEB_NAMES = {"left": "Google", "right": "GEMINI"}

SETTINGS_DEFAULTS = {
    "worker": "", "operator_name": None, "user_name": None, "agent_ids": None,
    "project_root": "", "agents": [],
    "web_urls": DEFAULT_WEB_URLS, "web_names": DEFAULT_WEB_NAMES, "text_scale": 1.0,
    "agent_card_order": [],
    "context_warn_tokens": 270000, "runtime_retention_days": 14,
    "executor_auto": False, "task_session_auto_reset": False,
    "model_availability_check": True, "desk_delegation_guide": True, "attention_flash": True,
    "hub_port": 47820, "hub_last_clone_parent": "", "hub_region": "",
    "desk_memory": True, "desk_memory_dir": "",
    "computer_start_folder": os.path.normcase(str(Path.home().resolve())),
    "executor_thresholds": {"five_hour": 5, "weekly": 5}, "delegation_table": {},
    "bench_min_scores": {}, "bench_min_context": {}, "bench_cost_tolerance": 0.05,
    "usage_weekly_per_five_hour": {"codex": 15, "claude": 13, "agy": 25}, "delegation_max_running": 5,
    "retain_plan_files": False, "report_sections_open": {},
    "last_recipient_target": "",
    "last_recipient_card": "",
    "ui_language": None, "pet_scene": None,
    **STEP_DEFAULTS, **TASK_TIME_DEFAULTS, **APPEARANCE_DEFAULTS,
    **PET_DEFAULTS, **USAGE_DEFAULTS, **SOUND_DEFAULTS,
}


def fill_settings_defaults(settings):
    for key, value in SETTINGS_DEFAULTS.items():
        if key not in settings and value is not None:
            settings[key] = deepcopy(value)
    return settings

REMOVED_SETTING_KEYS = ("chat_command_timeout_minutes", "chat_command_max_running", "chat_command_log_max_mb",
                        "delegation_max_parallel", "chat_delegation_max_running", "bench_surplus_half_life",
                        "glass_opacity", "glass_blur", "glass_enabled", "antigravity_allowed",
                        "extension_panel_enabled", "extension_panel_dir")

PROJECT_DEFAULTS = dict(test_enabled=False, assertion_judge_enabled=False)
PROJECT_STATE_KEYS = {"ui_prefs", "plan_file_retention", *PROJECT_DEFAULTS}
PROJECT_SETTING_KEYS = {"project_root", "deleted_at", *PROJECT_STATE_KEYS}
REPORT_SECTION_KEYS = {"files", "deviations", "open_issues", "checks", "original", "raw", "cost",
                       "new_files", "stale_rows", "misplaced_rows", "unchanged_rows",
                       "committed_files", "preexisting_changes", "assertion_changes",
                       "action_proposal", "action_question", "action_result", "action_step"}
PC_SETTING_KEYS = {"pc_name", "pc_id"}
ROOM_SETTING_KEYS = {"executor_auto", "task_session_auto_reset"}
APP_SETTING_KEYS = {
    "worker", "operator_name", "user_name", "agents", "agent_ids", "web_urls", "web_names", "text_scale",
    "agent_card_order",
    "context_warn_tokens", "runtime_retention_days",
    "model_availability_check", "desk_delegation_guide", "attention_flash", "desk_memory", "desk_memory_dir",
    "hub_port", "hub_last_clone_parent", "hub_region",
    "executor_thresholds", "delegation_table", "bench_min_scores",
    "bench_min_context", "bench_cost_tolerance", "usage_weekly_per_five_hour", "delegation_max_running",
    "retain_plan_files", "report_sections_open", "last_recipient_target", "last_recipient_card",
    "computer_start_folder", "ui_language", "pet_scene",
    *STEP_DEFAULTS, *TASK_TIME_DEFAULTS, *APPEARANCE_DEFAULTS, *PET_DEFAULTS, *USAGE_DEFAULTS, *SOUND_DEFAULTS,
}

def default_ui_language():
    return ui_locale.system_ui_language()

_saved_ui_language = {"value": None}


def remember_ui_language(settings):
    value = settings.get("ui_language") if isinstance(settings, dict) else None
    _saved_ui_language["value"] = value if value in ui_locale.UI_LANGUAGES else None


def ui_language(settings):
    value = settings.get("ui_language") if isinstance(settings, dict) else None
    if value not in ui_locale.UI_LANGUAGES:
        value = _saved_ui_language["value"]
    return value if value in ui_locale.UI_LANGUAGES else default_ui_language()


def _text(message_key, /, **values):
    from ..texts import server_text
    return server_text(None, message_key, **values)


def app_settings(project, global_settings):
    result = {k: deepcopy(v) for k, v in project.items() if k not in APP_SETTING_KEYS}
    result.update({k: deepcopy(v) for k, v in global_settings.items()
                   if k not in PROJECT_SETTING_KEYS | PC_SETTING_KEYS})
    return result


REPLACED_MODELS = {
    "gemini-3.8-flash": "gemini-helium",
    "gemini-4-argon": "gemini-helium",
    "gemini-4-hydrogen": "gemini-helium",
    "gpt-6.2-astra": "gpt-6.3-astra",
    "claude-opus-5-5": "claude-opus-5-6",
    "claude-sonnet-5-5": "claude-sonnet-5-6",
    "grok-build": "grok-4.7",
}


def migrate_replaced_models(settings):
    from ..cli_runner.defaults import DEFAULT_ENGINE_EFFORTS, DEFAULT_ENGINE_MODELS
    from ..project.room_recipient import dedicated_card_models, validate_agent_profile

    profiles = [agent for agent in settings.get("agents") or () if isinstance(agent, dict)]
    table = settings.get("delegation_table")
    for row in (table.values() if isinstance(table, dict) else ()):
        if isinstance(row, dict):
            profiles.extend(row.get(k) for k in ("first", "second") if isinstance(row.get(k), dict))
    for profile in profiles:
        if profile.get("model") in REPLACED_MODELS:
            profile["model"] = REPLACED_MODELS[profile["model"]]
    for agent in settings.get("agents") or ():
        if not isinstance(agent, dict):
            continue
        name = agent.get("name")
        if agent.get("model") in dedicated_card_models(name) and name in DEFAULT_ENGINE_MODELS:
            default_model = DEFAULT_ENGINE_MODELS[name]
            agent["model"] = default_model
            if "effort" in agent:
                try:
                    validate_agent_profile(agent, default_model, agent["effort"])
                except ValueError:
                    agent["effort"] = DEFAULT_ENGINE_EFFORTS.get(name, "medium")


def drop_retired_cards(settings):
    from ..usage.parse_helpers import model_limit_groups_for, usage_pool_keys
    for agent in settings.get("agents") or ():
        cards = agent.get("card_profiles") if isinstance(agent, dict) else None
        if isinstance(cards, dict):
            kept = {group["group_key"] for group in model_limit_groups_for(agent.get("name"))}
            for card in set(cards) - kept:
                del cards[card]
    ratios = settings.get("usage_weekly_per_five_hour")
    if isinstance(ratios, dict):
        for key in set(ratios) - usage_pool_keys():
            del ratios[key]


def normalize_pet(settings):
    legacy = "cream" if settings.get("pet_enabled") is True else "none"
    choice = settings.get("pet_choice", legacy if "pet_enabled" in settings else PET_DEFAULTS["pet_choice"])
    if choice not in PET_CHOICES:
        raise ValueError(_text("settings_pet_choice"))
    settings.update(pet_choice=choice, pet_enabled=choice != "none")


def _validate_web_slots(value: object, object_key: str, keys_key: str) -> None:
    if not isinstance(value, dict):
        raise ValueError(_text(object_key))
    if set(value.keys()) - {"left", "right"}:
        raise ValueError(_text(keys_key))


def normalize_web_urls(value: object) -> dict:
    if value is None:
        return deepcopy(DEFAULT_WEB_URLS)
    _validate_web_slots(value, "settings_web_urls_object", "settings_web_urls_keys")
    result = {}
    for slot in ("left", "right"):
        raw = value.get(slot)
        if raw is None:
            result[slot] = DEFAULT_WEB_URLS[slot]
            continue
        if not isinstance(raw, str):
            raise ValueError(_text("settings_web_url_text", slot=slot))
        if has_control_chars(raw):
            raise ValueError(_text("settings_web_url_control", slot=slot))
        trimmed = raw.strip()
        if not trimmed:
            result[slot] = DEFAULT_WEB_URLS[slot]
            continue
        if any(c.isspace() for c in trimmed):
            raise ValueError(_text("settings_web_url_space", slot=slot))
        try:
            parsed = urlparse(trimmed)
        except ValueError as exc:
            raise ValueError(_text("settings_web_url_host", slot=slot)) from exc
        if parsed.scheme.lower() not in ("http", "https"):
            raise ValueError(_text("settings_web_url_scheme", slot=slot, scheme=parsed.scheme))
        if not parsed.netloc:
            raise ValueError(_text("settings_web_url_host", slot=slot))
        try:
            hostname = parsed.hostname
        except ValueError as exc:
            raise ValueError(_text("settings_web_url_host", slot=slot)) from exc
        if not hostname:
            raise ValueError(_text("settings_web_url_host", slot=slot))
        if ".." in hostname or hostname.startswith(".") or hostname.endswith("."):
            raise ValueError(_text("settings_web_url_host", slot=slot))
        try:
            ipaddress.ip_address(hostname)
        except ValueError:
            try:
                ascii_host = hostname.encode("idna").decode("ascii")
            except UnicodeError as exc:
                raise ValueError(_text("settings_web_url_host", slot=slot)) from exc
            labels = ascii_host.split(".")
            if len(ascii_host) > 253 or all(label.isdigit() for label in labels) or any(
                re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label) is None for label in labels
            ):
                raise ValueError(_text("settings_web_url_host", slot=slot))
        try:
            port = parsed.port
        except ValueError as exc:
            raise ValueError(_text("settings_web_url_port", slot=slot)) from exc
        if port is not None and not (1 <= port <= 65535):
            raise ValueError(_text("settings_web_url_port_range", slot=slot))
        result[slot] = trimmed
    return result


def normalize_text_scale(value: object = 1.0) -> float:
    if type(value) not in (int, float) or value not in (0.9, 1.0, 1.15, 1.3, 1.5):
        raise ValueError(_text("settings_text_scale"))
    return float(value)


def normalize_web_names(value: object, current: dict | None = None) -> dict:
    if value is None:
        return deepcopy(DEFAULT_WEB_NAMES)
    _validate_web_slots(value, "settings_web_names_object", "settings_web_names_keys")
    result = {}
    for slot in ("left", "right"):
        if slot in value:
            raw = value[slot]
            if raw is None:
                result[slot] = DEFAULT_WEB_NAMES[slot]
                continue
            if not isinstance(raw, str):
                raise ValueError(_text("settings_web_name_text", slot=slot))
            if _has_cc_chars(raw):
                raise ValueError(_text("settings_web_name_control", slot=slot))
            if any(ord(c) in (0xFFFE, 0xFFFF) or (0xFDD0 <= ord(c) <= 0xFDEF) for c in raw):
                raise ValueError(_text("settings_web_name_noncharacter", slot=slot))
            trimmed = raw.strip()
            if not trimmed:
                result[slot] = DEFAULT_WEB_NAMES[slot]
                continue
            if len(trimmed) > 80:
                raise ValueError(_text("settings_web_name_length", slot=slot))
            result[slot] = trimmed
        else:
            if current and isinstance(current, dict) and isinstance(current.get(slot), str) and current.get(slot, "").strip():
                result[slot] = current[slot].strip()
            else:
                result[slot] = DEFAULT_WEB_NAMES[slot]
    return result


def _validate_ui_prefs(prefs: object) -> None:
    if not isinstance(prefs, dict):
        raise ValueError(_text("settings_ui_prefs_object_key"))
    if type(prefs.get("left_collapsed")) is not bool:
        raise ValueError(_text("settings_ui_prefs_left"))
    if type(prefs.get("right_collapsed")) is not bool:
        raise ValueError(_text("settings_ui_prefs_right"))


def normalize_project_root(project_root: str | Path) -> str:
    if not isinstance(project_root, (str, Path)) or not str(project_root).strip():
        raise ValueError(_text("settings_project_root_required"))
    path = Path(project_root)
    if not path.is_absolute():
        raise ValueError(_text("settings_project_root_absolute"))
    return os.path.normcase(str(path.resolve()))


def normalize_saved_settings_fields(settings: dict) -> None:
    operator_name = settings.get("operator_name")
    if isinstance(operator_name, str) and not _has_cc_chars(operator_name):
        settings["operator_name"] = operator_name.strip()
    if settings.get("web_urls") is not None:
        settings["web_urls"] = normalize_web_urls(settings["web_urls"])
    if "web_names" in settings:
        settings["web_names"] = normalize_web_names(settings["web_names"])


def normalize_user_name(value):
    if not isinstance(value, str):
        raise ValueError(_text("settings_user_name_text"))
    if _has_cc_chars(value):
        raise ValueError(_text("settings_user_name_control"))
    value = value.strip()
    if len(value) > 80:
        raise ValueError(_text("settings_user_name_length"))
    if value:
        agent_identity("Codex", value)
    return value


def normalize_computer_start_folder(value, *, check_exists=True):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(_text("settings_start_folder_text"))
    if _has_cc_chars(value):
        raise ValueError(_text("settings_start_folder_control"))
    path = Path(value.strip())
    if not path.is_absolute():
        raise ValueError(_text("settings_start_folder_absolute"))
    if check_exists and not path.is_dir():
        raise ValueError(_text("settings_start_folder_exists"))
    return normalize_project_root(path)


def validate_appearance_settings(settings: dict) -> None:
    if "ui_theme" in settings and settings["ui_theme"] not in ("system", "light", "dark", "auto"):
        raise ValueError(_text("settings_ui_theme"))
    if "pet_scene" in settings and settings["pet_scene"] not in PET_SCENES:
        raise ValueError(_text("settings_pet_scene"))
    for key in ("ui_theme_day_start", "ui_theme_day_end"):
        if key in settings:
            value = settings[key]
            if not isinstance(value, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value):
                raise ValueError(_text("settings_ui_theme_day_time", key=key))
    if "ui_theme_day_start" in settings and settings["ui_theme_day_start"] == settings.get("ui_theme_day_end"):
        raise ValueError(_text("settings_ui_theme_day_same"))


def normalize_agent_card_order(value: object) -> list[str]:
    if (not isinstance(value, list) or not all(is_valid_agent_id(item) for item in value)
            or len(set(value)) != len(value)):
        raise ValueError(_text("settings_agent_card_order"))
    return list(value)


def validate_settings(settings: dict) -> None:
    if not isinstance(settings, dict):
        raise ValueError(_text("settings_object"))
    validate_sound_settings(settings, _text)
    if "hub_port" in settings:
        port = settings["hub_port"]
        if type(port) is not int or not 1024 <= port <= 65535:
            raise ValueError(_text("settings_hub_port"))
    if "hub_last_clone_parent" in settings and not isinstance(settings["hub_last_clone_parent"], str):
        raise ValueError(_text("settings_hub_clone_parent"))
    if "hub_region" in settings:
        region = settings["hub_region"]
        if not isinstance(region, str) or (region.strip() and not re.fullmatch(r"[a-zA-Z0-9-]+", region.strip())):
            raise ValueError(_text("hub_tailcat_region_change_failed"))
    if "claude_api_fallback" in settings and type(settings["claude_api_fallback"]) is not bool:
        raise ValueError(_text("settings_claude_api_fallback"))
    if "computer_start_folder" in settings:
        normalize_computer_start_folder(settings["computer_start_folder"], check_exists=False)
    if "ui_language" in settings and settings["ui_language"] not in ui_locale.UI_LANGUAGES:
        raise ValueError(_text("settings_ui_language"))
    sections = settings.get("report_sections_open", {})
    if (not isinstance(sections, dict) or sections.keys() - REPORT_SECTION_KEYS
            or any(type(v) is not bool for v in sections.values())):
        raise ValueError(_text("settings_report_sections"))
    if "agent_ids" in settings:
        if settings["agent_ids"] is None:
            raise ValueError(_text("settings_agent_ids"))
        ensure_agent_ids(settings["agent_ids"])
    worker = settings.get("worker")
    if not isinstance(worker, str) or worker != worker.strip():
        raise ValueError(_text("settings_worker_text"))
    if worker:
        agent_identity("Codex", worker)
    root = settings.get("project_root")
    if not isinstance(root, str):
        raise ValueError(_text("settings_project_root_text"))
    if root:
        normalize_project_root(root)
    agents = settings.get("agents")
    if not isinstance(agents, list) or any(not isinstance(agent, dict) for agent in agents):
        raise ValueError(_text("settings_agents_array"))
    from ..cli_runner.defaults import DEFAULT_ENGINE_EFFORTS
    from ..project.room_recipient import validate_agent_profile, validate_card_profile
    for agent in agents:
        if "model" in agent:
            effort = agent["effort"] if "effort" in agent else DEFAULT_ENGINE_EFFORTS.get(agent.get("name"), "medium")
            validate_agent_profile(agent, agent["model"], effort)
        profiles = agent.get("card_profiles", {})
        if not isinstance(profiles, dict):
            raise ValueError(_text("settings_card_profiles_object"))
        for card, profile in profiles.items():
            if not isinstance(profile, dict) or set(profile) != {"model", "effort"}:
                raise ValueError(_text("settings_card_profile_fields"))
            validate_card_profile(agent, card, profile["model"], profile["effort"])
    if "operator_name" in settings:
        op = settings["operator_name"]
        if op is not None:
            if not isinstance(op, str):
                raise ValueError(_text("settings_operator_text"))
            if _has_cc_chars(op):
                raise ValueError(_text("settings_operator_control"))
            if len(op.strip()) > 80:
                raise ValueError(_text("settings_operator_length"))
            if op != op.strip():
                raise ValueError(_text("settings_operator_trimmed"))
    if "pc_name" in settings:
        name = settings["pc_name"]
        if not isinstance(name, str) or not name.strip() or len(name) > 80 or any(ord(c) < 32 for c in name):
            raise ValueError(_text("settings_pc_name"))
    if "web_urls" in settings:
        urls = settings["web_urls"]
        if urls is not None:
            normalize_web_urls(urls)
    if "text_scale" in settings:
        normalize_text_scale(settings["text_scale"])
    if "agent_card_order" in settings:
        normalize_agent_card_order(settings["agent_card_order"])
    validate_appearance_settings(settings)
    if "pet_enabled" in settings and type(settings["pet_enabled"]) is not bool:
        raise ValueError(_text("settings_pet_enabled"))
    if "pet_choice" in settings and settings["pet_choice"] not in PET_CHOICES:
        raise ValueError(_text("settings_pet_choice"))
    for key in USAGE_DEFAULTS:
        if key in settings and (type(settings[key]) is not int or not 1 <= settings[key] <= 100):
            raise ValueError(_text("settings_percent_integer", key=key))
    if settings.get("usage_danger_percent", 20) >= settings.get("usage_warn_percent", 40):
        raise ValueError(_text("settings_usage_danger_order"))
    if "context_warn_tokens" in settings:
        tokens = settings["context_warn_tokens"]
        if type(tokens) is not int or tokens < 0:
            raise ValueError(_text("settings_context_warn_tokens"))
    if "web_names" in settings:
        names = settings["web_names"]
        if names is not None:
            normalize_web_names(names)
    if "deleted_at" in settings:
        _validate_deleted_at(settings["deleted_at"], "settings_deleted_at_field")
    if "executor_auto" in settings and type(settings["executor_auto"]) is not bool:
        raise ValueError(_text("settings_executor_auto"))
    for key in ("runtime_retention_days", *TASK_TIME_DEFAULTS):
        if key in settings and (type(settings[key]) is not int or settings[key] < 0):
            raise ValueError(_text("settings_nonnegative_integer", key=key))
    if "step_continue_five_hour" in settings:
        value = settings["step_continue_five_hour"]
        if not is_finite_number(value) or not 0 <= value <= 100:
            raise ValueError(_text("settings_step_continue_five_hour"))
    if "task_session_auto_reset" in settings and type(settings["task_session_auto_reset"]) is not bool:
        raise ValueError(_text("settings_task_session_auto_reset"))
    for key in ("model_availability_check", "desk_delegation_guide", "attention_flash", "desk_memory",
                "retain_plan_files"):
        if key in settings and type(settings[key]) is not bool:
            raise ValueError(_text("settings_boolean_key", key=key))
    if "desk_memory_dir" in settings and not isinstance(settings["desk_memory_dir"], str):
        raise ValueError(_text("settings_desk_memory_dir"))
    if "last_recipient_target" in settings:
        last_target = settings["last_recipient_target"]
        if not isinstance(last_target, str):
            raise ValueError(_text("settings_last_recipient_target_text"))
        if last_target and not is_valid_agent_id(last_target):
            raise ValueError(_text("settings_last_recipient_target_invalid"))
    if "last_recipient_card" in settings and not isinstance(settings["last_recipient_card"], str):
        raise ValueError(_text("settings_last_recipient_card"))
    if "delegation_max_running" in settings:
        value = settings["delegation_max_running"]
        if type(value) is not int or value < 1:
            raise ValueError(_text("settings_delegation_max_running"))
    if "executor_thresholds" in settings:
        thresholds = settings["executor_thresholds"]
        if (not isinstance(thresholds, dict) or set(thresholds) != {"five_hour", "weekly"}
                or any(not is_finite_number(v) or not 0 <= v <= 100
                       for v in thresholds.values())):
            raise ValueError(_text("settings_executor_thresholds"))
    if "usage_weekly_per_five_hour" in settings:
        from ..usage.parse_helpers import usage_pool_keys
        ratios = settings["usage_weekly_per_five_hour"]
        if (not isinstance(ratios, dict) or set(ratios) - usage_pool_keys()
                or any(not is_finite_number(value) or not 0 < value <= 100
                       for value in ratios.values())):
            raise ValueError(_text("settings_usage_weekly_per_five_hour"))
    difficulties = {"mechanical", "small", "standard", "complex", "expert"}
    if "bench_min_scores" in settings:
        scores = settings["bench_min_scores"]
        if (not isinstance(scores, dict) or set(scores) - difficulties
                or any(not is_finite_number(v) for v in scores.values())):
            raise ValueError(_text("settings_bench_min_scores"))
    if "bench_min_context" in settings:
        contexts = settings["bench_min_context"]
        if (not isinstance(contexts, dict) or set(contexts) - difficulties
                or any(v is not None and (type(v) is not int or v <= 0) for v in contexts.values())):
            raise ValueError(_text("settings_bench_min_context"))
    if "bench_cost_tolerance" in settings:
        tolerance = settings["bench_cost_tolerance"]
        if not is_finite_number(tolerance) or not 0 <= tolerance <= 1:
            raise ValueError(_text("settings_bench_cost_tolerance"))
    if "delegation_table" in settings:
        table = settings["delegation_table"]
        if not isinstance(table, dict) or set(table) - difficulties:
            raise ValueError(_text("settings_delegation_table"))
        for row in table.values():
            if (not isinstance(row, dict) or not {"first", "second"} <= set(row)
                    or set(row) - {"first", "second", "basis"}
                    or ("basis" in row and not isinstance(row["basis"], str))):
                raise ValueError(_text("settings_delegation_row"))
            for target in (row["first"], row["second"]):
                if target is None:
                    continue
                if (not isinstance(target, dict) or not {"cli", "model", "effort"} <= set(target)
                        or set(target) - {"cli", "model", "effort", "context_cap"}
                        or not isinstance(target.get("cli"), str) or target["cli"] not in CLI_PROVIDERS
                        or any(not isinstance(target[k], str) or not target[k].strip() for k in ("model", "effort"))
                        or ("context_cap" in target and (type(target["context_cap"]) is not int or target["context_cap"] <= 0))):
                    raise ValueError(_text("settings_delegation_target"))
def _validate_deleted_at(value: object, field_key: str, **values) -> None:
    if value is None:
        return
    if not isinstance(value, str):
        raise ValueError(_text("settings_deleted_at_text", field=_text(field_key, **values)))
    try:
        dt = datetime.fromisoformat(value)
    except (ValueError, TypeError) as exc:
        raise ValueError(_text("settings_deleted_at_iso", field=_text(field_key, **values))) from exc
    if dt.tzinfo is None or dt.tzinfo.utcoffset(dt) is None:
        raise ValueError(_text("settings_deleted_at_timezone", field=_text(field_key, **values)))


def state_revision(state, default=0):
    return state.get("revision", default)


def bump_revision(state):
    state["revision"] = state.get("revision", 0) + 1
    return state["revision"]


def is_test_enabled(state):
    return bool(state.get("test_enabled", PROJECT_DEFAULTS["test_enabled"]))


def is_assertion_judge_enabled(state):
    return bool(state.get("assertion_judge_enabled", PROJECT_DEFAULTS["assertion_judge_enabled"]))


def ui_prefs(state):
    return state.setdefault("ui_prefs", {})


def state_settings(state):
    return state["settings"]


def get_settings(state):
    settings = state.get("settings") if isinstance(state, dict) else None
    return settings if isinstance(settings, dict) else {}


def setting_value(state, key, default=None):
    return get_settings(state).get(key, default)


def set_state_settings(state, settings):
    state["settings"] = settings


def has_settings(state):
    return isinstance(state, dict) and isinstance(state.get("settings"), dict)
