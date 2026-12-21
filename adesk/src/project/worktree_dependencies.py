from __future__ import annotations

import hashlib
import os
from pathlib import Path
import sys

from ..fileio import is_link
from ..git.host_commit import GitError, run_git

KINDS = {
    ".venv": ("requirements*.txt", "pyproject.toml", "setup.py", "setup.cfg", "Pipfile", "Pipfile.lock",
              "poetry.lock", "uv.lock"),
    "node_modules": ("package.json", "package-lock.json", "npm-shrinkwrap.json", "yarn.lock",
                     "pnpm-lock.yaml"),
}
MAX_DEPTH = 3
_SKIP = {".git", "adk", "__pycache__", ".venv", "node_modules"}


def find_environments(root):
    root = Path(root)
    found = []

    def walk(folder, depth):
        try:
            children = sorted(folder.iterdir(), key=lambda item: item.name)
        except OSError:
            return
        for child in children:
            if not child.is_dir() or is_link(child):
                continue
            if child.name in KINDS:
                found.append(child.relative_to(root).as_posix())
            elif depth < MAX_DEPTH and child.name not in _SKIP and not child.name.startswith("."):
                walk(child, depth + 1)

    walk(root, 1)
    return found


def _declarations(folder, kind):
    names = set()
    try:
        for pattern in KINDS[kind]:
            names.update(path.name for path in folder.glob(pattern) if path.is_file())
    except OSError:
        return None
    return sorted(names)


def _read(path):
    try:
        return Path(path).read_bytes()
    except OSError:
        return None


def _blob_id(data, object_id):
    if data is None:
        return None
    digest = hashlib.sha1 if len(object_id) == 40 else hashlib.sha256
    return digest(b"blob %d\0" % len(data) + data).hexdigest()


def _commit_names(root, commit, folder):
    prefix = "" if folder in ("", ".") else folder.rstrip("/") + "/"
    result = run_git(root, "ls-tree", "-z", commit, "--", prefix or ".")
    if result.returncode != 0:
        return {}
    names = {}
    for record in result.stdout.split("\0"):
        meta, _, name = record.partition("\t")
        fields = meta.split()
        if name.startswith(prefix) and len(fields) == 3:
            names[name[len(prefix):]] = (fields[1], fields[2])
    return names


def _matches(pattern, name):
    from fnmatch import fnmatchcase
    return fnmatchcase(name, pattern)


def compare_with_commit(source_root, commit, rel, names_by_folder=None):
    source_root = Path(source_root)
    path = Path(rel)
    kind = path.name
    folder = path.parent.as_posix()
    mine = _declarations(source_root / path.parent, kind)
    if not mine:
        return "unknown"
    if names_by_folder is None:
        names_by_folder = {}
    if folder not in names_by_folder:
        names_by_folder[folder] = _commit_names(source_root, commit, folder)
    theirs = sorted(name for name in names_by_folder[folder]
                    if any(_matches(pattern, name) for pattern in KINDS[kind]))
    if theirs != mine:
        return "differs"
    for name in mine:
        kind_name, object_id = names_by_folder[folder][name]
        if kind_name != "blob" or _blob_id(_read(source_root / path.parent / name), object_id) != object_id:
            return "differs"
    return None


def compare_folders(source_root, worktree, rel):
    path = Path(rel)
    kind = path.name
    mine = _declarations(Path(source_root) / path.parent, kind)
    theirs = _declarations(Path(worktree) / path.parent, kind)
    if not mine or theirs is None:
        return "unknown"
    if mine != theirs:
        return "differs"
    for name in mine:
        if _read(Path(source_root) / path.parent / name) != _read(Path(worktree) / path.parent / name):
            return "differs"
    return None


def _target_problem(worktree, rel):
    target = Path(worktree) / rel
    if target.exists() or is_link(target):
        return "exists"
    if not target.parent.is_dir() or is_link(target.parent):
        return "folder"
    try:
        tracked = run_git(worktree, "ls-files", "-z", "--", rel)
        ignored = [run_git(worktree, "check-ignore", "-q", "--no-index", "--", name,
                           extra_env={"GIT_LITERAL_PATHSPECS": "0"}) for name in (rel, rel + "/")]
    except GitError:
        return "unknown"
    if tracked.returncode != 0 or tracked.stdout:
        return "tracked"
    if any(item.returncode not in (0, 1) for item in ignored):
        return "unknown"
    if any(item.returncode != 0 for item in ignored):
        return "not_ignored"
    return None


def _source_problem(source_root, rel):
    source = Path(source_root) / rel
    if not source.is_dir() or is_link(source):
        return "outside"
    try:
        resolved = source.resolve()
        resolved.relative_to(Path(source_root).resolve())
    except (OSError, ValueError):
        return "outside"
    return None


def candidates(source_root, *, commit=None, worktree=None):
    items = []
    names_by_folder = {}
    for rel in find_environments(source_root):
        reason = _source_problem(source_root, rel)
        if reason is None:
            reason = (compare_folders(source_root, worktree, rel) if worktree is not None
                      else compare_with_commit(source_root, commit, rel, names_by_folder))
        if reason is None and worktree is not None:
            reason = _target_problem(worktree, rel)
        items.append(dict(name=rel, linkable=reason is None, reason=reason))
    return items


def _make_link(source, target):
    try:
        os.symlink(source, target, target_is_directory=True)
        return True
    except (OSError, NotImplementedError):
        pass
    if sys.platform == "win32":
        try:
            import _winapi
            _winapi.CreateJunction(str(source), str(target))
            return True
        except (OSError, AttributeError, ImportError):
            return False
    return False


def link(source_root, worktree, names):
    available = {item["name"]: item for item in candidates(source_root, worktree=worktree)}
    created, skipped = [], []
    for name in names:
        item = available.get(name)
        if item is None or not item["linkable"]:
            skipped.append(dict(name=name, reason=(item or {}).get("reason") or "unknown"))
            continue
        source = (Path(source_root) / name).resolve()
        target = Path(worktree) / name
        if _make_link(source, target):
            created.append(dict(name=name, source=str(source), target=str(target)))
        else:
            skipped.append(dict(name=name, reason="unsupported"))
    return created, skipped


def unlink(items):
    removed, kept = [], []
    for item in items:
        target = Path(item["target"])
        try:
            matches = is_link(target) and target.resolve() == Path(item["source"]).resolve()
        except OSError:
            matches = False
        if not matches:
            kept.append(item)
            continue
        try:
            if target.is_symlink():
                target.unlink()
            else:
                target.rmdir()
        except OSError:
            kept.append(item)
            continue
        removed.append(item)
    return removed, kept

