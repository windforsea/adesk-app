from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import sys
from typing import Any, Callable, Optional
import uuid

from ..fileio import atomic_json, read_json
from ..texts import server_text
from . import web_workspace_layout
from .extension_manifest import ExtensionSpec, read_extension_manifest

_EXT_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_SOURCE_SUFFIX = ".source.json"


def is_extension_panel_supported(platform: Optional[str] = None) -> bool:
    current = platform if platform is not None else sys.platform
    return current == "win32" and bool(web_workspace_layout.WINFORMS_AVAILABLE)


def _browser_profiles(user_data_dir: Optional[str | Path]):
    if user_data_dir is None:
        base = os.environ.get("LOCALAPPDATA", "").strip()
        if not base:
            return
        roots = {
            "Chrome": Path(base) / "Google/Chrome/User Data",
            "Edge": Path(base) / "Microsoft/Edge/User Data",
            "Brave": Path(base) / "BraveSoftware/Brave-Browser/User Data",
            "Vivaldi": Path(base) / "Vivaldi/User Data",
        }
    else:
        roots = {"": Path(user_data_dir)}
    for browser, root in roots.items():
        try:
            profiles = sorted((p for p in root.iterdir() if p.is_dir()), key=_profile_sort_key)
        except OSError:
            continue
        for profile in profiles:
            yield browser, profile


def _version_sort_key(version_text: str) -> tuple[tuple[int, ...], str]:
    parts = re.split(r"[._-]+", str(version_text or "").strip())
    nums = tuple(int(part) for part in parts if part.isdigit())
    return (nums, str(version_text or ""))


def _numeric_version(version_text: Any) -> tuple[int, ...]:
    parts = str(version_text or "").strip().split(".")
    if not parts or not all(part.isdigit() for part in parts):
        return ()
    nums = [int(part) for part in parts]
    while len(nums) > 1 and nums[-1] == 0:
        nums.pop()
    return tuple(nums)


def is_newer_version(candidate: Any, current: Any) -> bool:
    new, old = _numeric_version(candidate), _numeric_version(current)
    return bool(new) and bool(old) and new > old


def _newest_spec(ext_id_dir: Path) -> Optional[ExtensionSpec]:
    try:
        version_dirs = sorted(
            (p for p in ext_id_dir.iterdir() if p.is_dir()),
            key=lambda p: _version_sort_key(p.name),
            reverse=True,
        )
    except OSError:
        return None
    for version_dir in version_dirs:
        try:
            return read_extension_manifest(version_dir, require_panel=False)
        except ValueError:
            continue
    return None


def find_installed_sources(
    extension_id: str,
    *,
    browser: Optional[str] = None,
    profile: Optional[str] = None,
) -> list[dict[str, Any]]:
    ext_id = str(extension_id or "").lower()
    found = []
    for browser_name, profile_dir in _browser_profiles(None):
        if browser is not None and (browser_name != browser or profile_dir.name != profile):
            continue
        try:
            matches = [p for p in (profile_dir / "Extensions").iterdir() if p.is_dir() and p.name.lower() == ext_id]
        except OSError:
            continue
        for ext_id_dir in matches:
            spec = _newest_spec(ext_id_dir)
            if spec is not None:
                found.append({"browser": browser_name, "profile": profile_dir.name, "spec": spec})
    return found


def _locate_source(source_dir: Path, ext_id: str) -> Optional[tuple[str, str]]:
    parent = source_dir.parent
    if parent.name.lower() != ext_id.lower():
        return None
    for browser_name, profile_dir in _browser_profiles(None):
        try:
            candidate = (profile_dir / "Extensions" / parent.name).resolve()
        except OSError:
            continue
        if os.path.normcase(str(candidate)) == os.path.normcase(str(parent)):
            return browser_name, profile_dir.name
    return None


def extension_copy_root(data_dir: str | Path) -> Path:
    return Path(data_dir).resolve() / "browser-extensions"


def managed_extension_id(data_dir: str | Path, extension_dir: Any) -> Optional[str]:
    if not extension_dir:
        return None
    try:
        directory = Path(str(extension_dir))
        if directory.parent != extension_copy_root(data_dir) or directory.resolve() != directory:
            return None
    except (OSError, ValueError):
        return None
    return directory.name if _EXT_ID_PATTERN.fullmatch(directory.name) else None


def _source_record_path(data_dir: str | Path, ext_id: str) -> Path:
    return extension_copy_root(data_dir) / f"{ext_id}{_SOURCE_SUFFIX}"


def read_source_record(data_dir: str | Path, ext_id: str) -> Optional[dict[str, Any]]:
    data = read_json(_source_record_path(data_dir, ext_id))
    if not isinstance(data, dict) or str(data.get("id") or "").lower() != ext_id.lower():
        return None
    if not isinstance(data.get("browser"), str) or not isinstance(data.get("profile"), str):
        return None
    return data


def write_source_record(data_dir: str | Path, ext_id: str, record: Optional[dict[str, Any]]) -> None:
    path = _source_record_path(data_dir, ext_id)
    if record is None:
        path.unlink(missing_ok=True)
        return
    atomic_json(path, {**record, "id": ext_id})


def _auto_update_state(data_dir: Optional[str | Path], extension_dir: str) -> Optional[dict[str, Any]]:
    if data_dir is None:
        return None
    ext_id = managed_extension_id(data_dir, extension_dir)
    record = read_source_record(data_dir, ext_id) if ext_id else None
    if record is None:
        return None
    return {
        "state": "held" if isinstance(record.get("held"), dict) else "on",
        "browser": record["browser"],
        "profile": record["profile"],
    }


def _is_selectable(spec: ExtensionSpec) -> bool:
    return bool(spec.side_panel_path) and spec.has_tabs_permission


def inspect_extension_dir(extension_dir: str | Path) -> dict[str, Any]:
    try:
        spec = read_extension_manifest(extension_dir, require_panel=False)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    return {
        "ok": True,
        "dir": str(spec.directory),
        "id": spec.expected_id or spec.directory.name,
        "name": spec.name,
        "version": spec.version,
        "has_side_panel": bool(spec.side_panel_path),
        "has_tabs_permission": spec.has_tabs_permission,
        "selectable": _is_selectable(spec),
        "side_panel_path": spec.side_panel_path,
    }


def _profile_sort_key(profile_dir: Path) -> tuple[int, str]:
    return (0 if profile_dir.name == "Default" else 1, profile_dir.name.lower())


def list_chrome_extensions(
    user_data_dir: Optional[str | Path] = None,
    *,
    platform: Optional[str] = None,
) -> list[dict[str, Any]]:
    if user_data_dir is None:
        current = platform if platform is not None else sys.platform
        if current != "win32":
            return []

    found: dict[str, tuple[tuple[tuple[int, ...], str], tuple[tuple[int, ...], str], dict[str, Any]]] = {}
    for browser, profile_dir in _browser_profiles(user_data_dir):
        ext_root = profile_dir / "Extensions"
        if not ext_root.is_dir():
            continue
        try:
            ext_dirs = sorted((p for p in ext_root.iterdir() if p.is_dir()), key=lambda p: p.name.lower())
        except OSError:
            continue
        for ext_id_dir in ext_dirs:
            ext_id = ext_id_dir.name
            if ext_id.lower() == "temp":
                continue
            spec = _newest_spec(ext_id_dir)
            if spec is None:
                continue
            version = spec.version or spec.directory.name
            rank = (_version_sort_key(version), _version_sort_key(spec.directory.name))
            entry = {
                "id": ext_id,
                "name": spec.name,
                "version": version,
                "has_side_panel": bool(spec.side_panel_path),
                "has_tabs_permission": spec.has_tabs_permission,
                "selectable": _is_selectable(spec),
                "source_dir": str(spec.directory),
                "profile": profile_dir.name,
                "browser": browser,
            }
            key = ext_id.lower()
            existing = found.get(key)
            if existing is None or rank[0] > existing[0] or (
                browser == existing[2]["browser"] and rank > (existing[0], existing[1])
            ):
                found[key] = (rank[0], rank[1], entry)

    items = [record[2] for record in found.values()]
    items.sort(key=lambda item: (not item["selectable"], item["name"].lower(), item["id"].lower()))
    return items


def query_chrome_extensions(
    current_dir: Any,
    get_saved_dir: Callable[[], Any],
    *,
    platform: Optional[str] = None,
    data_dir: Optional[str | Path] = None,
) -> dict[str, Any]:
    supported = is_extension_panel_supported(platform)
    extensions = list_chrome_extensions(platform=platform) if supported else []
    target_dir = str(current_dir or "").strip()
    if not target_dir:
        try:
            target_dir = str(get_saved_dir() or "").strip()
        except Exception:
            target_dir = ""
    selected = inspect_extension_dir(target_dir) if target_dir else None
    if selected and selected.get("ok"):
        selected["auto_update"] = _auto_update_state(data_dir, target_dir)
    return {"ok": True, "supported": supported, "extensions": extensions, "selected": selected}


def _ignore_metadata(_directory: str, names: list[str]) -> set[str]:
    return {name for name in names if name.lower() == "_metadata"}


def swap_directory(target: Path, replacement: Path, backup: Path, *, remove_backup: bool = True) -> bool:
    replacing = target.exists()
    if replacing:
        if backup.exists():
            raise FileExistsError(str(backup))
        os.replace(target, backup)
    try:
        os.replace(replacement, target)
    except OSError as exc:
        if replacing:
            try:
                os.replace(backup, target)
            except OSError as restore_error:
                raise OSError(f"{exc} / {restore_error} ({backup})") from restore_error
        raise
    if replacing and remove_backup:
        shutil.rmtree(backup, ignore_errors=True)
    return replacing


def replace_extension_copy(
    source_dir: str | Path,
    extension_id: str,
    data_dir: str | Path,
    *,
    keep_backup: Optional[Path] = None,
) -> dict[str, Any]:
    ext_id = str(extension_id or "").strip()
    if not _EXT_ID_PATTERN.fullmatch(ext_id):
        return {"ok": False, "error": server_text(None, "extension_source_id_invalid")}
    try:
        source = read_extension_manifest(source_dir, require_panel=True, require_tabs=True)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}

    dest_root = extension_copy_root(data_dir)
    target_dir = dest_root / ext_id
    nonce = uuid.uuid4().hex
    staging_root = dest_root / f".tmp-{nonce}"
    staging_dir = staging_root / ext_id
    backup = keep_backup if keep_backup is not None else dest_root / f".{ext_id}.backup-{nonce}"
    replacing = False
    try:
        shutil.copytree(source.directory, staging_dir, ignore=_ignore_metadata)
        spec = read_extension_manifest(staging_dir, require_panel=True, require_tabs=True)
        replacing = swap_directory(target_dir, staging_dir, backup, remove_backup=keep_backup is None)
    except (OSError, ValueError) as exc:
        return {"ok": False, "error": server_text(None, "extension_source_copy_failed", detail=exc)}
    finally:
        shutil.rmtree(staging_root, ignore_errors=True)

    return {
        "ok": True,
        "id": ext_id,
        "name": spec.name,
        "version": spec.version,
        "dir": str(target_dir),
        "copied": True,
        "replaced": replacing,
        "source": source,
    }


def copy_chrome_extension(
    source_dir: str | Path,
    extension_id: str,
    data_dir: str | Path,
) -> dict[str, Any]:
    result = replace_extension_copy(source_dir, extension_id, data_dir)
    source = result.pop("source", None)
    result.pop("replaced", None)
    if not result.get("ok"):
        return result
    ext_id = result["id"]
    located = _locate_source(source.directory, ext_id) if source is not None else None
    record = {"browser": located[0], "profile": located[1]} if located else None
    try:
        write_source_record(data_dir, ext_id, record)
    except OSError:
        try:
            write_source_record(data_dir, ext_id, None)
        except OSError:
            pass
    return result


def select_extension(
    payload: Any,
    data_dir: str | Path,
    *,
    platform: Optional[str] = None,
) -> dict[str, Any]:
    if not is_extension_panel_supported(platform):
        return {"ok": False, "error": server_text(None, "extension_source_unsupported")}
    if not isinstance(payload, dict):
        return {"ok": False, "error": server_text(None, "extension_panel_dir_missing", path="")}
    mode = str(payload.get("mode") or "").strip().lower()
    if mode == "chrome":
        return copy_chrome_extension(payload.get("source_dir", ""), str(payload.get("id") or ""), data_dir)
    if mode == "folder":
        info = inspect_extension_dir(payload.get("path", ""))
        if not info.get("ok"):
            return info
        if not info.get("has_side_panel"):
            return {"ok": False, "error": server_text(None, "extension_panel_no_side_panel")}
        if not info.get("has_tabs_permission"):
            return {"ok": False, "error": server_text(None, "extension_panel_no_tabs_permission")}
        return {**info, "copied": False}
    return {"ok": False, "error": server_text(None, "extension_panel_dir_missing", path="")}
