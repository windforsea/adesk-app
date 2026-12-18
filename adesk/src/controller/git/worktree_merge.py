import hashlib
import json
from pathlib import Path

from ...fileio import is_link
from ...git import merge_ops
from ...git.host_commit import git_checked, run_git
from ...project import project_map


_LEGACY_SKELETON_DIGESTS = {
    "a5a5eda420001de62fa5446647f77a6328579c59cebfa14c2a10601c8eacb392",
    "1230fc0f92aa735e764ac3489c95d0e46e344bd6bea0712def46a39bc38ad6e0",
}


def _has_link_within(root, path):
    root = Path(root).resolve()
    current = Path(path)
    while True:
        if is_link(current):
            return True
        if current.resolve() == root:
            return False
        if current.parent == current:
            return True
        current = current.parent


def is_skeleton(root):
    path = Path(root) / project_map.MAP_NAME
    if not path.is_file() or path.is_symlink() or path.parent.resolve() != Path(root).resolve() / "adk":
        return False
    tracked = run_git(root, "ls-files", "-z", "--", project_map.MAP_NAME)
    if tracked.returncode or tracked.stdout:
        return False
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
        return text == project_map.SKELETON or hashlib.sha256(text.encode("utf-8")).hexdigest() in _LEGACY_SKELETON_DIGESTS
    except OSError:
        return False


def _files(root):
    output = git_checked(root, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    entries = iter(output.split("\0"))
    files = []
    for entry in entries:
        if not entry:
            continue
        if "R" in entry[:2] or "C" in entry[:2]:
            next(entries, None)
        if entry == "?? " + project_map.MAP_NAME and is_skeleton(root):
            continue
        files.append(entry[3:])
    return files


def preview(link, direction, work_head, target_head):
    source = dict(path=link["worktree"], branch=link["branch"], commit=work_head)
    target = dict(path=link["target_root"], branch=link["target_branch"], commit=target_head)
    if direction == "pull":
        source, target = target, source
    source["subject"] = git_checked(link["project_root"], "log", "-1", "--format=%s", source["commit"]).strip()[:120]
    source_files = _files(source["path"])
    target_files = _files(target["path"])
    return dict(direction=direction, source=source, target=target,
                **_merge_status(target["path"], source["commit"], target_files),
                target_files=target_files[:20], source_files=source_files[:20], source_file_count=len(source_files))


def _merge_status(target_path, source_commit, target_files):
    problem = "dirty" if target_files else None
    if merge_ops.operation_in_progress(target_path):
        problem = "in_progress"
    return dict(problem=problem, contained=merge_ops.contained(target_path, source_commit))


def _direction_state(plan, busy):
    has_new = not plan["contained"]
    if busy:
        return dict(has_new=has_new, can_run=False, reason="busy")
    if not has_new:
        return dict(has_new=False, can_run=False, reason="no_commits")
    if plan["problem"]:
        return dict(has_new=True, can_run=False, reason=plan["problem"])
    return dict(has_new=True, can_run=True, reason=None)


def panel_status(link, work_head, target_head, *, busy=False):
    work_files = _files(link["worktree"])
    target_files = _files(link["target_root"])
    pull = _merge_status(link["worktree"], target_head, work_files)
    push = _merge_status(link["target_root"], work_head, target_files)
    return dict(
        link_id=link["id"],
        pull=_direction_state(pull, busy),
        push=_direction_state(push, busy),
    )


def has_remaining_dependency(items):
    return any(Path(item["target"]).exists() or is_link(Path(item["target"])) for item in items)


def unsafe_dependencies(link):
    root = Path(link["worktree"]).resolve()
    bad = []
    for item in link["dependencies"]:
        target = Path(item["target"])
        if not target.exists() and not is_link(target):
            continue
        try:
            parent = target.parent.resolve()
            parent.relative_to(root)
            matches = (not _has_link_within(root, target.parent) and is_link(target)
                       and target.resolve() == Path(item["source"]).resolve())
        except (OSError, ValueError):
            matches = False
        if not matches:
            bad.append(item["name"])
    return bad


def safe_records_source(worktree):
    root = Path(worktree).resolve()
    source = Path(worktree) / "adk" / "chat"
    if not source.exists() and not is_link(source):
        return None
    if not source.is_dir() or is_link(source) or _has_link_within(root, source.parent):
        return False
    try:
        source.resolve().relative_to(root)
    except (OSError, ValueError):
        return False
    return source


def safe_records_base(project_root, records_dir):
    root = Path(project_root).resolve()
    base = Path(project_root) / "adk" / "chat" / records_dir
    for part in (Path(project_root) / "adk", Path(project_root) / "adk" / "chat", base):
        if is_link(part):
            return None
        if part.exists():
            try:
                part.resolve().relative_to(root)
            except (OSError, ValueError):
                return None
    return base


def validate_records_destination(project_root, records_dir, destination):
    base = safe_records_base(project_root, records_dir)
    if base is None:
        return None, "protected"
    if not isinstance(destination, str) or not destination.strip() or "\0" in destination:
        return None, "invalid"
    target = Path(destination)
    if not target.is_absolute() or not target.name or target.name in (".", ".."):
        return None, "invalid"
    if "/" in target.name or "\\" in target.name:
        return None, "invalid"
    if is_link(target.parent):
        return None, "protected"
    try:
        same_parent = target.parent == base or target.parent.resolve() == base.resolve()
    except OSError:
        same_parent = False
    if not same_parent:
        return None, "invalid"
    candidate = base / target.name
    if candidate.exists() or is_link(candidate):
        return None, "collision"
    return candidate, None


def cleanup_scope(link, check):
    own = {item["name"] for item in link["dependencies"]}
    skeleton = is_skeleton(link["worktree"])
    output = git_checked(link["worktree"], "status", "--porcelain=v1", "-z", "--ignored",
                         "--untracked-files=all")
    items = iter(output.split("\0"))
    modified = untracked = ignored = 0
    remaining, raw_entries = [], []
    for entry in items:
        if len(entry) <= 3:
            continue
        code = entry[:2]
        raw = entry[3:]
        if "R" in code or "C" in code:
            next(items, None)
        name = raw.rstrip("/")
        if name.startswith("adk/chat/") or name in ("adk/chat", "adk"):
            continue
        if name in own or any(name.startswith(dep + "/") for dep in own):
            continue
        if entry == "?? " + project_map.MAP_NAME and skeleton:
            continue
        if len(remaining) < 20:
            remaining.append(name)
        raw_entries.append([code, name])
        if code == "!!":
            ignored += 1
        elif code == "??":
            untracked += 1
        else:
            modified += 1
    records = (Path(link["worktree"]) / "adk" / "chat").is_dir()
    digest = hashlib.sha256(json.dumps(dict(
        id=link["id"],
        path=check["path"],
        branch=check["branch"],
        target_branch=link["target_branch"],
        commit=check["commit"],
        merged=check["merged"],
        records=records,
        dependencies=sorted(own),
        entries=sorted(raw_entries),
    ), sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    return dict(
        commit=check["commit"],
        unmerged=not check["merged"],
        modified_count=modified,
        untracked_count=untracked,
        ignored_count=ignored,
        file_count=len(raw_entries),
        files=remaining,
        scope_hash=digest,
    )


def execute(source, target):
    root = target["path"]
    removed = is_skeleton(root)
    if removed:
        (Path(root) / project_map.MAP_NAME).unlink()
    try:
        result = merge_ops.merge_commit(root, source["commit"], branch=target["branch"],
                                        expected_head=target["commit"],
                                        message=f"Merge branch '{source['branch']}' into {target['branch']}")
    finally:
        if removed:
            project_map.ensure_skeleton(root)
    if result["status"] == "dirty":
        result["files"] = _files(root)[:20]
    return result
