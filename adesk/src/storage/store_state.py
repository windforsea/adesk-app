from __future__ import annotations

from ..texts import server_text
from copy import deepcopy
from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
import uuid

from ..fileio import file_mutex
from ..identity import ensure_agent_ids
from .runtime_retention import backup_stamp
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
    normalize_saved_settings_fields,
    normalize_text_scale,
    normalize_user_name,
    normalize_web_names,
    normalize_web_urls,
    remember_ui_language,
    validate_appearance_settings,
    validate_settings,
)


SETTINGS_FILE_NAME = "settings.json"
LAST_GOOD_SETTINGS_FILE_NAME = "settings.last-good.json"
_DAMAGED_STATUSES = ("json_error", "structure_error", "validation_error")
_logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class _SettingsInspection:
    status: str
    raw_bytes: bytes | None = None
    document: dict | None = None
    error: BaseException | None = None


def _settings_path(store) -> Path:
    return store.data_dir / SETTINGS_FILE_NAME


def _backup_settings_path(store) -> Path:
    return store.data_dir / LAST_GOOD_SETTINGS_FILE_NAME


def _normalize_document_settings(value, *, project_root_fallback=None):
    settings = deepcopy(value["settings"])
    for key in REMOVED_SETTING_KEYS:
        settings.pop(key, None)
    migrate_replaced_models(settings)
    drop_retired_cards(settings)
    if project_root_fallback is not None:
        settings["project_root"] = project_root_fallback
    elif "project_root" not in settings:
        settings["project_root"] = ""
    settings["worker"] = settings["operator_name"] = settings.pop("user_name", "")
    defaulted_keys = SETTINGS_DEFAULTS.keys() - settings.keys()
    fill_settings_defaults(settings)
    validate_settings(settings)
    if "web_urls" in settings and settings["web_urls"] is not None:
        settings["web_urls"] = normalize_web_urls(settings["web_urls"])
    if "web_names" in settings:
        settings["web_names"] = normalize_web_names(settings["web_names"])
    if "text_scale" in settings:
        settings["text_scale"] = normalize_text_scale(settings["text_scale"])
    normalize_pet(settings)
    return settings, defaulted_keys


def _classify_settings_document(value) -> str:
    if not isinstance(value, dict):
        return "structure_error"
    version = value.get("schema_version")
    if type(version) is int and version > 1:
        return "newer_schema"
    if type(version) is not int or version != 1:
        return "structure_error"
    if not isinstance(value.get("settings"), dict):
        return "structure_error"
    try:
        _normalize_document_settings(value)
    except (ValueError, TypeError, KeyError, AttributeError):
        return "validation_error"
    return "valid"


def _inspect_settings_file(path: Path) -> _SettingsInspection:
    try:
        raw_bytes = path.read_bytes()
    except FileNotFoundError:
        return _SettingsInspection("missing")
    except OSError as exc:
        return _SettingsInspection("io_error", error=exc)
    try:
        value = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return _SettingsInspection("json_error", raw_bytes=raw_bytes, error=exc)
    document = value if isinstance(value, dict) else None
    status = _classify_settings_document(value)
    return _SettingsInspection(status, raw_bytes=raw_bytes, document=document)


def _extract_valid_agent_ids(document) -> dict | None:
    if not isinstance(document, dict):
        return None
    settings = document.get("settings")
    if not isinstance(settings, dict) or "agent_ids" not in settings:
        return None
    try:
        return ensure_agent_ids(settings.get("agent_ids"))
    except ValueError:
        return None


def _preserve_settings_bytes(data_dir: Path, raw_bytes: bytes) -> Path:
    data_dir.mkdir(parents=True, exist_ok=True)
    archive = data_dir / f"settings.damaged-{backup_stamp()}-{uuid.uuid4().hex}.bak.json"
    with archive.open("xb") as output:
        output.write(raw_bytes)
        output.flush()
        os.fsync(output.fileno())
    return archive


def _default_settings_document(preserved_agent_ids: dict | None) -> dict:
    settings = fill_settings_defaults({})
    settings["user_name"] = settings.pop("worker")
    settings.pop("operator_name", None)
    settings.pop("project_root", None)
    if preserved_agent_ids is not None:
        settings["agent_ids"] = preserved_agent_ids
    return {"schema_version": 1, "settings": settings}


def _update_backup(store, backup_path: Path, document: dict, *, writer) -> bool:
    if _classify_settings_document(document) != "valid":
        return False
    try:
        writer(backup_path, document)
        return True
    except (OSError, TimeoutError, TypeError, ValueError) as exc:
        detail = f"{backup_path.name}: {type(exc).__name__}"
        _logger.warning("Failed to update settings backup (%s)", detail)
        store.records.error("settings_backup", detail)
        return False


def _write_settings_with_backup(store, path: Path, document: dict, *, writer) -> None:
    writer(path, document)
    _update_backup(store, _backup_settings_path(store), document, writer=writer)


def _record_recovery(store, reason: str, archive: Path, *, mode: str) -> None:
    summary = f"reason={reason} mode={mode} archived={archive.name}"
    _logger.warning("Recovered damaged settings (%s)", summary)
    store.records.error("settings_recovery", summary)


def _raise_for_non_corrupt_status(path: Path, inspection: _SettingsInspection) -> None:
    from .store import StoreError

    if inspection.status == "io_error":
        raise StoreError(server_text(None, "storage_read_failed", name=path.name)) from inspection.error
    if inspection.status == "newer_schema":
        raise StoreError(server_text(None, "storage_settings_schema"))


def _ensure_backup_for_valid(store, backup_path: Path, current: _SettingsInspection, *, writer) -> None:
    backup = _inspect_settings_file(backup_path)
    if backup.status == "io_error":
        detail = f"{backup_path.name}: {type(backup.error).__name__}"
        _logger.warning("Failed to read settings backup (%s)", detail)
        store.records.error("settings_backup", detail)
        return
    if backup.status == "missing" or backup.status in _DAMAGED_STATUSES:
        _update_backup(store, backup_path, current.document, writer=writer)


def _restore_from_backup(store, path: Path, current: _SettingsInspection, backup: _SettingsInspection, *, writer) -> dict:
    archive = _preserve_settings_bytes(store.data_dir, current.raw_bytes)
    restored = deepcopy(backup.document)
    preserved = _extract_valid_agent_ids(current.document)
    if preserved is not None and "agent_ids" not in restored["settings"]:
        restored["settings"]["agent_ids"] = preserved
    writer(path, restored)
    _record_recovery(store, current.status, archive, mode="backup")
    return {"status": "recovered", "reason": current.status, "backup_path": str(archive)}


def _check_or_restore_settings(store, path: Path, backup_path: Path, *, writer):
    current = _inspect_settings_file(path)
    if current.status == "missing":
        return {"status": "missing"}, None
    _raise_for_non_corrupt_status(path, current)
    if current.status == "valid":
        _ensure_backup_for_valid(store, backup_path, current, writer=writer)
        return {"status": "ok"}, None
    backup = _inspect_settings_file(backup_path)
    _raise_for_non_corrupt_status(backup_path, backup)
    if backup.status == "valid":
        return _restore_from_backup(store, path, current, backup, writer=writer), None
    return None, current


def prepare_settings_startup(store, *, writer, confirm_reset=None) -> dict:
    from .store import StoreError

    path = _settings_path(store)
    backup_path = _backup_settings_path(store)
    lock_path = path.with_suffix(".lock")
    try:
        with store._mutex, file_mutex(lock_path):
            outcome, _ = _check_or_restore_settings(store, path, backup_path, writer=writer)
            if outcome is not None:
                return outcome
    except (OSError, TimeoutError, TypeError, ValueError) as exc:
        raise StoreError(server_text(None, "storage_settings_save_failed")) from exc
    if confirm_reset is None:
        raise StoreError(server_text(None, "storage_settings_invalid"))
    if not bool(confirm_reset()):
        return {"status": "cancelled"}
    try:
        with store._mutex, file_mutex(lock_path):
            outcome, latest = _check_or_restore_settings(store, path, backup_path, writer=writer)
            if outcome is not None:
                return outcome
            archive = _preserve_settings_bytes(store.data_dir, latest.raw_bytes)
            default_doc = _default_settings_document(_extract_valid_agent_ids(latest.document))
            _write_settings_with_backup(store, path, default_doc, writer=writer)
            _record_recovery(store, latest.status, archive, mode="default")
            return {"status": "reset", "reason": latest.status, "backup_path": str(archive)}
    except (OSError, TimeoutError, TypeError, ValueError) as exc:
        raise StoreError(server_text(None, "storage_settings_save_failed")) from exc


def load_settings(store) -> dict:
    from .store import _read_object

    return _settings_from_document(store, _read_object(_settings_path(store)))


def _settings_from_document(store, value) -> dict:
    from .store import StoreError

    if value is not None:
        if type(value.get("schema_version")) is not int or value["schema_version"] != 1:
            raise StoreError(server_text(None, "storage_settings_schema"))
        if not isinstance(value.get("settings"), dict):
            raise StoreError(server_text(None, "storage_settings_invalid"))
        project_root = store.records.pc().get("active_project", value["settings"].get("project_root", ""))
        try:
            settings, defaulted_keys = _normalize_document_settings(value, project_root_fallback=project_root)
        except ValueError as exc:
            raise StoreError(server_text(None, "storage_settings_invalid")) from exc
        store._settings_defaulted_keys = defaulted_keys
        remember_ui_language(settings)
        return settings
    store._settings_defaulted_keys = {key for key, value in SETTINGS_DEFAULTS.items() if value is not None}
    remember_ui_language(None)
    return fill_settings_defaults({})


def agent_ids(store, *, writer) -> dict:
    from .store import StoreError, _read_object

    path = _settings_path(store)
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
            _write_settings_with_backup(store, path, value, writer=writer)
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
    normalize_saved_settings_fields(snapshot)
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
                latest = _settings_from_document(store, deepcopy(current))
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
            current_pc = store.records.pc()
            recent = [r for r in current_pc.get("recent_projects", [])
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
            document = {"schema_version": 1, "settings": snapshot}
            previous_pc = {key: deepcopy(current_pc[key]) for key in pc_changes if key in current_pc}
            store.records.save_pc(pc_changes)
            try:
                _write_settings_with_backup(store, path, document, writer=writer)
            except BaseException:
                if previous_pc:
                    try:
                        store.records.save_pc(previous_pc)
                    except Exception:
                        pass
                raise
            store._settings_defaulted_keys = set()
            remember_ui_language(snapshot)
            if partial:
                return _settings_from_document(store, document)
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
            _write_settings_with_backup(store, path, current, writer=writer)
            return deepcopy(sections)
    except (OSError, TimeoutError, TypeError, ValueError) as exc:
        raise StoreError(server_text(None, "storage_report_section_save_failed")) from exc
