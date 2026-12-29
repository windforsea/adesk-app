from __future__ import annotations

from ..texts import server_text
import locale
import re
from pathlib import Path
from urllib.parse import unquote, urlparse

from ..plan import sources as plan_sources
from .external_open import MAX_PATH_CHARS, MAX_URL_CHARS, checked_local_path
from ..fileio import is_link
from ..storage.store_settings import has_control_chars as _has_controls, normalize_web_urls

_DIRECT = {
    "html": "html", "htm": "html", "pdf": "pdf",
    **dict.fromkeys(("png", "jpg", "jpeg", "webp", "gif", "svg", "bmp", "ico"), "image"),
    **dict.fromkeys(("mp4", "webm"), "video"),
    **dict.fromkeys(("mp3", "wav", "ogg", "m4a", "flac", "opus"), "audio"),
}
_PREVIEW = {"docx": ".preview.pdf", "pptx": ".preview.pdf",
            "xlsx": ".preview.html", "csv": ".preview.html", "tsv": ".preview.html"}
_TEXT = {"md": "markdown", "txt": "plain", "json": "plain"}
TEXT_LIMIT = 2 * 1024 * 1024
_LINE_SUFFIX = re.compile(r":\d+(?:-\d+|:\d+)?$")


def _checked_path(raw: str, project_root: str | Path | None) -> Path:
    if not project_root:
        raise ValueError(server_text(None, "shell_project_required"))
    base = Path(project_root).absolute()
    if is_link(base):
        raise ValueError(server_text(None, "shell_preview_link"))
    return checked_local_path(raw, base, link_error=server_text(None, "shell_preview_link"))


def local_view_kind(raw: str, project_root: str | Path | None = None) -> str | None:
    if not isinstance(raw, str) or _has_controls(raw) or not Path(raw.replace("\\", "/")).is_absolute():
        return None
    try:
        path = checked_local_path(raw, project_root)
    except (OSError, ValueError):
        return None
    if not path.is_file():
        return None
    return _DIRECT.get(path.suffix.lower().lstrip("."))


def file_marker(path: Path) -> dict | None:
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return dict(size=stat.st_size, mtime_ns=stat.st_mtime_ns,
                ctime_ns=stat.st_ctime_ns, device=stat.st_dev, inode=stat.st_ino)


def _web_candidate(raw: str, path_text: str, project_root: str | Path | None) -> tuple[str | None, Path | None]:
    if re.match(r"https?:", raw, re.I):
        return raw, None
    authority = re.split(r"[/?#]", raw, maxsplit=1)[0]
    host = authority.split(":", 1)[0]
    scheme = urlparse(raw).scheme
    if scheme and not re.match(r"^[a-zA-Z]:[/\\]", raw):
        if raw[len(scheme) + 1:].startswith("/") or (
                "." not in scheme and scheme.lower() != "localhost"):
            raise ValueError(server_text(None, "shell_preview_scheme"))
    if (path_text.startswith(("/", "./", "../")) or "\\" in raw
            or re.match(r"^[a-zA-Z]:", path_text)
            or Path(host).suffix.lower().lstrip(".") in {*_DIRECT, *_PREVIEW, *_TEXT}):
        return None, None
    checked = None
    if project_root and ":" not in path_text:
        checked = _checked_path(path_text, project_root)
        if checked.exists():
            return None, checked
        first = _checked_path(path_text.split("/", 1)[0], project_root)
        if first.exists():
            return None, checked
    if "%" in authority or "@" in authority:
        return None, checked
    if authority.endswith(":"):
        raise ValueError(server_text(None, "shell_url_port_invalid"))
    if _has_controls(unquote(raw)):
        raise ValueError(server_text(None, "shell_target_unopenable"))
    if host.lower() == "localhost":
        return "http://" + raw, checked
    if "." in host or authority.startswith("["):
        return "https://" + raw, checked
    return None, checked


def resolve_target(raw: str, project_root: str | Path | None, path_only: bool = False) -> dict:
    if not isinstance(raw, str) or not raw.strip() or _has_controls(raw):
        raise ValueError(server_text(None, "shell_target_unopenable"))
    raw = raw.strip()
    path_text = unquote(_LINE_SUFFIX.sub("", raw.split("#", 1)[0])).replace("\\", "/")
    web, checked = (None, None) if path_only else _web_candidate(raw, path_text, project_root)
    if web is not None:
        if len(web) > MAX_URL_CHARS:
            raise ValueError(server_text(None, "shell_url_too_long"))
        url = normalize_web_urls({"left": web})["left"]
        return dict(kind="web", status="ready", url=url)
    if urlparse(raw).scheme and not re.match(r"^[a-zA-Z]:[/\\]", raw):
        raise ValueError(server_text(None, "shell_preview_scheme"))
    if (not path_text or len(path_text) > MAX_PATH_CHARS or _has_controls(path_text)
            or re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", path_text)
            and not re.match(r"^[a-zA-Z]:/", path_text)):
        raise ValueError(server_text(None, "shell_path_unopenable"))
    path = checked if checked is not None else _checked_path(path_text, project_root)
    root = Path(project_root).resolve()
    inside = path.is_relative_to(root)
    relative = path.relative_to(root).as_posix() if inside else path.as_posix()
    extension = path.suffix.lower().lstrip(".")
    is_plan = inside and path.parent == root / "adk" / "plans" and extension == "md"
    kind = ("plan" if is_plan else "office" if extension in _PREVIEW
            else "text" if extension in _TEXT else _DIRECT.get(extension, "file"))
    result = dict(kind=kind, status="ready", path=relative, original_path=str(path),
                  display_path=None, url=None, original_marker=file_marker(path), display_marker=None)
    if kind == "text":
        result["text_format"] = _TEXT[extension]
    if not path.exists():
        return dict(result, status="missing")
    if not path.is_file():
        return dict(result, status="directory")
    if is_plan:
        plan = plan_sources.validate_plan_path(root, relative)
        source = dict(kind="file", path=relative, title=plan_sources.extract_file_title(plan))
        return dict(result, source=source)
    if kind == "file":
        return dict(result, status="unsupported")
    if kind == "text":
        return dict(result, display_path=str(path), display_marker=file_marker(path))
    display = path
    if kind == "office":
        display = _checked_path(str(path) + _PREVIEW[extension], root)
        result["preview_path"] = str(display)
        marker = file_marker(display)
        if marker is None:
            return dict(result, status="preview_missing")
        if not display.is_file():
            return dict(result, status="directory")
        if marker["mtime_ns"] < result["original_marker"]["mtime_ns"]:
            result["status"] = "preview_stale"
    return dict(result, display_path=str(display), url=display.as_uri(), display_marker=file_marker(display))


def _decode_text(content: bytes) -> str:
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    try:
        return content.decode(locale.getencoding())
    except (UnicodeDecodeError, LookupError):
        raise ValueError(server_text(None, "shell_artifact_text_decode")) from None


def read_text(raw: str, project_root: str | Path | None) -> dict:
    target = resolve_target(raw, project_root)
    if target["kind"] != "text" or target["status"] != "ready":
        raise ValueError(server_text(None, "shell_artifact_text_only"))
    with Path(target["display_path"]).open("rb") as stream:
        content = stream.read(TEXT_LIMIT + 1)
    if len(content) > TEXT_LIMIT:
        raise ValueError(server_text(None, "shell_artifact_text_too_large"))
    text = _decode_text(content)
    if resolve_target(raw, project_root)["display_marker"] != target["display_marker"]:
        raise ValueError(server_text(None, "shell_artifact_text_saving"))
    return dict(target=target, text=text)
