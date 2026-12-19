from __future__ import annotations

from pathlib import Path
import shutil
import sys
import threading
from typing import Any, Callable, Optional
import uuid

from ..texts import server_text
from . import extension_source
from .extension_manifest import ExtensionSpec, read_extension_manifest
from .extension_tab_redirect import sync_tab_redirect


def _backup_dir(data_dir: Path, ext_id: str) -> Path:
    return extension_source.extension_copy_root(data_dir) / f".{ext_id}.previous"


def _without(record: dict[str, Any], *keys: str) -> dict[str, Any]:
    return {key: value for key, value in record.items() if key not in keys}


def _restore_previous(target: Path, backup: Path) -> None:
    failed = target.with_name(f".{target.name}.failed-{uuid.uuid4().hex}")
    extension_source.swap_directory(target, backup, failed)


def _clear_backup(backup: Path) -> None:
    if backup.exists():
        shutil.rmtree(backup, ignore_errors=True)
        if backup.exists():
            raise PermissionError(str(backup))


def _recover(data_dir: Path, ext_id: str, record: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    backup = _backup_dir(data_dir, ext_id)
    pending = record.get("pending") if record else None
    if not isinstance(pending, dict):
        _clear_backup(backup)
        return record
    if backup.is_dir():
        _restore_previous(extension_source.extension_copy_root(data_dir) / ext_id, backup)
    recovered = _without(record, "pending")
    extension_source.write_source_record(data_dir, ext_id, recovered)
    return recovered


def _same_id(spec: ExtensionSpec, ext_id: str) -> bool:
    return bool(spec.expected_id) and spec.expected_id.lower() == ext_id.lower()


def _link_existing(data_dir: Path, ext_id: str, current: ExtensionSpec) -> Optional[dict[str, Any]]:
    if not _same_id(current, ext_id):
        return None
    sources = extension_source.find_installed_sources(ext_id)
    if len(sources) != 1 or not _same_id(sources[0]["spec"], ext_id):
        return None
    record = {"browser": sources[0]["browser"], "profile": sources[0]["profile"]}
    extension_source.write_source_record(data_dir, ext_id, record)
    return record


def _identity_conflict(ext_id: str, current: ExtensionSpec, candidate: ExtensionSpec) -> bool:
    if candidate.expected_id and candidate.expected_id.lower() != ext_id.lower():
        return True
    return bool(current.expected_id and candidate.expected_id and current.expected_id != candidate.expected_id)


class PendingExtensionUpdate:
    def __init__(self, data_dir: Path, ext_id: str, token: str, spec: ExtensionSpec, report: Callable[[str], None]):
        self._data_dir = data_dir
        self._ext_id = ext_id
        self._token = token
        self._spec = spec
        self._report = report
        self._lock = threading.Lock()
        self._done = False

    @property
    def directory(self) -> Path:
        return extension_source.extension_copy_root(self._data_dir) / self._ext_id

    def _take(self) -> bool:
        with self._lock:
            if self._done:
                return False
            self._done = True
            return True

    def _own_record(self) -> Optional[dict[str, Any]]:
        record = extension_source.read_source_record(self._data_dir, self._ext_id)
        pending = record.get("pending") if record else None
        if isinstance(pending, dict) and pending.get("token") == self._token:
            return record
        return None

    def _confirm(self) -> None:
        try:
            record = self._own_record()
            if record is not None:
                extension_source.write_source_record(self._data_dir, self._ext_id, _without(record, "pending", "failed_version"))
                _clear_backup(_backup_dir(self._data_dir, self._ext_id))
        except OSError as exc:
            self._report(server_text(None, "extension_update_error", detail=exc))

    def loaded(self, ok: bool) -> bool:
        if not self._take():
            return False
        if ok:
            threading.Thread(target=self._confirm, name="extension-update-confirm", daemon=True).start()
            return False
        return self._rollback("register")

    def rollback(self, detail: Any) -> bool:
        if not self._take():
            return False
        return self._rollback(detail)

    def _rollback(self, detail: Any) -> bool:
        try:
            _restore_previous(self.directory, _backup_dir(self._data_dir, self._ext_id))
        except OSError as exc:
            self._report(server_text(None, "extension_update_rollback_failed", detail=exc))
            return False
        try:
            record = self._own_record()
            if record is not None:
                failed = _without(record, "pending")
                failed["failed_version"] = self._spec.version
                extension_source.write_source_record(self._data_dir, self._ext_id, failed)
        except OSError:
            pass
        self._report(server_text(None, "extension_update_failed", name=self._spec.name, version=self._spec.version, detail=detail))
        sync_tab_redirect(self._data_dir, self.directory, True, self._report)
        return True


def _prepare(data_dir: Path, extension_dir: str, report: Callable[[str], None]) -> Optional[PendingExtensionUpdate]:
    ext_id = extension_source.managed_extension_id(data_dir, extension_dir)
    if ext_id is None:
        return None
    record = _recover(data_dir, ext_id, extension_source.read_source_record(data_dir, ext_id))
    try:
        current = read_extension_manifest(Path(extension_dir), require_panel=True, require_tabs=True)
    except ValueError:
        return None
    if record is None:
        record = _link_existing(data_dir, ext_id, current)
        if record is None:
            return None
    sources = extension_source.find_installed_sources(ext_id, browser=record["browser"], profile=record["profile"])
    if len(sources) != 1:
        return None
    candidate: ExtensionSpec = sources[0]["spec"]
    if not extension_source.is_newer_version(candidate.version, current.version):
        return None
    if candidate.version == record.get("failed_version"):
        return None
    if _identity_conflict(ext_id, current, candidate):
        report(server_text(None, "extension_update_identity", path=candidate.directory))
        return None
    if not candidate.side_panel_path or not candidate.has_tabs_permission:
        return None
    if not candidate.permission_scope <= current.permission_scope:
        held = record.get("held")
        if not isinstance(held, dict) or held.get("version") != candidate.version:
            extension_source.write_source_record(data_dir, ext_id, {**record, "held": {"version": candidate.version}})
            report(server_text(None, "extension_update_held", name=candidate.name, version=candidate.version))
        return None
    backup = _backup_dir(data_dir, ext_id)
    if backup.exists():
        raise FileExistsError(str(backup))
    token = uuid.uuid4().hex
    base = _without(record, "held", "pending")
    extension_source.write_source_record(data_dir, ext_id, {**base, "pending": {"token": token, "version": candidate.version}})
    result = extension_source.replace_extension_copy(
        candidate.directory, ext_id, data_dir, keep_backup=backup,
    )
    if not result.get("ok") or not result.get("replaced"):
        extension_source.write_source_record(data_dir, ext_id, base)
        if not result.get("ok"):
            report(server_text(None, "extension_update_failed", name=candidate.name, version=candidate.version, detail=result.get("error")))
        return None
    return PendingExtensionUpdate(data_dir, ext_id, token, candidate, report)


def apply_startup_update(
    data_dir: str | Path,
    extension_dir: str,
    enabled: bool,
    report: Callable[[str], None],
) -> Optional[Callable[[bool], bool]]:
    pending = None
    if enabled and sys.platform == "win32":
        try:
            pending = _prepare(Path(data_dir), extension_dir, report)
        except (OSError, ValueError) as exc:
            report(server_text(None, "extension_update_error", detail=exc))
    if sync_tab_redirect(data_dir, extension_dir, enabled, report):
        return pending.loaded if pending is not None else None
    if pending is not None:
        pending.rollback("adesk_tab_redirect.js")
    return None
