# -*- coding: utf-8 -*-
import json
import os
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from stat import S_ISREG

from .texts import server_text


REPLACE_RETRY_SECONDS = 1.0


def is_link(path) -> bool:
    target = path if isinstance(path, Path) else Path(path)
    junction = getattr(target, "is_junction", None)
    return target.is_symlink() or bool(junction and junction())


def file_version(path):
    target = path if isinstance(path, Path) else Path(path)
    try:
        info = target.stat()
    except FileNotFoundError:
        return None
    if not S_ISREG(info.st_mode):
        return None
    return info.st_mtime_ns, info.st_size, info.st_ino


def resolve_in_root(
    root,
    target,
    *,
    link_error=None,
    outside_error=None,
) -> Path:
    base_abs = Path(root).absolute()
    base_resolved = base_abs.resolve()
    raw = Path(target)
    candidate = raw if raw.is_absolute() else base_abs / raw
    anchor = (
        base_abs if candidate.is_relative_to(base_abs)
        else base_resolved if candidate.is_relative_to(base_resolved)
        else None
    )
    if anchor is not None:
        for part in (candidate, *candidate.parents):
            if part == anchor or not part.is_relative_to(anchor):
                break
            if is_link(part):
                raise ValueError(server_text(None, "file_link_forbidden") if link_error is None else link_error)
    resolved = candidate.resolve()
    if not resolved.is_relative_to(base_resolved):
        raise ValueError(server_text(None, "file_path_outside") if outside_error is None else outside_error)
    return resolved


def normalize_rel_path(path) -> str:
    value = str(path or "").strip()
    if len(value) > 2 and value[0] == value[-1] and value[0] in "`\"'":
        value = value[1:-1].strip()
    value = value.replace("\\", "/")
    while value.startswith("./"):
        value = value[2:]
    return value


def _retry_locked(action):
    deadline = time.monotonic() + REPLACE_RETRY_SECONDS
    while True:
        try:
            return action()
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.01)


def replace_file(source, target):
    _retry_locked(lambda: os.replace(source, target))


def _atomic_write(path, mode, payload, *, before_replace=None, **open_kwargs):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".tmp_", suffix=".tmp")
    try:
        stream = os.fdopen(fd, mode, **open_kwargs)
    except Exception:
        os.close(fd)
        if os.path.exists(name):
            os.unlink(name)
        raise
    try:
        with stream as output:
            output.write(payload)
            output.flush()
            os.fsync(output.fileno())
        if before_replace is not None:
            before_replace()
        replace_file(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def atomic_bytes(path, data, *, before_replace=None):
    _atomic_write(path, "wb", data, before_replace=before_replace)


def atomic_text(path, text, *, before_replace=None):
    _atomic_write(
        path,
        "w",
        text,
        before_replace=before_replace,
        encoding="utf-8",
        errors="replace",
        newline="",
    )


def load_json(path):
    path = Path(path)

    def _load():
        with path.open(encoding="utf-8", errors="replace") as source:
            return json.load(source)

    return _retry_locked(_load)


def read_json(path):
    try:
        return load_json(path)
    except (OSError, ValueError):
        return None


def atomic_json(path, value):
    atomic_text(path, json.dumps(value, ensure_ascii=False, indent=2))


def append_line(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        stream.seek(0, os.SEEK_END)
        if stream.tell():
            stream.seek(-1, os.SEEK_END)
            if stream.read(1) != b"\n":
                text = "\n" + text
        stream.write(text.encode("utf-8", errors="replace"))
        stream.flush()
        os.fsync(stream.fileno())


@contextmanager
def file_mutex(path, timeout=5):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a+b") as handle:
        handle.seek(0, 2)
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        deadline = time.monotonic() + timeout
        while True:
            try:
                handle.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(server_text(None, "file_lock_timeout", name=path.name))
                time.sleep(0.05)
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


