from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import sys
from typing import Any, Callable, Optional
import uuid

from ..texts import server_text
from . import web_workspace_layout
from .extension_manifest import ExtensionSpec, read_extension_manifest

_EXT_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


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
            try:
                version_dirs = sorted(
                    (p for p in ext_id_dir.iterdir() if p.is_dir()),
                    key=lambda p: _version_sort_key(p.name),
                    reverse=True,
                )
            except OSError:
                continue
            for version_dir in version_dirs:
                try:
                    spec = read_extension_manifest(version_dir, require_panel=False)
                except ValueError:
                    continue
                version = spec.version or version_dir.name
                rank = (_version_sort_key(version), _version_sort_key(version_dir.name))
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
                break

    items = [record[2] for record in found.values()]
    items.sort(key=lambda item: (not item["selectable"], item["name"].lower(), item["id"].lower()))
    return items


def query_chrome_extensions(
    current_dir: Any,
    get_saved_dir: Callable[[], Any],
    *,
    platform: Optional[str] = None,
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
    return {"ok": True, "supported": supported, "extensions": extensions, "selected": selected}


def _ignore_metadata(_directory: str, names: list[str]) -> set[str]:
    return {name for name in names if name.lower() == "_metadata"}


def copy_chrome_extension(
    source_dir: str | Path,
    extension_id: str,
    data_dir: str | Path,
) -> dict[str, Any]:
    ext_id = str(extension_id or "").strip()
    if not _EXT_ID_PATTERN.fullmatch(ext_id):
        return {"ok": False, "error": server_text(None, "extension_source_id_invalid")}
    try:
        source = read_extension_manifest(source_dir, require_panel=True, require_tabs=True)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}

    dest_root = Path(data_dir).resolve() / "browser-extensions"
    target_dir = dest_root / ext_id
    nonce = uuid.uuid4().hex
    staging_root = dest_root / f".tmp-{nonce}"
    staging_dir = staging_root / ext_id
    backup = dest_root / f".{ext_id}.backup-{nonce}"
    try:
        shutil.copytree(source.directory, staging_dir, ignore=_ignore_metadata)
        spec = read_extension_manifest(staging_dir, require_panel=True, require_tabs=True)
        replacing = target_dir.exists()
        if replacing:
            os.replace(target_dir, backup)
        try:
            os.replace(staging_dir, target_dir)
        except OSError as exc:
            if replacing:
                try:
                    os.replace(backup, target_dir)
                except OSError as restore_error:
                    raise OSError(f"{exc} / {restore_error} ({backup})") from restore_error
            raise
        if replacing:
            shutil.rmtree(backup, ignore_errors=True)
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
    }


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
