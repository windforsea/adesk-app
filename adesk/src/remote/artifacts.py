from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
import re
import secrets
import threading
import time
from urllib.parse import quote

from ..shell.external_open import checked_local_path

PREFIX = "/artifact/"
TICKET_KINDS = ("image", "html", "pdf", "video", "audio", "office")
TICKET_IDLE_SECONDS = 3600
TICKETS_PER_DEVICE = 64
CHUNK_BYTES = 64 * 1024

_PAGES = {"html": "text/html; charset=utf-8", "htm": "text/html; charset=utf-8"}
_FONTS = {"woff": "font/woff", "woff2": "font/woff2", "ttf": "font/ttf", "otf": "font/otf"}
_ASSETS = {
    **_PAGES,
    **_FONTS,
    "css": "text/css; charset=utf-8",
    "js": "text/javascript; charset=utf-8",
    "mjs": "text/javascript; charset=utf-8",
    "json": "application/json; charset=utf-8",
    "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp", "gif": "image/gif",
    "svg": "image/svg+xml", "bmp": "image/bmp", "ico": "image/x-icon", "avif": "image/avif",
    "mp4": "video/mp4", "webm": "video/webm",
    "mp3": "audio/mpeg", "wav": "audio/wav", "ogg": "audio/ogg", "m4a": "audio/mp4", "flac": "audio/flac",
    "opus": "audio/ogg",
}
_TYPES = {**_ASSETS, "pdf": "application/pdf"}
_RANGE = re.compile(r"bytes=(\d*)-(\d*)")


@dataclass(frozen=True)
class Ticket:
    token: str
    device: str
    main: Path
    base: Path


class ArtifactTickets:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._issued = OrderedDict()

    def issue(self, token, device, target, project_root):
        if target.get("kind") not in TICKET_KINDS or not target.get("display_path"):
            return None
        main = Path(target["display_path"])
        root = Path(project_root).resolve()
        base = root if main.is_relative_to(root) else main.parent
        ticket = secrets.token_urlsafe(32)
        with self._lock:
            self._expire()
            owned = [key for key, (entry, _) in self._issued.items() if entry.device == device]
            for key in owned[:max(len(owned) - TICKETS_PER_DEVICE + 1, 0)]:
                del self._issued[key]
            self._issued[ticket] = Ticket(token, device, main, base), self._clock()
        return f"{PREFIX}{ticket}/{quote(main.relative_to(base).as_posix())}"

    def find(self, ticket):
        with self._lock:
            self._expire()
            if ticket not in self._issued:
                return None
            entry = self._issued[ticket][0]
            self._issued[ticket] = entry, self._clock()
            self._issued.move_to_end(ticket)
            return entry

    def _expire(self):
        limit = self._clock() - TICKET_IDLE_SECONDS
        while self._issued and next(iter(self._issued.values()))[1] <= limit:
            self._issued.popitem(last=False)


def _extension(path):
    return path.suffix.lower().lstrip(".")


def _hidden(parts):
    return any(part.startswith(".") for part in parts)


def find_file(entry, relative):
    main = relative == entry.main.relative_to(entry.base).as_posix()
    if not main and (_extension(entry.main) not in _PAGES or _hidden(relative.split("/"))):
        return None
    try:
        path = checked_local_path(str(entry.base / relative), entry.base)
        inside = path.relative_to(entry.base)
        if not path.is_file():
            return None
    except (OSError, ValueError):
        return None
    if not main and (_hidden(inside.parts) or _extension(path) not in _ASSETS):
        return None
    return path if _extension(path) in _TYPES else None


def response_headers(path):
    extension = _extension(path)
    headers = {
        "Content-Type": _TYPES[extension],
        "Accept-Ranges": "bytes",
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Content-Security-Policy": "sandbox allow-scripts" if extension in _PAGES else "sandbox",
    }
    if extension in _FONTS:
        headers["Access-Control-Allow-Origin"] = "*"
    return headers


def byte_range(header, size):
    if not header or not header.startswith("bytes=") or "," in header:
        return None
    match = _RANGE.fullmatch(header.strip())
    if match is None or not any(match.groups()):
        raise ValueError(header)
    first, last = match.groups()
    if not first:
        start, end = max(size - int(last), 0), size - 1
    else:
        start, end = int(first), min(int(last), size - 1) if last else size - 1
    if start > end:
        raise ValueError(header)
    return start, end


def copy_range(stream, write, start, length):
    stream.seek(start)
    while length > 0:
        chunk = stream.read(min(CHUNK_BYTES, length))
        if not chunk:
            return False
        write(chunk)
        length -= len(chunk)
    return True
