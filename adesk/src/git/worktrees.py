from __future__ import annotations

import os
from pathlib import Path
import secrets

from .host_commit import COMMIT_TIMEOUT, GitError, current_branch, git_checked, porcelain_entries, run_git
from .merge_ops import contained
from ..fileio import is_link
from ..texts import server_text

APP_RECORDS = ("adk/chat",)
_BRANCH_PREFIX = "refs/heads/"
_TREE_TOKEN = "adesk-tree-token"
_UNKNOWN_OPTION = 129


def git_error(key, **values):
    return GitError(server_text(None, key, **values))


def parse_worktrees(output):
    entries = []
    for index, record in enumerate(item for item in output.split("\0\0") if item.strip("\0")):
        fields = [field for field in record.split("\0") if field]
        if not fields or not fields[0].startswith("worktree "):
            continue
        entry = dict(path=fields[0].removeprefix("worktree "), head=None, branch=None, detached=False,
                     bare=False, locked=False, prunable=False, initializing=False,
                     main=index == 0)
        for field in fields[1:]:
            key, _, value = field.partition(" ")
            if key == "HEAD":
                entry["head"] = value
            elif key == "branch":
                entry["branch"] = value.removeprefix(_BRANCH_PREFIX)
            elif key in ("detached", "bare", "locked", "prunable"):
                entry[key] = True
                if key == "locked":
                    entry["initializing"] = value == "initializing"
        entries.append(entry)
    return entries


def registered(root):
    listing = ("worktree", "list", "--porcelain")
    found = run_git(root, *listing, "-z")
    if found.returncode == _UNKNOWN_OPTION:
        return parse_worktrees(git_checked(root, *listing).replace("\n", "\0"))
    if found.returncode:
        raise git_error("git_command_failed", command="worktree", returncode=found.returncode,
                        detail=(found.stderr or found.stdout or "").strip())
    return parse_worktrees(found.stdout)


def worktree_heads(root):
    return {Path(entry["path"]).resolve(): entry["detached"] and not entry["initializing"]
            for entry in registered(root)[1:]}


def common_dir(root):
    return Path(git_checked(root, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()).resolve()


def _token_path(path):
    return Path(git_checked(path, "rev-parse", "--absolute-git-dir").strip()) / _TREE_TOKEN


def write_tree_token(path):
    token = secrets.token_hex(16)
    try:
        _token_path(path).write_text(token, encoding="utf-8")
    except (GitError, OSError):
        return None
    return token


def read_tree_token(path):
    try:
        return _token_path(path).read_text(encoding="utf-8", errors="replace").strip() or None
    except FileNotFoundError:
        return None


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


def list_worktrees(root, excluded=(), entries=None):
    items = []
    for entry in registered(root) if entries is None else entries:
        reason = _reason(entry, root, excluded)
        items.append(dict(path=str(Path(entry["path"])), branch=entry["branch"], commit=entry["head"],
                          main=entry["main"], usable=reason is None, reason=reason))
    return items


def linkable_worktree(root, path, excluded=()):
    for item in list_worktrees(root, excluded):
        if _same(item["path"], path):
            if not item["usable"]:
                raise git_error("worktree_not_linkable", path=item["path"],
                             reason=server_text(None, "worktree_reason_" + item["reason"]))
            target = Path(item["path"]).resolve()
            if not _same(common_dir(target), common_dir(root)):
                raise git_error("worktree_not_registered", path=path)
            return dict(path=str(target), branch=item["branch"], commit=item["commit"])
    raise git_error("worktree_not_registered", path=path)


def local_branches(root, entries=None):
    output = git_checked(root, "for-each-ref", "--format=%(refname:short)%00%(objectname)%00%(subject)",
                         "--sort=-committerdate", _BRANCH_PREFIX)
    used = {entry["branch"]: str(Path(entry["path"]))
            for entry in (registered(root) if entries is None else entries) if entry["branch"]}
    branches = []
    for line in output.splitlines():
        name, commit, subject = (line.split("\0") + ["", ""])[:3]
        if name:
            branches.append(dict(name=name, commit=commit, subject=subject[:120], checked_out=used.get(name)))
    return dict(current=current_branch(root), branches=branches)


def resolve_commit(root, ref):
    if not isinstance(ref, str) or not ref or ref.startswith("-"):
        raise git_error("worktree_commit_missing", ref=str(ref))
    result = run_git(root, "rev-parse", "--verify", "--quiet", "--end-of-options", ref + "^{commit}")
    if result.returncode != 0 or not result.stdout.strip():
        raise git_error("worktree_commit_missing", ref=ref)
    return result.stdout.strip()


def branch_commit(root, branch):
    check_branch_name(root, branch)
    return resolve_commit(root, _BRANCH_PREFIX + branch)


def check_branch_name(root, name):
    if not isinstance(name, str) or not name or name.startswith("-") or "\0" in name:
        raise git_error("worktree_branch_invalid", name=str(name))
    result = run_git(root, "check-ref-format", "--branch", name)
    if result.returncode != 0 or result.stdout.rstrip("\r\n") != name:
        raise git_error("worktree_branch_invalid", name=name)
    return name


def branch_exists(root, name):
    return bool(isinstance(name, str) and name and "\0" not in name and
                run_git(root, "show-ref", "--verify", "--quiet", _BRANCH_PREFIX + name).returncode == 0)


def check_new_branch(root, name):
    check_branch_name(root, name)
    if branch_exists(root, name):
        raise git_error("worktree_branch_exists", name=name)
    return name


def _has_link(path):
    for part in (path, *path.parents):
        if is_link(part):
            return True
    return False


def check_new_path(root, path):
    if not isinstance(path, str) or not path.strip() or "\0" in path:
        raise git_error("worktree_path_invalid", path=str(path))
    target = Path(path)
    if not target.is_absolute():
        raise git_error("worktree_path_invalid", path=path)
    target = Path(os.path.abspath(target))
    if target.exists() or target.is_symlink():
        raise git_error("worktree_path_exists", path=str(target))
    if _has_link(target.parent) or not target.parent.is_dir():
        raise git_error("worktree_path_invalid", path=str(target))
    resolved = target.parent.resolve() / target.name
    for entry in registered(root):
        other = Path(entry["path"]).resolve()
        if resolved == other or other in resolved.parents or resolved in other.parents:
            raise git_error("worktree_path_nested", path=str(target))
    inside = run_git(target.parent, "rev-parse", "--show-toplevel")
    if inside.returncode == 0 and inside.stdout.strip():
        raise git_error("worktree_path_nested", path=str(target))
    return str(resolved)


def suggest_path(root, branch):
    root = Path(root).resolve()
    stem = root.name + "-" + "".join(char if char.isalnum() or char in "-_." else "-" for char in branch)
    for index in range(1, 100):
        candidate = root.with_name(stem if index == 1 else f"{stem}-{index}")
        if not candidate.exists() and not candidate.is_symlink():
            return str(candidate)
    raise git_error("worktree_path_exists", path=str(root.with_name(stem)))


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
    git_checked(root, "worktree", "add", "--no-track", "-b", branch, "--", target, commit,
                timeout=COMMIT_TIMEOUT)
    return dict(path=target, branch=branch, commit=commit)


def _has_submodules(path):
    base = Path(path)
    if (base / ".gitmodules").exists():
        return True
    modules = run_git(path, "submodule", "status", "--recursive")
    if modules.returncode == 0 and modules.stdout.strip():
        return True
    return False


def _has_nested_repo(path, entries, allow_records):
    base = Path(path)
    for _, name in entries:
        if not name.endswith("/"):
            continue
        if allow_records and any(name.startswith(prefix + "/") for prefix in APP_RECORDS):
            continue
        child = base / name.rstrip("/")
        if not is_link(child) and (child / ".git").exists():
            return True
    return False


def _has_app_records(path, entries):
    base = Path(path)
    for prefix in APP_RECORDS:
        target = base / prefix
        if target.exists() or is_link(target):
            return True
    return any(item.startswith(prefix + "/") or item in (prefix, prefix + "/")
               for _, item in entries for prefix in APP_RECORDS)


def _protected(path, *, allow_unclean=False, allow_records=False):
    if _has_submodules(path):
        return "submodules", []
    entries = porcelain_entries(git_checked(
        path, "status", "--porcelain=v1", "-z", "--ignored", "--untracked-files=all"))
    if _has_nested_repo(path, entries, allow_records):
        return "submodules", entries
    if not allow_records and _has_app_records(path, entries):
        return "records", entries
    if entries and not allow_unclean:
        return "dirty", entries
    return None, entries


def _is_ancestor(root, tip, target_branch):
    if not isinstance(target_branch, str) or not target_branch or "\0" in target_branch:
        return False
    result = run_git(root, "show-ref", "--verify", "--hash", _BRANCH_PREFIX + target_branch)
    target = result.stdout.strip()
    if result.returncode != 0 or not target:
        return False
    if target_branch.startswith("-") or target_branch == "HEAD":
        check_branch_name(root, target_branch)
    return contained(root, tip, target)


def _registered_check(root, path, branch):
    entry = next((item for item in registered(root) if _same(item["path"], path)), None)
    if entry is None or entry["main"] or entry["branch"] != branch:
        return dict(status="mismatch", path=str(path))
    target = Path(path)
    if entry["locked"] or entry["prunable"] or not target.is_dir() or is_link(target):
        return dict(status="unavailable", path=str(path))
    try:
        if not _same(common_dir(target), common_dir(root)):
            return dict(status="mismatch", path=str(path))
    except GitError:
        return dict(status="unavailable", path=str(path))
    return None


def removal_check(root, path, branch, target_branch, *, allow_unclean=False, allow_records=False):
    problem = _registered_check(root, path, branch)
    if problem:
        return problem
    tip = branch_commit(root, branch)
    if allow_unclean:
        protected, entries = _protected(path, allow_unclean=True, allow_records=allow_records)
        if protected:
            return dict(status=protected, path=str(path))
        merged = _is_ancestor(root, tip, target_branch)
        return dict(status="ready", path=str(Path(path).resolve()), branch=branch, commit=tip, merged=merged,
                    entries=entries)
    if not _is_ancestor(root, tip, target_branch):
        return dict(status="unmerged", path=str(path), branch=branch, target=target_branch)
    protected, _ = _protected(path)
    if protected:
        return dict(status=protected, path=str(path))
    return dict(status="ready", path=str(Path(path).resolve()), branch=branch, commit=tip, merged=True)


def remove_worktree(root, path, branch, target_branch, *, allow_unclean=False):
    check = removal_check(root, path, branch, target_branch, allow_unclean=allow_unclean, allow_records=False)
    if check["status"] != "ready":
        return check
    args = ("worktree", "remove", "--force", "--", check["path"]) if allow_unclean else (
        "worktree", "remove", "--", check["path"])
    failure = None
    try:
        git_checked(root, *args, timeout=COMMIT_TIMEOUT)
    except GitError as err:
        failure = err
    still_exists = Path(check["path"]).exists() or is_link(Path(check["path"]))
    still_registered = any(_same(item["path"], check["path"]) for item in registered(root))
    if not still_registered:
        return dict(status="partial" if still_exists else "removed", path=check["path"], branch=branch)
    if failure is not None:
        raise failure
    return dict(status="unavailable", path=check["path"])


def is_leftover(root, path):
    target = Path(path)
    if is_link(target) or not target.is_dir():
        return False
    if any(_same(item["path"], target) for item in registered(root)):
        return False
    marker = target / ".git"
    if not marker.exists():
        return True
    if not marker.is_file():
        return False
    try:
        text = marker.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return False
    return text.startswith("gitdir:") and not (target / text.removeprefix("gitdir:").strip()).exists()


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
