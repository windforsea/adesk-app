from __future__ import annotations

from pathlib import Path

from .host_commit import GitError, PUSH_TIMEOUT, current_branch, git_checked, run_git, uncommitted_count
from ..texts import server_text

_IN_PROGRESS = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "REBASE_HEAD", "BISECT_LOG",
                "rebase-merge", "rebase-apply", "sequencer")


def command_error(command, result):
    return GitError(server_text(None, "git_command_failed", command=command, returncode=result.returncode,
                                detail=(result.stderr or result.stdout or "").strip()))


def head(root):
    return git_checked(root, "rev-parse", "HEAD").strip()


def contained(root, commit, target="HEAD"):
    result = run_git(root, "merge-base", "--is-ancestor", commit, target)
    if result.returncode not in (0, 1):
        raise command_error("merge-base", result)
    return result.returncode == 0


def operation_in_progress(root):
    git_dir = Path(git_checked(root, "rev-parse", "--path-format=absolute", "--git-dir").strip())
    return any((git_dir / name).exists() for name in _IN_PROGRESS)


def merge_ready_problem(root):
    if operation_in_progress(root):
        return "in_progress"
    if uncommitted_count(root):
        return "dirty"
    return None


def abort_merge(root):
    if run_git(root, "rev-parse", "--verify", "--quiet", "MERGE_HEAD").returncode != 0:
        return []
    try:
        output = git_checked(root, "diff", "--name-only", "--diff-filter=U", "-z")
    finally:
        aborted = run_git(root, "merge", "--abort")
        if aborted.returncode != 0:
            raise GitError(server_text(None, "worktree_merge_abort_failed", path=str(root),
                                       detail=(aborted.stderr or aborted.stdout).strip()))
    return output.rstrip("\0").split("\0") if output else []


def run_merge(root, commit, *, message=None):
    options = ("-m", message) if message is not None else ()
    try:
        result = run_git(root, "merge", "--no-ff", "--no-edit", "--no-autostash", "--no-overwrite-ignore",
                         "--no-rerere-autoupdate", *options, commit, timeout=PUSH_TIMEOUT)
    except GitError:
        abort_merge(root)
        raise
    if result.returncode == 0:
        return dict(status="merged", commit=head(root))
    files = abort_merge(root)
    if files:
        return dict(status="conflict", files=files)
    raise command_error("merge", result)


def merge_commit(root, commit, *, branch=None, expected_head=None, message=None):
    if branch is not None and current_branch(root) != branch:
        return dict(status="changed", path=str(root))
    if expected_head is not None and head(root) != expected_head:
        return dict(status="changed", path=str(root))
    problem = merge_ready_problem(root)
    if problem:
        return dict(status=problem, path=str(root))
    if contained(root, commit):
        return dict(status="current", commit=head(root))
    return run_merge(root, commit, message=message)
