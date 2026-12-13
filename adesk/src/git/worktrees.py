from __future__ import annotations

import os
from pathlib import Path

from .host_commit import GitError, current_branch, git_checked, run_git
from ..texts import server_text

APP_RECORDS = ("adk/chat",)
_BRANCH_PREFIX = "refs/heads/"


def _error(key, **values):
    return GitError(server_text(None, key, **values))


def parse_worktrees(output):
    entries = []
    for index, record in enumerate(item for item in output.split("\0\0") if item.strip("\0")):
        fields = [field for field in record.split("\0") if field]
        if not fields or not fields[0].startswith("worktree "):
            continue
        entry = dict(path=fields[0].removeprefix("worktree "), head=None, branch=None, detached=False,
                     bare=False, locked=False, prunable=False, main=index == 0)
        for field in fields[1:]:
            key, _, value = field.partition(" ")
            if key == "HEAD":
                entry["head"] = value
            elif key == "branch":
                entry["branch"] = value.removeprefix(_BRANCH_PREFIX)
            elif key in ("detached", "bare", "locked", "prunable"):
                entry[key] = True
        entries.append(entry)
    return entries


def registered(root):
    return parse_worktrees(git_checked(root, "worktree", "list", "--porcelain", "-z"))


def worktree_heads(root):
    return {Path(entry["path"]).resolve(): entry["detached"] for entry in registered(root)[1:]}


def common_dir(root):
    return Path(git_checked(root, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()).resolve()


def _same(left, right):
    try:
        return Path(left).resolve() == Path(right).resolve()
    except OSError:
        return False


def _reason(entry, root, excluded):
    path = Path(entry["path"])
    if entry["bare"]:
        return "bare"
    if _same(path, root):
        return "current"
    if any(_same(path, other) for other in excluded):
        return "hub"
    if entry["prunable"] or not path.is_dir():
        return "missing"
    if entry["locked"]:
        return "locked"
    if entry["detached"] or not entry["branch"]:
        return "detached"
    return None


def list_worktrees(root, excluded=()):
    items = []
    for entry in registered(root):
        reason = _reason(entry, root, excluded)
        items.append(dict(path=str(Path(entry["path"])), branch=entry["branch"], commit=entry["head"],
                          main=entry["main"], usable=reason is None, reason=reason))
    return items


def linkable_worktree(root, path, excluded=()):
    for item in list_worktrees(root, excluded):
        if _same(item["path"], path):
            if not item["usable"]:
                raise _error("worktree_not_linkable", path=item["path"],
                             reason=server_text(None, "worktree_reason_" + item["reason"]))
            target = Path(item["path"]).resolve()
            if not _same(common_dir(target), common_dir(root)):
                raise _error("worktree_not_registered", path=path)
            return dict(path=str(target), branch=item["branch"], commit=item["commit"])
    raise _error("worktree_not_registered", path=path)


def local_branches(root):
    output = git_checked(root, "for-each-ref", "--format=%(refname:short)%00%(objectname)%00%(subject)",
                         "--sort=-committerdate", _BRANCH_PREFIX)
    used = {entry["branch"]: str(Path(entry["path"])) for entry in registered(root) if entry["branch"]}
    branches = []
    for line in output.splitlines():
        name, commit, subject = (line.split("\0") + ["", ""])[:3]
        if name:
            branches.append(dict(name=name, commit=commit, subject=subject[:120], checked_out=used.get(name)))
    return dict(current=current_branch(root), branches=branches)


def resolve_commit(root, ref):
    if not isinstance(ref, str) or not ref or ref.startswith("-"):
        raise _error("worktree_commit_missing", ref=str(ref))
    result = run_git(root, "rev-parse", "--verify", "--quiet", "--end-of-options", ref + "^{commit}")
    if result.returncode != 0 or not result.stdout.strip():
        raise _error("worktree_commit_missing", ref=ref)
    return result.stdout.strip()


def branch_commit(root, branch):
    check_branch_name(root, branch)
    return resolve_commit(root, _BRANCH_PREFIX + branch)


def check_branch_name(root, name):
    if not isinstance(name, str) or not name or name.startswith("-") or "\0" in name:
        raise _error("worktree_branch_invalid", name=str(name))
    result = run_git(root, "check-ref-format", "--branch", name)
    if result.returncode != 0 or result.stdout.rstrip("\r\n") != name:
        raise _error("worktree_branch_invalid", name=name)
    return name


def branch_exists(root, name):
    return bool(isinstance(name, str) and name and "\0" not in name and
                run_git(root, "show-ref", "--verify", "--quiet", _BRANCH_PREFIX + name).returncode == 0)


def check_new_branch(root, name):
    check_branch_name(root, name)
    if branch_exists(root, name):
        raise _error("worktree_branch_exists", name=name)
    return name


def _has_link(path):
    for part in (path, *path.parents):
        if part.is_symlink() or (hasattr(part, "is_junction") and part.is_junction()):
            return True
    return False


def check_new_path(root, path):
    if not isinstance(path, str) or not path.strip() or "\0" in path:
        raise _error("worktree_path_invalid", path=str(path))
    target = Path(path)
    if not target.is_absolute():
        raise _error("worktree_path_invalid", path=path)
    target = Path(os.path.abspath(target))
    if target.exists() or target.is_symlink():
        raise _error("worktree_path_exists", path=str(target))
    if _has_link(target.parent) or not target.parent.is_dir():
        raise _error("worktree_path_invalid", path=str(target))
    resolved = target.parent.resolve() / target.name
    for entry in registered(root):
        other = Path(entry["path"]).resolve()
        if resolved == other or other in resolved.parents or resolved in other.parents:
            raise _error("worktree_path_nested", path=str(target))
    inside = run_git(target.parent, "rev-parse", "--show-toplevel")
    if inside.returncode == 0 and inside.stdout.strip():
        raise _error("worktree_path_nested", path=str(target))
    return str(resolved)


def suggest_path(root, branch):
    root = Path(root).resolve()
    stem = root.name + "-" + "".join(char if char.isalnum() or char in "-_." else "-" for char in branch)
    for index in range(1, 100):
        candidate = root.with_name(stem if index == 1 else f"{stem}-{index}")
        if not candidate.exists() and not candidate.is_symlink():
            return str(candidate)
    raise _error("worktree_path_exists", path=str(root.with_name(stem)))


def prepare_creation(root, branch, path):
    branch_problem = path_problem = None
    try:
        check_new_branch(root, branch)
    except GitError as err:
        branch_problem = str(err)
    try:
        if not path and isinstance(branch, str) and branch.strip():
            path = suggest_path(root, branch)
        check_new_path(root, path)
    except GitError as err:
        path_problem = str(err)
    return dict(path=path, branch_problem=branch_problem, path_problem=path_problem)


def create_worktree(root, path, branch, commit):
    commit = resolve_commit(root, commit)
    target = check_new_path(root, path)
    check_new_branch(root, branch)
    git_checked(root, "worktree", "add", "--no-track", "-b", branch, "--", target, commit)
    return dict(path=target, branch=branch, commit=commit)


def _protected(path):
    output = git_checked(path, "status", "--porcelain", "-z", "--ignored", "--untracked-files=all")
    entries = [item[3:] for item in output.split("\0") if len(item) > 3]
    if any(item.startswith(prefix + "/") or item == prefix + "/" for item in entries for prefix in APP_RECORDS):
        return "records"
    if entries:
        return "dirty"
    modules = run_git(path, "submodule", "status", "--recursive")
    if modules.returncode == 0 and modules.stdout.strip():
        return "submodules"
    if (Path(path) / ".gitmodules").exists():
        return "submodules"
    return None


def removal_check(root, path, branch, target_branch):
    entry = next((item for item in registered(root) if _same(item["path"], path)), None)
    if entry is None or entry["main"] or entry["branch"] != branch:
        return dict(status="mismatch", path=str(path))
    if entry["locked"] or entry["prunable"] or not Path(path).is_dir():
        return dict(status="unavailable", path=str(path))
    tip = branch_commit(root, branch)
    target = branch_commit(root, target_branch)
    ancestor = run_git(root, "merge-base", "--is-ancestor", tip, target)
    if ancestor.returncode == 1:
        return dict(status="unmerged", path=str(path), branch=branch, target=target_branch)
    if ancestor.returncode != 0:
        raise _error("git_command_failed", command="merge-base", returncode=ancestor.returncode,
                     detail=(ancestor.stderr or ancestor.stdout).strip())
    protected = _protected(path)
    if protected:
        return dict(status=protected, path=str(path))
    return dict(status="ready", path=str(Path(path).resolve()), branch=branch, commit=tip)


def remove_worktree(root, path, branch, target_branch):
    check = removal_check(root, path, branch, target_branch)
    if check["status"] != "ready":
        return check
    git_checked(root, "worktree", "remove", "--", check["path"])
    return dict(status="removed", path=check["path"], branch=branch)


def reuse_check(root, path, branch, target_branch):
    check = removal_check(root, path, branch, target_branch)
    if check["status"] in ("records", "dirty", "submodules"):
        if git_checked(path, "status", "--porcelain", "-z", "--untracked-files=all"):
            return dict(status="dirty", path=str(path))
        git_dir = Path(git_checked(path, "rev-parse", "--path-format=absolute", "--git-dir").strip())
        if any((git_dir / name).exists() for name in ("MERGE_HEAD", "rebase-merge", "rebase-apply",
                                                     "CHERRY_PICK_HEAD", "REVERT_HEAD")):
            return dict(status="dirty", path=str(path))
        return dict(status="ready", path=str(Path(path).resolve()), branch=branch,
                    commit=branch_commit(root, branch))
    return check


def reuse_worktree(root, path, branch, target_branch, new_branch, commit):
    commit = resolve_commit(root, commit)
    check_new_branch(root, new_branch)
    check = reuse_check(root, path, branch, target_branch)
    if check["status"] != "ready":
        return check
    git_checked(check["path"], "switch", "--quiet", "--no-track", "--no-overwrite-ignore", "-c", new_branch, commit)
    return dict(status="reused", path=check["path"], branch=new_branch, commit=commit, previous_branch=branch)
