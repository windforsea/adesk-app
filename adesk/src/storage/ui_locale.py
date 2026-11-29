import json
import os
import sys
from pathlib import Path


UI_LANGUAGES = ("ko", "en")
FALLBACK_UI_LANGUAGE = "en"
KOREAN_PRIMARY_LANGUAGE_ID = 0x12


def windows_ui_language_id():
    import ctypes
    return ctypes.windll.kernel32.GetUserDefaultUILanguage()


def system_ui_language():
    try:
        if sys.platform == "win32":
            korean = windows_ui_language_id() & 0x3FF == KOREAN_PRIMARY_LANGUAGE_ID
        else:
            name = next((os.environ[key] for key in ("LC_ALL", "LC_MESSAGES", "LANG") if os.environ.get(key)), None)
            if name is None:
                import locale
                name = locale.getlocale()[0]
            korean = str(name or "").lower().startswith("ko")
    except Exception:
        return FALLBACK_UI_LANGUAGE
    return "ko" if korean else FALLBACK_UI_LANGUAGE


def read_ui_language(data_dir):
    try:
        with (Path(data_dir) / "settings.json").open(encoding="utf-8", errors="replace") as source:
            data = json.load(source)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        return None
    settings = data.get("settings")
    value = settings.get("ui_language") if isinstance(settings, dict) else None
    return value if value in UI_LANGUAGES else None
