from pathlib import Path

from ...git import merge_ops
from ...git.host_commit import git_checked, run_git
from ...project import project_map


def is_skeleton(root):
    path = Path(root) / project_map.MAP_NAME
    if not path.is_file() or path.is_symlink() or path.parent.resolve() != Path(root).resolve() / "adk":
        return False
    tracked = run_git(root, "ls-files", "-z", "--", project_map.MAP_NAME)
    if tracked.returncode or tracked.stdout:
        return False
    try:
        return path.read_text(encoding="utf-8", errors="replace") == project_map.SKELETON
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
    problem = "dirty" if target_files else None
    if merge_ops.operation_in_progress(target["path"]):
        problem = "in_progress"
    return dict(direction=direction, source=source, target=target, problem=problem,
                contained=merge_ops.contained(target["path"], source["commit"]),
                target_files=target_files[:20], source_files=source_files[:20], source_file_count=len(source_files))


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
