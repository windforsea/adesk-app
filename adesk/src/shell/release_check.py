from __future__ import annotations

from ..texts import server_text
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
import unicodedata
from urllib.parse import unquote, urlsplit
import urllib.request
import uuid

from .. import app_update
from ..fileio import atomic_text

CHANNEL = Path(__file__).resolve().parents[2] / "data" / "release_channel.json"
LATEST_LIMIT = 65536
LATEST_TIMEOUT = 10
DOWNLOAD_TIMEOUT = 30
CHUNK = 1 << 16
SHA256 = re.compile(r"[0-9a-f]{64}", re.ASCII)
LATEST_TEXT = ("commit", "product_tree", "published_at")
PACKAGES = ("linux-x86_64", "macos-arm64")
PACKAGE_URL = re.compile(r"https://(?:[A-Za-z0-9._~-]+/)+[A-Za-z0-9._~-]+\.tar\.gz", re.ASCII)
INSTALL_SCRIPT = "install.sh"
NOTES_MAX_ITEMS = 20
NOTES_MAX_LENGTH = 200
WEB_SCHEMES = ("http", "https")
WEB_PREFIXES = ("http://", "https://")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _check_download_scheme(source: str, target: str) -> None:
    if target not in WEB_SCHEMES or (source == "https" and target != "https"):
        raise ValueError(server_text(None, "update_release_scheme"))


class _DownloadRedirect(urllib.request.HTTPRedirectHandler):
    max_redirections = 5
    max_repeats = 5

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        try:
            _check_download_scheme(req.type, urlsplit(newurl).scheme)
        except ValueError:
            fp.close()
            raise
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_NoRedirect)
_DOWNLOAD_OPENER = urllib.request.build_opener(_DownloadRedirect)


def channel_url(path: Path = CHANNEL) -> str:
    value = json.loads(Path(path).read_text(encoding="utf-8", errors="replace"))
    url = value.get("url") if isinstance(value, dict) else None
    if not isinstance(url, str) or not url.startswith("https://") or len(url.rstrip("/")) <= len("https://"):
        raise ValueError(server_text(None, "update_channel_https"))
    return url.rstrip("/")


def _open(url: str, timeout: float, opener=_OPENER):
    response = opener.open(url, timeout=timeout)
    if response.status not in (None, 200):
        response.close()
        raise OSError(server_text(None, "update_server_response", status=response.status))
    return response


def open_download(url: str, timeout: float):
    return _open(url, timeout, _DOWNLOAD_OPENER)


def save_download(response, stream, *, max_size=None, deadline=None, progress=None) -> tuple[int, str]:
    digest, received = hashlib.sha256(), 0
    while True:
        chunk = response.read1(CHUNK)
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError
        if not chunk:
            return received, digest.hexdigest()
        received += len(chunk)
        if max_size is not None and received > max_size:
            raise ValueError(server_text(None, "update_download_too_large"))
        digest.update(chunk)
        stream.write(chunk)
        if progress is not None:
            progress(received)


def _valid_zip_path(value) -> bool:
    if not isinstance(value, str) or not value.endswith(".zip"):
        return False
    if "\\" in value or "?" in value or "#" in value:
        return False
    if value.startswith(WEB_PREFIXES):
        if any(ch.isspace() or unicodedata.category(ch) == "Cc" for ch in value):
            return False
        try:
            address = urlsplit(value)
            address.port
        except ValueError:
            return False
        return (bool(address.hostname) and address.path.endswith(".zip")
                and all(unquote(part) != ".." for part in address.path.split("/")))
    if not value.startswith("releases/") or "//" in value or ":" in value:
        return False
    if any(ord(ch) < 33 for ch in value):
        return False
    return all(part not in ("", ".", "..") for part in value.split("/"))


def _download_url(base: str, zip_path: str) -> str:
    url = zip_path if zip_path.startswith(WEB_PREFIXES) else base.rstrip("/") + "/" + zip_path
    _check_download_scheme(urlsplit(base).scheme, urlsplit(url).scheme)
    return url


def _clean_notes(value) -> list[str] | None:
    if not isinstance(value, list) or not (1 <= len(value) <= NOTES_MAX_ITEMS):
        return None
    cleaned = []
    for item in value:
        if not isinstance(item, str):
            return None
        text = item.strip()
        if not (1 <= len(text) <= NOTES_MAX_LENGTH):
            return None
        if any(ord(ch) < 32 or ord(ch) == 127 or unicodedata.category(ch) in ("Cc", "Zl", "Zp") for ch in text):
            return None
        cleaned.append(text)
    return cleaned


def _valid_package(value) -> bool:
    return (isinstance(value, dict) and type(value.get("size")) is int and value["size"] > 0
            and isinstance(value.get("sha256"), str) and bool(SHA256.fullmatch(value["sha256"]))
            and isinstance(value.get("url"), str) and bool(PACKAGE_URL.fullmatch(value["url"]))
            and ".." not in value["url"].split("/")
            and ("tag" not in value or app_update.package_version(value["tag"]) is not None))


def _clean_packages(value) -> dict:
    if not isinstance(value, dict):
        return {}
    return {name: value[name] for name in PACKAGES if _valid_package(value.get(name))}


def install_command(package: dict) -> str:
    fetch = "wget -qO-" if shutil.which("wget") and not shutil.which("curl") else "curl -fsSL"
    return f"{fetch} {package['url'].rpartition('/')[0]}/{INSTALL_SCRIPT} | sh"


def validate_latest(value) -> dict:
    if not isinstance(value, dict):
        raise ValueError(server_text(None, "update_latest_object"))
    if app_update.numeric_version(value.get("tag")) is None:
        raise ValueError(server_text(None, "update_latest_version"))
    if not isinstance(value.get("sha256"), str) or not SHA256.fullmatch(value["sha256"]):
        raise ValueError(server_text(None, "update_latest_hash"))
    if type(value.get("size")) is not int or value["size"] <= 0:
        raise ValueError(server_text(None, "update_latest_size"))
    if not _valid_zip_path(value.get("zip")):
        raise ValueError(server_text(None, "update_latest_path"))
    for key in LATEST_TEXT:
        if not isinstance(value.get(key), str) or not value[key].strip():
            raise ValueError(server_text(None, "update_latest_missing", key=key))
    result = dict(value)
    for key in ("notes", "notes_en"):
        if key in result:
            cleaned = _clean_notes(result[key])
            if cleaned is None:
                result.pop(key, None)
            else:
                result[key] = cleaned
    packages = _clean_packages(result.pop("packages", None))
    if packages:
        result["packages"] = packages
    return result


def fetch_latest(base: str, timeout: float = LATEST_TIMEOUT) -> dict:
    with _open(base.rstrip("/") + "/latest.json", timeout) as response:
        data = response.read(LATEST_LIMIT + 1)
    if len(data) > LATEST_LIMIT:
        raise ValueError(server_text(None, "update_latest_too_large"))
    return validate_latest(json.loads(data.decode("utf-8", errors="replace")))


def is_newer(latest: dict, current: str) -> bool:
    new, old = app_update.numeric_version(latest.get("tag")), app_update.numeric_version(current)
    return new is not None and old is not None and new > old


def download_release(base: str, latest: dict, product: Path, progress=None,
                     timeout: float = DOWNLOAD_TIMEOUT) -> Path:
    latest = validate_latest(latest)
    url = _download_url(base, latest["zip"])
    directory = app_update.runtime_directory(Path(product))
    temporary = directory / f".download-{uuid.uuid4().hex}.part"
    target = directory / f"adesk-{latest['tag']}.zip"
    total = latest["size"]
    report = None if progress is None else lambda received: progress(received, total)
    try:
        with open_download(url, timeout) as response, temporary.open("wb") as stream:
            received, digest = save_download(response, stream, max_size=total, progress=report)
        if received != total:
            raise ValueError(server_text(None, "update_download_size"))
        if digest != latest["sha256"]:
            raise ValueError(server_text(None, "update_download_hash"))
        app_update.verify_archive(temporary, latest["tag"])
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def worker_command(product: Path, python: Path, archive: Path, version: str) -> list[str]:
    product = Path(product)
    return [str(python), "-I", "-B", str(product / "scripts" / "update_release.py"), "--bootstrap",
            "--product", str(product), "--zip", str(archive), "--version", version]


def _write_notes(directory: Path, notes) -> None:
    path = directory / "notes.txt"
    cleaned = _clean_notes(notes)
    if not cleaned:
        path.unlink(missing_ok=True)
        return
    atomic_text(path, "\n".join(cleaned) + "\n")


def start_worker(product: Path, archive: Path, version: str, notes) -> list[str]:
    product = Path(product).resolve()
    command = worker_command(product, app_update.ensure_updater(product), Path(archive), version)
    directory = app_update.runtime_directory(product)
    _write_notes(directory, notes)
    try:
        subprocess.Popen(command, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except BaseException:
        (directory / "notes.txt").unlink(missing_ok=True)
        raise
    return command


def take_result_notice(product: Path) -> tuple[bool, str]:
    path = app_update.update_result_path(product)
    if not path.is_file():
        return False, ""
    try:
        claimed = path.rename(path.with_name(f".result-{uuid.uuid4().hex}.json"))
    except FileNotFoundError:
        return False, ""
    try:
        result = app_update.read_json(claimed)
    finally:
        claimed.unlink(missing_ok=True)
    if result is None:
        return False, ""
    if result.get("status") == "success":
        version = result.get("version") or server_text(None, "update_new_version")
        return True, server_text(None, "update_done", version=version)
    error = result.get("error")
    return False, error if isinstance(error, str) and error.strip() else server_text(None, "update_failed")
