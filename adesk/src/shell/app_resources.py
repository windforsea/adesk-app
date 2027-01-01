from __future__ import annotations

from ..texts import server_text
import base64
from html import escape
import json
from pathlib import Path
import re
import sys

from ..storage import ui_locale


MAIN_VIEW_URL = "https://adesk.local/"


def is_allowed_local_navigation(uri) -> bool:
    return (uri or "").lower().split("#", 1)[0] == MAIN_VIEW_URL


def resource_dir():
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "adesk" / "static"
    return Path(__file__).resolve().parents[2] / "static"


PET_ART_NAMES = ("cream", "white", "cream-motion", "white-motion")
DONATION_LINKS = (("ko_fi", "https://ko-fi.com/windforsea"),)


def _data_url(path, mime):
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def get_pet_art(directory, names):
    directory = directory / "images" / "pets"
    art = {}
    for name in names:
        path = directory / f"{name}.png"
        if path.is_file():
            art[name] = _data_url(path, "image/png")
    return art


def get_donation_art(directory):
    art = {"links": [{"id": platform, "url": url} for platform, url in DONATION_LINKS]}
    try:
        art["kakaopay"] = _data_url(directory / "images" / "donate" / "kakaopay.png", "image/png")
    except OSError:
        pass
    return art


SOUND_ASSETS = {
    "running": "keyboard.ogg",
    "thinking": "pencil.ogg",
    "coffee": "coffee.ogg",
}


def get_sound_assets(directory):
    directory = directory / "sounds"
    assets = {}
    for name, filename in SOUND_ASSETS.items():
        path = directory / filename
        if path.is_file():
            assets[name] = _data_url(path, "audio/ogg")
    return assets


FONT_ASSETS = (
    ("Wanted Sans Variable", "WantedSansVariable.woff2", "100 900"),
    ("JetBrains Mono", "JetBrainsMonoVariable.woff2", "100 800"),
)
LANGUAGE_FONT_ASSETS = {
    "ja": (("Pretendard JP Variable", "PretendardJPVariable.woff2", "45 920"),),
}


def font_assets_for_language(language):
    return FONT_ASSETS + LANGUAGE_FONT_ASSETS.get(language, ())


def get_font_assets(directory, assets):
    directory = directory / "fonts"
    return [
        {"family": family, "weight": weight,
         "source": _data_url(path, "font/woff2")}
        for family, filename, weight in assets
        if (path := directory / filename).is_file()
    ]


BASE_TEXT_LANGUAGE = "ko"
TEXT_FOLDER = "js/texts/"
TEXT_FALLBACK_SCRIPT = "js/common/text_fallback.js"
DEV_VERSION = '<span data-text="page.devVersion"></span>'


def text_script_path(rel_path, language):
    if language == BASE_TEXT_LANGUAGE or not rel_path.startswith(TEXT_FOLDER):
        return rel_path
    return f"{TEXT_FOLDER}{language}/{rel_path[len(TEXT_FOLDER):]}"


def app_version(directory):
    try:
        metadata = json.loads((directory.parent / "release.json").read_text(encoding="utf-8", errors="replace"))
        tag = metadata.get("tag") if isinstance(metadata, dict) else None
        if isinstance(tag, str) and tag.strip():
            return escape(tag.strip())
    except (OSError, ValueError):
        pass
    return DEV_VERSION


def render_html(directory, language):
    if language not in ui_locale.UI_LANGUAGES:
        raise ValueError(server_text(None, "shell_language_unsupported", language=language))
    html = (directory / "index.html").read_text(encoding="utf-8", errors="replace")
    icon = "images/adesk.ico"
    if f'src="./{icon}"' in html:
        html = html.replace(f'src="./{icon}"', f'src="{_data_url(directory / icon, "image/x-icon")}"')
    html = html.replace("<!--APP_VERSION-->", app_version(directory))
    html = re.sub(r'<html lang="[^"]*">', f'<html lang="{language}">', html, count=1)
    options = "\n".join(
        f'<option value="{escape(code)}">{escape(name)}</option>'
        for code, name, _ in ui_locale.UI_LANGUAGE_OPTIONS
    )
    html = html.replace("<!--UI_LANGUAGE_OPTIONS-->", options)

    def replace_css(match):
        rel_path = match.group(1)
        content = (directory / rel_path).read_text(encoding="utf-8", errors="replace")
        return f"<style>{content}</style>"

    html = re.sub(r'<link\s+rel="stylesheet"\s+href="\./([^"]+)">', replace_css, html)

    use_fallback = language not in (BASE_TEXT_LANGUAGE, ui_locale.FALLBACK_UI_LANGUAGE)
    text_language = ui_locale.FALLBACK_UI_LANGUAGE if use_fallback else language
    translations = []
    first_script = True

    def inline_script(rel_path):
        content = (directory / rel_path).read_text(encoding="utf-8", errors="replace")
        return f"<script>{content}</script>"

    def replace_js(match):
        nonlocal first_script
        rel_path = match.group(1)
        if rel_path == TEXT_FALLBACK_SCRIPT:
            if not use_fallback:
                return ""
            complete = (
                "<script>Object.assign(window.ADesk.texts, "
                "window.ADesk.common.completeTextFallback());</script>"
            )
            return inline_script(rel_path) + "".join(translations) + complete
        if use_fallback and rel_path.startswith(TEXT_FOLDER):
            translation = text_script_path(rel_path, language)
            if (directory / translation).is_file():
                translations.append(inline_script(translation))
        prefix = "<script>window.LOCAL_REQUIRE_BACKEND = true;</script>" if first_script else ""
        first_script = False
        return prefix + inline_script(text_script_path(rel_path, text_language))

    return re.sub(r'<script\s+src="\./([^"]+)"></script>', replace_js, html)


def render_remote_html(directory, language, methods, kind):
    marker = (f'<html lang="{language}" data-remote="{escape(",".join(methods))}"'
              f' data-remote-kind="{escape(kind)}">')
    return render_html(directory, language).replace(f'<html lang="{language}">', marker, 1)
