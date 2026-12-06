from __future__ import annotations

from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
import urllib.request

_READ_LIMIT = 256 * 1024
_WEB_SCHEMES = ("http", "https")
_TOUCH_RELS = {"apple-touch-icon", "apple-touch-icon-precomposed"}


class _StopParsing(Exception):
    pass


class _IconLinks(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.icon = None
        self.touch_icon = None

    def handle_starttag(self, tag, attrs):
        if tag == "body":
            raise _StopParsing
        if tag != "link":
            return
        values = dict(attrs)
        href = (values.get("href") or "").strip()
        if not href:
            return
        rels = set((values.get("rel") or "").lower().split())
        if "icon" in rels and self.icon is None:
            self.icon = href
        elif rels & _TOUCH_RELS and self.touch_icon is None:
            self.touch_icon = href

    def handle_endtag(self, tag):
        if tag == "head":
            raise _StopParsing


def _web_url(url) -> bool:
    if not isinstance(url, str):
        return False
    parts = urlsplit(url.strip())
    return parts.scheme.lower() in _WEB_SCHEMES and bool(parts.netloc)


def _page_icon(url: str, timeout: float) -> str | None:
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "text/html"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        if "html" not in (response.headers.get("Content-Type") or "").lower():
            return None
        charset = response.headers.get_content_charset() or "utf-8"
        text = response.read(_READ_LIMIT).decode(charset, errors="replace")
        final_url = response.geturl() or url
    parser = _IconLinks()
    try:
        parser.feed(text)
        parser.close()
    except _StopParsing:
        pass
    href = parser.icon or parser.touch_icon
    if not href:
        return None
    icon = urljoin(final_url, href)
    return icon if _web_url(icon) else None


def find_icon(url, timeout=5.0) -> str | None:
    if not _web_url(url):
        return None
    url = url.strip()
    try:
        icon = _page_icon(url, timeout)
    except Exception:
        icon = None
    if icon:
        return icon
    parts = urlsplit(url)
    return f"{parts.scheme.lower()}://{parts.netloc.rpartition('@')[2]}/favicon.ico"
