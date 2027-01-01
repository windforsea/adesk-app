from __future__ import annotations

from ..texts import server_text
import os
from pathlib import Path

from ..git import host_commit
from ..project import project_map

def fold_entries(entries):
    known = entries if isinstance(entries, (set, frozenset)) else set(entries)
    folded = {}
    for item in known:
        folded.setdefault(item.casefold(), []).append(item)
    for items in folded.values():
        items.sort()
    return folded


def check_path(path, entries, folded=None):
    path = os.path.normpath(path).replace("\\", "/")
    known = entries if isinstance(entries, (set, frozenset)) else set(entries)
    if path in known:
        return "exact", [path]
    parts = path.split("/")
    for depth in range(len(parts), 0, -1):
        prefix = "/".join(parts[:depth])
        if prefix in known:
            return "new", []
        matches = (folded.get(prefix.casefold(), ()) if folded is not None
                   else sorted(p for p in known if p.casefold() == prefix.casefold()))
        if matches:
            suffix = "/".join(parts[depth:])
            return ("ambiguous" if len(matches) > 1 else "case_mismatch"), [
                p + ("/" + suffix if suffix else "") for p in matches]
    return "new", []


def _disk_entries(root, paths, settings):
    entries, cache, count = set(), {}, 0
    try:
        for path in paths:
            parents = [""]
            parts = os.path.normpath(path).replace("\\", "/").split("/")
            for depth, part in enumerate(parts):
                following = []
                for parent in parents:
                    if parent not in cache:
                        with os.scandir(root / parent) as iterator:
                            children = []
                            for entry in iterator:
                                children.append(entry)
                                count += 1
                                if count > project_map.MAX_FILES:
                                    return entries, server_text(settings, "task_path_inventory_limit")
                        cache[parent] = children
                    for entry in cache[parent]:
                        relative = parent + "/" + entry.name if parent else entry.name
                        entries.add(relative)
                        if entry.name.casefold() == part.casefold() and depth + 1 < len(parts):
                            if entry.is_symlink() or Path(entry.path).resolve() != Path(entry.path).absolute():
                                return entries, server_text(settings, "task_path_inventory_link")
                            if entry.is_dir(follow_symlinks=False):
                                following.append(relative)
                parents = following
                if not parents:
                    break
    except OSError:
        return entries, server_text(settings, "task_path_inventory_access")
    return entries, ""


_UNSET = object()


def list_git_files(root) -> str | None:
    return project_map.git_text(Path(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard")


def _git_inventory(root, paths, listed, settings):
    if listed is None:
        return set(), "git", server_text(settings, "task_path_inventory_git_files")
    files = sorted(set(filter(None, listed.split("\0"))))
    reason = server_text(settings, "task_path_inventory_limit") if len(files) > project_map.MAX_FILES else ""
    files = files[:project_map.MAX_FILES]
    disk, disk_error = _disk_entries(root, paths, settings)
    git_entries = set(files)
    for file in files:
        git_entries.update("/".join(file.split("/")[:n]) for n in range(1, len(file.split("/"))))
    folded = {}
    for path in git_entries:
        folded.setdefault(path.casefold(), []).append(path)
    for path in disk - git_entries:
        try:
            aliases = any((root / other).samefile(root / path) for other in folded.get(path.casefold(), []))
        except OSError:
            aliases = False
        if not aliases:
            git_entries.add(path)
    return git_entries, "git", reason or disk_error


def _inventory(root, paths, settings, listed=_UNSET):
    if listed is not _UNSET:
        return _git_inventory(root, paths, listed, settings)
    seen = []

    def lookup():
        value = project_map.git_text(root, "rev-parse", "--show-toplevel")
        seen.append(value)
        return value

    if host_commit.check_repo_root(root, lookup):
        return _git_inventory(root, paths, list_git_files(root), settings)
    top = seen[0] if seen else None
    if seen and top is None and any((parent / ".git").exists() for parent in (root, *root.parents)):
        return set(), "git", server_text(settings, "task_path_inventory_git_root")
    files, reason = _disk_entries(root, paths, settings)
    return files, "filesystem", reason


def review(root, paths, *, settings=None, git_files=_UNSET):
    root = Path(root).resolve()
    known, source, reason = _inventory(root, paths, settings, listed=git_files)
    folded = fold_entries(known) if paths else {}
    items = []
    for path in paths:
        status, candidates = check_path(os.path.normpath(path).replace("\\", "/"), known, folded=folded)
        detail = ""
        if reason:
            status, detail = "unknown", reason
        items.append(dict(path=path, status=status, candidates=candidates, detail=detail))
    return dict(source=source, items=items, blocked=any(
        item["status"] in ("case_mismatch", "ambiguous") for item in items))
