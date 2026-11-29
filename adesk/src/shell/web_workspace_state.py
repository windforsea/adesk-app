from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlsplit

from .artifact_preview import resolve_target
from .. import fileio


def validated_web_url(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme.lower() not in ("http", "https") or parsed.username is not None or parsed.password is not None:
            return None
        target = resolve_target(value, None)
        return target["url"] if target["kind"] == "web" else None
    except (OSError, ValueError):
        return None


class WebWorkspaceState:
    def __init__(self, data_dir):
        self.path = Path(data_dir) / "web-workspace-state.json"
        self.last_url = None
        try:
            value = json.loads(self.path.read_text(encoding="utf-8", errors="replace"))
            if isinstance(value, dict):
                self.last_url = validated_web_url(value.get("last_url"))
        except (OSError, ValueError):
            pass

    def remember(self, url):
        url = validated_web_url(url)
        if not url or url == self.last_url:
            return
        self.last_url = url
        try:
            fileio.atomic_json(self.path, {"last_url": url})
        except OSError:
            pass
