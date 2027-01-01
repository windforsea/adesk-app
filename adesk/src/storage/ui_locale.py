import json
import os
import re
import subprocess
import sys
from functools import cache
from pathlib import Path


FALLBACK_UI_LANGUAGE = "en"
KOREAN_PRIMARY_LANGUAGE_ID = 0x12
UI_LANGUAGE_OPTIONS = (
    ("ko", "한국어", KOREAN_PRIMARY_LANGUAGE_ID),
    ("en", "English", 0x09),
    ("ja", "日本語", 0x11),
    ("zh", "简体中文", 0x04),
    ("es", "Español", 0x0A),
)
UI_LANGUAGES = tuple(code for code, _, _ in UI_LANGUAGE_OPTIONS)


def windows_ui_language_id():
    import ctypes
    return ctypes.windll.kernel32.GetUserDefaultUILanguage()


@cache
def mac_ui_language():
    try:
        output = subprocess.run(["defaults", "read", "-g", "AppleLanguages"], capture_output=True, text=True,
                                timeout=5, check=True).stdout
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return None
    found = re.search(r"[A-Za-z][\w-]*", output)
    return found[0] if found else None


def system_ui_language():
    try:
        if sys.platform == "win32":
            primary_id = windows_ui_language_id() & 0x3FF
            return next((code for code, _, number in UI_LANGUAGE_OPTIONS if number == primary_id),
                        FALLBACK_UI_LANGUAGE)
        name = next((os.environ[key] for key in ("LC_ALL", "LC_MESSAGES", "LANG") if os.environ.get(key)), None)
        if name is None and sys.platform == "darwin":
            name = mac_ui_language()
        if name is None:
            import locale
            name = locale.getlocale()[0]
        code = (name or "").lower().replace("-", "_").split("_", 1)[0].split(".", 1)[0].split("@", 1)[0]
        return next((language for language, _, _ in UI_LANGUAGE_OPTIONS if language == code),
                    FALLBACK_UI_LANGUAGE)
    except Exception:
        return FALLBACK_UI_LANGUAGE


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
