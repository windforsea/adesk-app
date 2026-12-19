from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Optional
from urllib.parse import urlsplit

from ..texts import server_text


_MSG_PLACEHOLDER = re.compile(r"^__MSG_([A-Za-z0-9_@]+)__$")
_DYNAMIC_PANEL_FILES = ("sidepanel.html", "side_panel.html", "panel.html")


@dataclass(frozen=True)
class ExtensionSpec:
    directory: Path
    name: str
    side_panel_path: str
    expected_id: Optional[str] = None
    version: str = ""
    has_tabs_permission: bool = False
    permission_scope: frozenset[str] = frozenset()


def compute_extension_id_from_key(key_b64: Any) -> Optional[str]:
    if not isinstance(key_b64, str) or not key_b64.strip():
        return None
    try:
        raw = base64.b64decode(key_b64.strip(), validate=True)
    except Exception:
        return None
    digest = hashlib.sha256(raw).digest()[:16]
    chars = []
    for byte in digest:
        chars.append(chr(ord("a") + (byte >> 4)))
        chars.append(chr(ord("a") + (byte & 0x0F)))
    return "".join(chars)


def resolve_manifest_name(extension_dir: Path, manifest: dict[str, Any]) -> str:
    raw_name = manifest.get("name")
    if not isinstance(raw_name, str) or not raw_name.strip():
        return extension_dir.name
    raw_name = raw_name.strip()
    match = _MSG_PLACEHOLDER.fullmatch(raw_name)
    if not match:
        return raw_name
    key_lower = match.group(1).lower()
    default_locale = manifest.get("default_locale")
    locales = []
    if isinstance(default_locale, str) and re.fullmatch(r"[A-Za-z0-9_-]+", default_locale.strip()):
        locales.append(default_locale.strip())
    locales.extend(loc for loc in ("en", "en_US", "ko") if loc not in locales)
    try:
        children = sorted((extension_dir / "_locales").iterdir(), key=lambda p: p.name.lower())
        locales.extend(p.name for p in children if p.is_dir() and p.name not in locales)
    except OSError:
        pass
    for locale in locales:
        msg_file = extension_dir / "_locales" / locale / "messages.json"
        if not msg_file.is_file():
            continue
        try:
            messages = json.loads(msg_file.read_text(encoding="utf-8-sig", errors="replace"))
        except (OSError, ValueError):
            continue
        if not isinstance(messages, dict):
            continue
        for msg_key, entry in messages.items():
            if isinstance(msg_key, str) and msg_key.lower() == key_lower and isinstance(entry, dict):
                message = entry.get("message")
                if isinstance(message, str) and message.strip():
                    return message.strip()
    return raw_name


def _string_items(raw: Any) -> set[str]:
    if not isinstance(raw, list):
        return set()
    return {item for item in raw if isinstance(item, str)}


def _permissions(manifest: dict[str, Any]) -> set[str]:
    return _string_items(manifest.get("permissions"))


_SCOPE_KEYS = ("permissions", "optional_permissions", "host_permissions", "optional_host_permissions")


def _permission_scope(manifest: dict[str, Any]) -> frozenset[str]:
    scope = {f"{key}:{item}" for key in _SCOPE_KEYS for item in _string_items(manifest.get(key))}
    scripts = manifest.get("content_scripts")
    for entry in scripts if isinstance(scripts, list) else ():
        if isinstance(entry, dict):
            scope.update(f"content_scripts:{item}" for item in _string_items(entry.get("matches")))
    connectable = manifest.get("externally_connectable")
    if isinstance(connectable, dict):
        scope.update(f"externally_connectable:{item}" for item in _string_items(connectable.get("matches")))
    return frozenset(scope)


def _declared_side_panel_path(manifest: dict[str, Any]) -> str:
    side_panel = manifest.get("side_panel")
    default_path = side_panel.get("default_path") if isinstance(side_panel, dict) else None
    if not isinstance(default_path, str) or not default_path.strip():
        return ""
    normalized = default_path.strip().replace("\\", "/").lstrip("/")
    parsed = urlsplit(normalized)
    if parsed.scheme or parsed.netloc or not parsed.path or ".." in parsed.path.split("/"):
        return ""
    return normalized


def _dynamic_side_panel_path(extension_dir: Path, manifest: dict[str, Any]) -> str:
    if "sidePanel" not in _permissions(manifest):
        return ""
    for name in _DYNAMIC_PANEL_FILES:
        candidate = extension_dir / name
        if candidate.is_file() and not candidate.is_symlink():
            return name
    return ""


def _side_panel_path(extension_dir: Path, manifest: dict[str, Any]) -> str:
    return _declared_side_panel_path(manifest) or _dynamic_side_panel_path(extension_dir, manifest)


def read_extension_manifest(
    extension_dir: str | Path,
    *,
    require_panel: bool = True,
    require_tabs: bool = False,
) -> ExtensionSpec:
    if not isinstance(extension_dir, (str, Path)) or not str(extension_dir).strip():
        raise ValueError(server_text(None, "extension_panel_dir_missing", path=str(extension_dir or "")))
    path = Path(str(extension_dir).strip())
    if not path.is_dir():
        raise ValueError(server_text(None, "extension_panel_dir_missing", path=str(path)))
    manifest_path = path / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig", errors="replace"))
    except (OSError, ValueError) as exc:
        raise ValueError(server_text(None, "extension_panel_manifest_invalid", detail=exc)) from exc
    if not isinstance(manifest, dict):
        raise ValueError(server_text(None, "extension_panel_manifest_invalid", detail="JSON object required"))
    panel_path = _side_panel_path(path, manifest)
    if require_panel and not panel_path:
        raise ValueError(server_text(None, "extension_panel_no_side_panel"))
    has_tabs = "tabs" in _permissions(manifest)
    if require_tabs and not has_tabs:
        raise ValueError(server_text(None, "extension_panel_no_tabs_permission"))
    return ExtensionSpec(
        directory=path.resolve(),
        name=resolve_manifest_name(path, manifest),
        side_panel_path=panel_path,
        version=str(manifest.get("version") or "").strip(),
        expected_id=compute_extension_id_from_key(manifest.get("key")),
        has_tabs_permission=has_tabs,
        permission_scope=_permission_scope(manifest),
    )
