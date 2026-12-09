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
_PREPARE_LOCK = threading.Lock()
_FREQUENT_LOCK = threading.Lock()
_FREQUENT_READERS = {}
_FREQUENT_CACHE = {}
_FREQUENT_HEADS = {}


def _read_head(path):
    with path.open(encoding="utf-8-sig", errors="replace") as lines:
        if lines.readline().strip() != "---":
            return {}
        head = {}
        for line in lines:
            if line.strip() == "---":
                return head
            key, sep, value = line.partition(":")
            if sep:
                head[key.strip()] = value.strip()
    return {}


def _count(head):
    count = head.get("count", "")
    return int(count) if count.isdigit() else 1


def _start_frequent_reader(key):
    reader = _FREQUENT_READERS.get(key)
    if reader is None or not reader.is_alive():
        reader = threading.Thread(target=_load_frequent, args=(key,), daemon=True, name="desk-memory-read")
        _FREQUENT_READERS[key] = reader
        reader.start()
    return reader


def preload_frequent_entries(data_dir, settings):
    def preload():
        try:
            directory = memory_path(data_dir, settings)
        except (OSError, RuntimeError):
            return
        if directory is not None:
            with _FREQUENT_LOCK:
                _start_frequent_reader(str(directory))

    threading.Thread(target=preload, daemon=True, name="desk-memory-preload").start()


def frequent_entries(memory_dir, limit=FREQUENT_LIMIT):
    key = str(memory_dir)
    with _FREQUENT_LOCK:
        cached = _FREQUENT_CACHE.get(key)
        reader = _start_frequent_reader(key)
    if cached is None:
        reader.join(FREQUENT_READ_WAIT_SECONDS)
        return cached_frequent_entries(memory_dir, limit)
    return sorted(cached[:limit])


def cached_frequent_entries(memory_dir, limit=FREQUENT_LIMIT):
    with _FREQUENT_LOCK:
        entries = _FREQUENT_CACHE.get(str(memory_dir), ())
    return sorted(entries[:limit])


def _load_frequent(memory_dir):
    entries, heads = _scan_frequent(memory_dir, _FREQUENT_HEADS.get(memory_dir, {}))
    with _FREQUENT_LOCK:
        _FREQUENT_CACHE[memory_dir] = entries
        _FREQUENT_HEADS[memory_dir] = heads


def _scan_frequent(memory_dir, previous):
    entries = []
    heads = {}
    for path in Path(memory_dir).glob("*.md"):
        try:
            stat = path.stat()
            signature = (stat.st_mtime_ns, stat.st_size)
            cached = previous.get(path.name)
            head = cached[1] if cached is not None and cached[0] == signature else _read_head(path)
        except OSError:
            continue
        heads[path.name] = (signature, head)
        count = _count(head) if head.get("kind", "").lower() in MEMORY_KINDS else 0
        if count >= FREQUENT_MIN_COUNT:
            entries.append((-count, path.name, head.get("summary", "")))
    return [(name, summary) for _, name, summary in sorted(entries)], heads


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
    with _PREPARE_LOCK:
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            staging = Path(tempfile.mkdtemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent))
            try:
                _copy_seed(staging)
                staging.rename(path)
            except FileExistsError:
                shutil.rmtree(staging, ignore_errors=True)
            except BaseException:
                shutil.rmtree(staging, ignore_errors=True)
                raise
        if not path.is_dir():
            raise ValueError("메모리 경로는 폴더여야 합니다.")
    return path
