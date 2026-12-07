from __future__ import annotations

from datetime import date
from pathlib import Path
import re
import shutil
import tempfile
import threading

from ..storage.store_settings import SETTINGS_DEFAULTS

SEED_DIR = Path(__file__).resolve().parents[2] / "data" / "memory_seed"
MEMORY_KINDS = {"troubleshoot", "constraint"}
FREQUENT_LIMIT = 10
FREQUENT_MIN_COUNT = 2
EXPIRE_DAYS_PER_COUNT = 60
EXPIRED_FOLDER = "memory-expired"
FREQUENT_READ_WAIT_SECONDS = 1.0
_UPDATED_LINE = re.compile(rb"^updated:[^\r\n]*", re.M)
_FREQUENT_LOCK = threading.Lock()
_FREQUENT_READERS = {}
_FREQUENT_CACHE = {}


def _read_head(path):
    lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    head = {}
    for line in lines[1:]:
        if line.strip() == "---":
            return head
        key, sep, value = line.partition(":")
        if sep:
            head[key.strip()] = value.strip()
    return {}


def _count(head):
    count = head.get("count", "")
    return int(count) if count.isdigit() else 1


def frequent_entries(memory_dir, limit=FREQUENT_LIMIT):
    key = (str(memory_dir), limit)
    with _FREQUENT_LOCK:
        reader = _FREQUENT_READERS.get(key)
        started = reader is None or not reader.is_alive()
        if started:
            reader = threading.Thread(target=_load_frequent, args=key, daemon=True, name="desk-memory-read")
            _FREQUENT_READERS[key] = reader
            reader.start()
    if started:
        reader.join(FREQUENT_READ_WAIT_SECONDS)
    return _FREQUENT_CACHE.get(key, [])


def _load_frequent(memory_dir, limit):
    _FREQUENT_CACHE[(memory_dir, limit)] = _scan_frequent(memory_dir, limit)


def _scan_frequent(memory_dir, limit):
    entries = []
    for path in Path(memory_dir).glob("*.md"):
        try:
            head = _read_head(path)
        except OSError:
            continue
        if head.get("kind", "").lower() in MEMORY_KINDS and _count(head) >= FREQUENT_MIN_COUNT:
            entries.append((-_count(head), path.name, head.get("summary", "")))
    return sorted((name, summary) for _, name, summary in sorted(entries)[:limit])


def expire_memory_entries(memory_dir, project_root, today=None):
    today = today or date.today()
    target = Path(project_root) / "adk" / "chat" / "runtime" / EXPIRED_FOLDER / today.strftime("%Y%m%d")
    moved = []
    for path in Path(memory_dir).glob("*.md"):
        try:
            head = _read_head(path)
            updated = date.fromisoformat(head.get("updated", ""))
        except (OSError, ValueError):
            continue
        if (today - updated).days <= EXPIRE_DAYS_PER_COUNT * max(_count(head), 1):
            continue
        target.mkdir(parents=True, exist_ok=True)
        try:
            shutil.move(path, target / path.name)
        except OSError:
            continue
        moved.append(path.name)
    return moved


def memory_path(data_dir, settings):
    if settings.get("desk_memory", SETTINGS_DEFAULTS["desk_memory"]) is False:
        return None
    data_dir = Path(data_dir).resolve()
    configured = settings.get("desk_memory_dir", SETTINGS_DEFAULTS["desk_memory_dir"]).strip()
    path = Path(configured).expanduser() if configured else data_dir / "memory"
    if not path.is_absolute():
        path = data_dir / path
    return path.resolve()


def _copy_seed(staging):
    shutil.copytree(SEED_DIR, staging, dirs_exist_ok=True)
    stamp = f"updated: {date.today().isoformat()}".encode()
    for path in staging.glob("*.md"):
        path.write_bytes(_UPDATED_LINE.sub(stamp, path.read_bytes(), count=1))


def prepare_memory_dir(data_dir, settings):
    path = memory_path(data_dir, settings)
    if path is None:
        return None
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent))
        try:
            _copy_seed(staging)
            staging.rename(path)
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise
    if not path.is_dir():
        raise ValueError("메모리 경로는 폴더여야 합니다.")
    return path
