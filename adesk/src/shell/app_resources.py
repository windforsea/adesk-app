from __future__ import annotations

from ..texts import server_text
import base64
from html import escape
import json
from pathlib import Path
import re
import sys

from ..storage.store_settings import UI_LANGUAGES


def is_allowed_local_navigation(uri) -> bool:
    return (uri or "").lower().split("#", 1)[0] == "about:blank"


def resource_dir():
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "adesk" / "static"
    return Path(__file__).resolve().parents[2] / "static"


PET_ART_NAMES = ("cream", "white", "cream-motion", "white-motion")
DONATION_LINKS = (("ko_fi", "https://ko-fi.com/windforsea"),)


def _png_data_url(path):
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def get_pet_art(directory, names):
    directory = directory / "images" / "pets"
    art = {}
    for name in names:
        path = directory / f"{name}.png"
        if path.is_file():
            art[name] = _png_data_url(path)
    return art


def get_donation_art(directory):
    art = {"links": [{"id": platform, "url": url} for platform, url in DONATION_LINKS]}
    try:
        art["kakaopay"] = _png_data_url(directory / "images" / "donate" / "kakaopay.png")
    except OSError:
        pass
    return art


FONT_ASSETS = (
    ("Wanted Sans Variable", "WantedSansVariable.woff2", "100 900"),
    ("JetBrains Mono", "JetBrainsMonoVariable.woff2", "100 800"),
)


def get_font_assets(directory, assets):
    directory = directory / "fonts"
    return [
        {"family": family, "weight": weight,
         "source": "data:font/woff2;base64," + base64.b64encode(path.read_bytes()).decode("ascii")}
        for family, filename, weight in assets
        if (path := directory / filename).is_file()
    ]


BASE_TEXT_LANGUAGE = "ko"
TEXT_FOLDER = "js/texts/"
DEV_VERSION = '<span data-text="page.devVersion"></span>'


def text_script_path(rel_path, language):
    if language == BASE_TEXT_LANGUAGE or not rel_path.startswith(TEXT_FOLDER):
        return rel_path
    return f"{TEXT_FOLDER}{language}/{rel_path[len(TEXT_FOLDER):]}"


def render_html(directory, language):
    if language not in UI_LANGUAGES:
        raise ValueError(server_text(None, "shell_language_unsupported", language=language))
    html = (directory / "index.html").read_text(encoding="utf-8", errors="replace")
    version = DEV_VERSION
    try:
        metadata = json.loads((directory.parent / "release.json").read_text(encoding="utf-8", errors="replace"))
        tag = metadata.get("tag") if isinstance(metadata, dict) else None
        if isinstance(tag, str) and tag.strip():
            version = escape(tag.strip())
    except (OSError, ValueError):
        pass
    html = html.replace("<!--APP_VERSION-->", version)
    html = re.sub(r'<html lang="[^"]*">', f'<html lang="{language}">', html, count=1)

    def replace_css(match):
        rel_path = match.group(1)
        content = (directory / rel_path).read_text(encoding="utf-8", errors="replace")
        return f"<style>{content}</style>"

    html = re.sub(r'<link\s+rel="stylesheet"\s+href="\./([^"]+)">', replace_css, html)

    script_idx = 0

    def replace_js(match):
        nonlocal script_idx
        rel_path = text_script_path(match.group(1), language)
        content = (directory / rel_path).read_text(encoding="utf-8", errors="replace")
        prefix = "<script>window.LOCAL_REQUIRE_BACKEND = true;</script>" if script_idx == 0 else ""
        script_idx += 1
        return f"{prefix}<script>{content}</script>"

    return re.sub(r'<script\s+src="\./([^"]+)"></script>', replace_js, html)
