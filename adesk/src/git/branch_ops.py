from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from .host_commit import GitError, PUSH_TIMEOUT, current_branch, git_checked, run_git, uncommitted_count
from ..texts import server_text


_BASE_PREFIX = "refs/heads/"
_AUTH_ERRORS = (
    "authentication failed", "could not read username", "could not read password",
    "permission denied (publickey", "terminal prompts disabled", "http 401", "error: 401",
    "http 403", "error: 403",
)


def _error(key, **values):
    return GitError(server_text(None, key, **values))


def _remote_output(root, *args, **options):
    try:
        return git_checked(root, *args, **options)
    except GitError as err:
        if any(marker in str(err).lower() for marker in _AUTH_ERRORS):
            raise _error("hub_clone_auth_failed") from None
        if args[0] == "clone":
            raise _error("hub_clone_failed", path=args[-1]) from None
        raise


def _local_ref(branch):
    if not isinstance(branch, str) or not branch or branch.startswith("-"):
        raise _error("hub_branch_invalid")
    return _BASE_PREFIX + branch


def _checked_ref(root, branch):
    ref = _local_ref(branch)
    if run_git(root, "check-ref-format", ref).returncode != 0:
        raise _error("hub_branch_invalid")
    return ref


def _remote_ref(remote, branch):
    return f"refs/remotes/{remote}/{branch}"


def _fetch_base(root, remote, base):
    source = _checked_ref(root, base)
    target = _remote_ref(remote, base)
    _remote_output(root, "fetch", "--quiet", "--", remote, f"+{source}:{target}")
    return target


def _required_branch(root):
    branch = current_branch(root)
    if branch is None:
        raise _error("hub_branch_invalid")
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
    raise _error("hub_remote_missing")


def base_branch(root, remote):
    output = _remote_output(root, "ls-remote", "--symref", "--", remote, "HEAD")
    for line in output.splitlines():
        ref, _, name = line.partition("\t")
        prefix = "ref: " + _BASE_PREFIX
        if name == "HEAD" and ref.startswith(prefix):
            return ref[len(prefix):]
    raise _error("hub_base_missing")


def root_commit(root):
    return git_checked(root, "rev-list", "--max-parents=0", "HEAD").splitlines()[0]


def remote_url(root, remote):
    url = git_checked(root, "remote", "get-url", "--", remote).rstrip("\r\n")
    if url.lower().startswith(("http://", "https://")):
        parts = urlsplit(url)
        return urlunsplit(parts._replace(netloc=parts.netloc.rsplit("@", 1)[-1]))
    return url


def ensure_personal_branch(root, base, name):
    current = _required_branch(root)
    if current != base:
        return current
    local_ref = _local_ref(name)
    result = run_git(root, "check-ref-format", "--branch", name)
    if result.returncode != 0 or result.stdout.rstrip("\r\n") != name:
        raise _error("hub_branch_invalid")
    if _has_ref(root, local_ref):
        raise _error("hub_branch_exists")
    remote = remote_name(root)
    output = _remote_output(root, "ls-remote", "--heads", "--", remote, local_ref)
    if any(line.endswith("\t" + local_ref) for line in output.splitlines()):
        raise _error("hub_branch_exists")
    git_checked(root, "switch", "-c", name)
    return name


def clone(url, target, base):
    target = Path(target).absolute()
    if (target.is_symlink() or target.is_junction()
            or (target.exists() and (not target.is_dir() or any(target.iterdir())))):
        raise _error("hub_clone_target_occupied", path=target)
    _remote_output(target.parent, "clone", "--branch", base, "--", url, str(target), timeout=600)
    return target


def _worktree_heads(root):
    output = git_checked(root, "worktree", "list", "--porcelain", "-z")
    return {
        Path(fields[0].removeprefix("worktree ")).resolve(): "detached" in fields
        for record in output.split("\0\0")[1:]
        if (fields := record.split("\0"))[0].startswith("worktree ")
    }


def worktree_path(root, base):
    root = Path(root).resolve()
    stem = root.name + "-" + base.replace("/", "-")
    worktrees = _worktree_heads(root)
    for index in range(1, 10):
        path = root.with_name(stem if index == 1 else f"{stem}-{index}")
        if path.is_symlink() or path.is_junction():
            continue
        if path.is_dir() and worktrees.get(path):
            return path
        if path not in worktrees and not path.exists():
            return path
    raise _error("hub_worktree_path_occupied", path=root.with_name(stem))


def _worktree(root, path):
    path = Path(path).absolute()
    resolved = path.resolve()
    if (not path.is_dir() or path.is_symlink() or path.is_junction()
            or resolved == Path(root).resolve() or not _worktree_heads(root).get(resolved)):
        raise _error("hub_worktree_missing")
    return resolved


def add_worktree(root, path, remote, base):
    path = Path(path).absolute()
    if path.exists():
        return _worktree(root, path)
    ref = _fetch_base(root, remote, base)
    git_checked(root, "worktree", "add", "--detach", "--", str(path), ref)
    return path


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
    git_checked(root, "worktree", "remove", "--", str(path))
    return dict(status="removed", path=str(path))


def branch_status(root, remote, base):
    branch = _required_branch(root)
    base_ref = _remote_ref(remote, base)
    personal_ref = _remote_ref(remote, branch)
    last = git_checked(root, "log", "-1", "--format=%h%x00%s", "HEAD", "--")
    head, _, subject = last.rstrip("\r\n").partition("\0")
    counts = git_checked(root, "rev-list", "--left-right", "--count", f"{base_ref}...HEAD", "--")
    behind, ahead = map(int, counts.split())
    pushed = _has_ref(root, personal_ref)
    unpushed = int(git_checked(root, "rev-list", "--count", "HEAD", "--not",
                               personal_ref if pushed else f"--remotes={remote}", "--"))
    return dict(branch=branch, head=head, subject=subject[:120], ahead=ahead, behind=behind, pushed=pushed,
                dirty=uncommitted_count(root), unpushed=unpushed, at=datetime.now(timezone.utc).isoformat())


def has_own_changes(root, remote, base):
    base_ref = _remote_ref(remote, base)
    result = run_git(root, "diff", "--quiet", "--no-ext-diff", "--no-renames", f"{base_ref}...HEAD", "--")
    if result.returncode not in (0, 1):
        raise _command_error("diff", result)
    return result.returncode == 1


def _check_merge_ready(root, base, settings):
    if _required_branch(root) == base:
        raise GitError(server_text(settings, "hub_merge_on_base"))
    if uncommitted_count(root) or run_git(root, "rev-parse", "--verify", "--quiet", "MERGE_HEAD").returncode == 0:
        raise GitError(server_text(settings, "hub_merge_dirty"))


def merge_base(root, remote, base, *, settings=None):
    _check_merge_ready(root, base, settings)
    ref = _fetch_base(root, remote, base)
    ancestor = run_git(root, "merge-base", "--is-ancestor", ref, "HEAD")
    if ancestor.returncode == 0:
        return dict(status="current", commit=git_checked(root, "rev-parse", "HEAD").strip())
    if ancestor.returncode != 1:
        raise _command_error("merge-base", ancestor)
    _check_merge_ready(root, base, settings)
    try:
        result = run_git(root, "merge", "--no-ff", "--no-edit", "--no-autostash", "--no-overwrite-ignore",
                         "--no-rerere-autoupdate", ref, timeout=PUSH_TIMEOUT)
    except GitError:
        _abort_merge(root)
        raise
    if result.returncode == 0:
        return dict(status="merged", commit=git_checked(root, "rev-parse", "HEAD").strip())
    files = _abort_merge(root)
    if files:
        return dict(status="conflict", files=files)
    raise _command_error("merge", result)


def _abort_merge(root):
    if run_git(root, "rev-parse", "--verify", "--quiet", "MERGE_HEAD").returncode == 0:
        try:
            output = git_checked(root, "diff", "--name-only", "--diff-filter=U", "-z")
        finally:
            git_checked(root, "merge", "--abort")
        return output.rstrip("\0").split("\0") if output else []
    return []


def _command_error(command, result):
    return _error("git_command_failed", command=command, returncode=result.returncode,
                  detail=(result.stderr or result.stdout).strip())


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
        raise _error("hub_clone_auth_failed")
    raise _command_error("push", result)


def branch_detail(root, remote, base, branch):
    source = _checked_ref(root, branch)
    base_ref = _fetch_base(root, remote, base)
    branch_ref = _remote_ref(remote, branch)
    output = _remote_output(root, "ls-remote", "--heads", "--", remote, source)
    if not any(line.endswith("\t" + source) for line in output.splitlines()):
        return dict(status="unpushed")
    if branch != base:
        _remote_output(root, "fetch", "--quiet", "--", remote, f"+{source}:{branch_ref}")
    commits = git_checked(root, "log", "--max-count=50", "--format=%h%x00%s", f"{base_ref}..{branch_ref}", "--")
    changes = git_checked(root, "diff", "--no-renames", "--name-status", "-z", f"{base_ref}...{branch_ref}", "--")
    fields = changes.split("\0")
    return dict(
        status="ok",
        commits=[dict(hash=short, subject=subject) for short, _, subject in
                 (line.partition("\0") for line in commits.split("\n") if line)],
        files=[dict(status=status, path=path) for status, path in zip(fields[0:400:2], fields[1:400:2])],
    )
