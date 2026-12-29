from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from .host_commit import (AUTH_ERROR_MARKERS, COMMIT_TIMEOUT, GitError, PUSH_TIMEOUT, current_branch, git_checked,
                          run_git, uncommitted_count)
from .merge_ops import command_error, merge_commit, merge_ready_problem
from .worktrees import git_error, registered, worktree_heads
from ..texts import server_text


CLONE_TIMEOUT = 600.0
_BASE_PREFIX = "refs/heads/"
_AUTH_ERRORS = AUTH_ERROR_MARKERS + ("permission denied (publickey",)


def _remote_output(root, *args, **options):
    try:
        return git_checked(root, *args, **options)
    except GitError as err:
        if any(marker in str(err).lower() for marker in _AUTH_ERRORS):
            raise git_error("hub_clone_auth_failed") from None
        if args[0] == "clone":
            raise git_error("hub_clone_failed", path=args[-1]) from None
        raise


def _local_ref(branch):
    if not isinstance(branch, str) or not branch or branch.startswith("-"):
        raise git_error("hub_branch_invalid")
    return _BASE_PREFIX + branch


def _checked_ref(root, branch):
    ref = _local_ref(branch)
    if run_git(root, "check-ref-format", ref).returncode != 0:
        raise git_error("hub_branch_invalid")
    return ref


def _remote_ref(remote, branch):
    return f"refs/remotes/{remote}/{branch}"


def _fetch_base(root, remote, base):
    source = _checked_ref(root, base)
    target = _remote_ref(remote, base)
    _remote_output(root, "fetch", "--quiet", "--", remote, f"+{source}:{target}", timeout=PUSH_TIMEOUT)
    return target


def _required_branch(root):
    branch = current_branch(root)
    if branch is None:
        raise git_error("hub_branch_invalid")
    return branch


def _has_ref(root, ref):
    return ref in git_checked(root, "for-each-ref", "--format=%(refname)", ref).splitlines()


def remote_name(root):
    remotes = git_checked(root, "remote").splitlines()
    ref = run_git(root, "symbolic-ref", "--quiet", "HEAD")
    if ref.returncode == 0:
        upstream_remote = git_checked(root, "for-each-ref", "--format=%(upstream:remotename)",
                                      ref.stdout.rstrip("\r\n")).rstrip("\r\n")
        if upstream_remote in remotes:
            return upstream_remote
    if "origin" in remotes:
        return "origin"
    if len(remotes) == 1:
        return remotes[0]
    raise git_error("hub_remote_missing")


def base_branch(root, remote):
    output = _remote_output(root, "ls-remote", "--symref", "--", remote, "HEAD")
    for line in output.splitlines():
        ref, _, name = line.partition("\t")
        prefix = "ref: " + _BASE_PREFIX
        if name == "HEAD" and ref.startswith(prefix):
            return ref[len(prefix):]
    raise git_error("hub_base_missing")


def root_commit(root):
    return git_checked(root, "rev-list", "--max-parents=0", "HEAD").splitlines()[0]


def remote_url(root, remote):
    url = git_checked(root, "remote", "get-url", "--", remote).rstrip("\r\n")
    if url.lower().startswith(("http://", "https://")):
        parts = urlsplit(url)
        return urlunsplit(parts._replace(netloc=parts.netloc.rsplit("@", 1)[-1]))
    return url


def _new_branch_ref(root, name):
    local_ref = _local_ref(name)
    result = run_git(root, "check-ref-format", "--branch", name)
    if result.returncode != 0 or result.stdout.rstrip("\r\n") != name:
        raise git_error("hub_branch_invalid")
    return local_ref


def _reject_remote_branch(root, remote, local_ref):
    output = _remote_output(root, "ls-remote", "--heads", "--", remote, local_ref)
    if any(line.endswith("\t" + local_ref) for line in output.splitlines()):
        raise git_error("hub_branch_exists")


def ensure_personal_branch(root, base, name):
    current = _required_branch(root)
    if current != base:
        return current
    local_ref = _new_branch_ref(root, name)
    if _has_ref(root, local_ref):
        raise git_error("hub_branch_exists")
    _reject_remote_branch(root, remote_name(root), local_ref)
    git_checked(root, "switch", "-c", name)
    return name


def check_clone_branch(parent, url, name):
    _reject_remote_branch(parent, url, _new_branch_ref(parent, name))


def clone_address(root):
    if not (Path(root) / ".git").is_dir():
        return None
    try:
        return remote_url(root, remote_name(root))
    except GitError:
        return None


def clone(url, target, base):
    target = Path(target).absolute()
    if (target.is_symlink() or target.is_junction()
            or (target.exists() and (not target.is_dir() or any(target.iterdir())))):
        raise git_error("hub_clone_target_occupied", path=target)
    _remote_output(target.parent, "clone", "--branch", base, "--", url, str(target), timeout=CLONE_TIMEOUT)
    return target


def worktree_path(root, base):
    root = Path(root).resolve()
    stem = root.name + "-" + base.replace("/", "-")
    worktrees = worktree_heads(root)
    for index in range(1, 10):
        path = root.with_name(stem if index == 1 else f"{stem}-{index}")
        if path.is_symlink() or path.is_junction():
            continue
        if path.is_dir() and worktrees.get(path):
            return path
        if path not in worktrees and not path.exists():
            return path
    raise git_error("hub_worktree_path_occupied", path=root.with_name(stem))


def is_unfinished_worktree(root, path):
    path = Path(path).resolve()
    return any(entry["initializing"] and Path(entry["path"]).resolve() == path for entry in registered(root)[1:])


def _worktree(root, path):
    path = Path(path).absolute()
    resolved = path.resolve()
    if (not path.is_dir() or path.is_symlink() or path.is_junction()
            or resolved == Path(root).resolve() or not worktree_heads(root).get(resolved)):
        raise git_error("hub_worktree_missing")
    return resolved


def add_worktree(root, path, remote, base):
    path = Path(path).absolute()
    if path.exists():
        return _worktree(root, path)
    ref = _fetch_base(root, remote, base)
    fresh = not (path.exists() or path.is_symlink() or path.resolve() in worktree_heads(root))
    try:
        git_checked(root, "worktree", "add", "--detach", "--", str(path), ref, timeout=CLONE_TIMEOUT)
    except GitError:
        if fresh:
            _discard_worktree(root, path)
        raise
    return path


def _discard_worktree(root, path):
    try:
        if path.resolve() in worktree_heads(root):
            git_checked(root, "worktree", "remove", "--force", "--force", "--", str(path), timeout=COMMIT_TIMEOUT)
    except GitError:
        pass


def refresh_worktree(root, path, remote, base):
    ref = _fetch_base(root, remote, base)
    path = _worktree(root, path)
    if git_checked(path, "status", "--porcelain"):
        return dict(status="dirty", path=str(path))
    git_checked(path, "switch", "--detach", "--no-overwrite-ignore", ref)
    return dict(status="updated", path=str(path))


def remove_worktree(root, path):
    path = _worktree(root, path)
    if git_checked(path, "status", "--porcelain", "--ignored"):
        return dict(status="dirty", path=str(path))
    git_checked(root, "worktree", "remove", "--", str(path), timeout=COMMIT_TIMEOUT)
    return dict(status="removed", path=str(path))


def _base_counts(root, remote, base):
    counts = git_checked(root, "rev-list", "--left-right", "--count", f"{_remote_ref(remote, base)}...HEAD", "--")
    behind, ahead = map(int, counts.split())
    return behind, ahead


def base_behind(root, remote, base):
    _required_branch(root)
    return _base_counts(root, remote, base)[0]


def branch_status(root, remote, base):
    branch = _required_branch(root)
    personal_ref = _remote_ref(remote, branch)
    last = git_checked(root, "log", "-1", "--format=%h%x00%s", "HEAD", "--")
    head, _, subject = last.rstrip("\r\n").partition("\0")
    behind, ahead = _base_counts(root, remote, base)
    pushed = _has_ref(root, personal_ref)
    unpushed = int(git_checked(root, "rev-list", "--count", "HEAD", "--not",
                               personal_ref if pushed else f"--remotes={remote}", "--"))
    return dict(branch=branch, head=head, subject=subject[:120], ahead=ahead, behind=behind, pushed=pushed,
                dirty=uncommitted_count(root), unpushed=unpushed, at=datetime.now(timezone.utc).isoformat())


def has_own_changes(root, remote, base):
    base_ref = _remote_ref(remote, base)
    result = run_git(root, "diff", "--quiet", "--no-ext-diff", "--no-renames", f"{base_ref}...HEAD", "--")
    if result.returncode not in (0, 1):
        raise command_error("diff", result)
    return result.returncode == 1


def _check_merge_ready(root, base, settings):
    if _required_branch(root) == base:
        raise GitError(server_text(settings, "hub_merge_on_base"))
    if merge_ready_problem(root):
        raise GitError(server_text(settings, "hub_merge_dirty"))


def merge_base(root, remote, base, *, settings=None):
    _check_merge_ready(root, base, settings)
    ref = _fetch_base(root, remote, base)
    if _required_branch(root) == base:
        raise GitError(server_text(settings, "hub_merge_on_base"))
    result = merge_commit(root, ref)
    if result["status"] in ("dirty", "in_progress"):
        raise GitError(server_text(settings, "hub_merge_dirty"))
    return result


def push_base(root, remote, base, *, settings=None):
    _check_merge_ready(root, base, settings)
    ref = _checked_ref(root, base)
    commit = git_checked(root, "rev-parse", "HEAD").strip()
    result = run_git(root, "push", "--porcelain", "--no-follow-tags", "--recurse-submodules=no",
                     "--", remote, f"HEAD:{ref}", timeout=PUSH_TIMEOUT, extra_env={"LC_ALL": "C"})
    if result.returncode == 0:
        return dict(status="pushed", commit=commit)
    for line in result.stdout.splitlines():
        flag, _, fields = line.partition("\t")
        _, _, summary = fields.partition("\t")
        if flag == "!" and summary in ("[rejected] (non-fast-forward)", "[rejected] (fetch first)"):
            return dict(status="rejected")
    if any(marker in result.stderr.lower() for marker in _AUTH_ERRORS):
        raise git_error("hub_clone_auth_failed")
    raise command_error("push", result)


def branch_detail(root, remote, base, branch):
    source = _checked_ref(root, branch)
    base_source = _checked_ref(root, base)
    base_ref = _remote_ref(remote, base)
    branch_ref = _remote_ref(remote, branch)
    output = _remote_output(root, "ls-remote", "--heads", "--", remote, source)
    pushed = any(line.endswith("\t" + source) for line in output.splitlines())
    refspecs = [f"+{base_source}:{base_ref}"]
    if pushed and branch != base:
        refspecs.append(f"+{source}:{branch_ref}")
    _remote_output(root, "fetch", "--quiet", "--", remote, *refspecs, timeout=PUSH_TIMEOUT)
    if not pushed:
        return dict(status="unpushed")
    commits = git_checked(root, "log", "--max-count=50", "--format=%h%x00%s", f"{base_ref}..{branch_ref}", "--")
    changes = git_checked(root, "diff", "--no-renames", "--name-status", "-z", f"{base_ref}...{branch_ref}", "--")
    fields = changes.split("\0")
    return dict(
        status="ok",
        commits=[dict(hash=short, subject=subject) for short, _, subject in
                 (line.partition("\0") for line in commits.split("\n") if line)],
        files=[dict(status=status, path=path) for status, path in zip(fields[0:400:2], fields[1:400:2])],
    )
