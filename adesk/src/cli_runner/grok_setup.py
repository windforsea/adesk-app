# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

VERSION_LINE = re.compile(r"grok \d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)? \([0-9a-f]{7,}(?:, [^)]*)?\) \[[\w-]+\]")
REQUIRED_COMMANDS = ("agent", "models", "sessions", "usage", "whoami")
PROCESS_NAMES = ("grok", "agent", "gork", "grok-thin", "agent-host")
KEY_ENVIRONMENT_NAMES = ("XAI_API_KEY", "GROK_CODE_XAI_API_KEY")
LOGIN_LINE = "You are logged in with "
SIGNED_OUT_LINE = "You are not authenticated"
KEY_ROUTE = re.compile(r"using XAI_API_KEY|is using its own API key")


def is_official_version(output):
    return VERSION_LINE.fullmatch(str(output).strip()) is not None


def parse_login(output):
    try:
        payload = json.loads(output)
    except (TypeError, ValueError):
        return None
    value = payload.get("isAuthenticated") if isinstance(payload, dict) else None
    return value if type(value) is bool else None


def account_route(models_output):
    lines = [line.strip() for line in str(models_output).splitlines() if line.strip()]
    if any(KEY_ROUTE.search(line) for line in lines):
        return "key"
    if lines and lines[0].startswith(SIGNED_OUT_LINE):
        return "signed_out"
    return "account" if lines and lines[0].startswith(LOGIN_LINE) else "unknown"


def child_environment(environment):
    result = {key: value for key, value in environment.items() if key.upper() not in KEY_ENVIRONMENT_NAMES}
    result["GROK_DISABLE_AUTOUPDATER"] = "1"
    result["GROK_MEMORY"] = "0"
    return result


def install_target():
    home = Path(os.environ.get("GROK_HOME") or Path.home() / ".grok")
    return home / "bin" / ("grok.exe" if sys.platform == "win32" else "grok")
