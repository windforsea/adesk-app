# -*- coding: utf-8 -*-
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
from fnmatch import fnmatchcase
import os
import re
import subprocess
import sys
from pathlib import Path

from ..texts import server_text

GIT_TIMEOUT = 30.0
COMMIT_TIMEOUT = 120.0
PUSH_TIMEOUT = 120.0
PUSH_LIST_LIMIT = 50
FIXED_PROTECTED = (".git/", ".env*", "*.pem", "*.key", "*.p12", "adk/chat/")
_MESSAGE_TITLE = re.compile(r"^[a-z]+(\([^)\s]+\))?!?: \S")


class GitError(RuntimeError):
    pass


def run_git(root, *args, input_text=None, timeout=GIT_TIMEOUT, binary=False, extra_env=None):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never", GIT_LITERAL_PATHSPECS="1",
               GIT_OPTIONAL_LOCKS="0", **(extra_env or {}))
    decode = {} if binary else dict(text=True, encoding="utf-8", errors="replace")
    try:
        return subprocess.run(
            ["git", *args], cwd=str(root), input=input_text, capture_output=True,
            timeout=timeout, env=env, shell=False,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0, **decode,
        )
    except subprocess.TimeoutExpired as err:
        raise GitError(server_text(None, "git_command_timeout", command=args[0], seconds=int(timeout))) from err
    except OSError as err:
        raise GitError(server_text(None, "git_unavailable", err=err)) from err


def git_checked(root, *args, **kwargs):
    res = run_git(root, *args, **kwargs)
    if res.returncode != 0:
        detail = (res.stderr or res.stdout or "").strip()
        raise GitError(server_text(None, "git_command_failed", command=args[0], returncode=res.returncode, detail=detail))
    return res.stdout


def run_parallel(*calls):
    with ThreadPoolExecutor(max_workers=len(calls)) as pool:
        futures = [pool.submit(call) for call in calls]
    return [future.result() for future in futures]


def file_hash(path: Path):
    if path.is_dir():
        return "dir"
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except FileNotFoundError:
        return None


def is_repo_root(root) -> bool:
    try:
        res = run_git(root, "rev-parse", "--show-toplevel")
    except GitError:
        return False
    top = res.stdout.strip()
    return res.returncode == 0 and bool(top) and Path(top).resolve() == Path(root).resolve()


def project_git_status(root):
    status = dict(installed=True, repository=False, tracked=False, error=None)
    try:
        git_checked(root, "--version")
        result = run_git(root, "rev-parse", "--show-toplevel")
        if result.returncode == 0 and result.stdout.strip():
            status.update(repository=True, tracked=Path(result.stdout.strip()).resolve() == Path(root).resolve())
            status["branch"] = _branch_or_none(root)
        elif "not a git repository" not in result.stderr:
            status["error"] = (result.stderr or result.stdout).strip() or server_text(None, "git_status_failed")
    except GitError as err:
        if isinstance(err.__cause__, FileNotFoundError) and Path(root).is_dir():
            status["installed"] = False
        else:
            status["error"] = str(err)
    return status


def init_project(root):
    status = project_git_status(root)
    if not status["installed"]:
        raise GitError(server_text(None, "git_init_needs_git"))
    if status["error"]:
        raise GitError(status["error"])
    if not status["repository"]:
        git_checked(root, "init")
    return project_git_status(root)


def read_head(root):
    if not is_repo_root(root):
        return None
    return _read_repo_head(root)


def _read_repo_head(root):
    result = run_git(root, "rev-parse", "--verify", "--quiet", "HEAD")
    if result.returncode == 1:
        return None
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise GitError(server_text(None, "git_revision_failed", returncode=result.returncode, detail=detail))
    return result.stdout.strip() or None


def _status(root):
    out = git_checked(root, "--no-optional-locks", "status", "--porcelain=v2", "--branch", "-z",
                   "--untracked-files=all", "--no-renames")
    head = branch = None
    entries = []
    for entry in out.split("\0"):
        kind, _, rest = entry.partition(" ")
        if kind == "#":
            name, _, value = rest.partition(" ")
            if name == "branch.oid" and value != "(initial)":
                head = value
            elif name == "branch.head" and value != "(detached)":
                branch = value
        elif kind == "?":
            entries.append(("??", rest))
        elif kind in ("1", "u"):
            fields = rest.split(" ", 7 if kind == "1" else 9)
            entries.append((fields[0].replace(".", " "), fields[-1]))
    return head, branch, entries


def snapshot(root, *, scope=None):
    root = Path(root).resolve()
    if not is_repo_root(root):
        return None
    head, branch, entries = _status(root)
    changes = {path: [status, file_hash(root / path)] for status, path in entries
               if not protected_path(root, path) and not excluded_path(root, path, scope)}
    result = {"head": head, "branch": branch, "changes": changes}
    if scope is not None:
        result["scope"] = scope
    return result


def excluded_path(root, path, scope=None):
    if scope is None:
        return False
    from ..storage.records import collection_path
    from ..plan.files import other_plan_path
    return (collection_path(scope["data_root"], Path(root) / path)
            or other_plan_path(root, path, scope))


def scoped_snapshot(root, snap, scope):
    if snap is None:
        return None
    return dict(snap, scope=scope,
                changes={p: value for p, value in snap["changes"].items() if not excluded_path(root, p, scope)})


def is_protected(path):
    parts = path.replace("\\", "/").casefold().split("/")
    ancestors = ["/".join(parts[:i]) for i in range(1, len(parts) + 1)]
    return any(fnmatchcase(value, pattern.rstrip("/"))
               for pattern in FIXED_PROTECTED
               for value in (ancestors if "/" in pattern.rstrip("/") else parts))


def protected_path(root, path):
    root = Path(root).resolve()
    target = (root / path).resolve()
    return (not target.is_relative_to(root) or is_protected(path)
            or is_protected(target.relative_to(root).as_posix()))


def changed_files(before, after):
    return sorted(path for path in before["changes"].keys() | after["changes"].keys()
                  if before["changes"].get(path) != after["changes"].get(path))


def planned_files(proposal):
    from ..plan.document import load
    document = load(proposal) if proposal.get("plan_path") else {}
    return list(dict.fromkeys(path for step in document.get("steps", []) for path in step.get("files", [])))


def existing_changes(snap):
    if snap is None:
        return None
    return [dict(path=path, status=status, hash=digest)
            for path, (status, digest) in sorted(snap["changes"].items()) if not is_protected(path)]


def resume_diff(root, paths, before=None):
    if not paths:
        return "변경 없음"
    if before is not None:
        return git_checked(root, "diff", "--cached", "--no-color", "--no-ext-diff", "--no-textconv",
                        "--no-renames", "--", *paths)[:65536] or "변경 없음"
    parts = []
    for relative in paths:
        path = Path(root) / relative
        if not path.resolve().is_relative_to(Path(root).resolve()):
            continue
        content = ""
        if path.is_file():
            with path.open("r", encoding="utf-8", errors="replace") as stream:
                content = stream.read(65536)
        if path.is_file():
            parts.append(f"현재 파일: {relative}\n" + content)
        else:
            parts.append(f"삭제된 파일: {relative}")
    value = "\n".join(parts)
    return value[:65536] + ("\n[변경 내용 65,536자 이후 생략: 파일을 직접 확인하세요.]" if len(value) > 65536 else "")


def head_change_warning(root, old_head, new_head) -> str:
    fallback = server_text(None, "git_head_changed")
    if not new_head:
        return fallback
    revision = f"{old_head}..{new_head}" if old_head else new_head
    try:
        count = int(git_checked(root, "rev-list", "--count", revision).strip())
        entries = git_checked(root, "log", "--format=%h %s", "-10", revision).strip().splitlines()
        disconnected = False
        if old_head:
            ancestor = run_git(root, "merge-base", "--is-ancestor", old_head, new_head)
            if ancestor.returncode not in (0, 1):
                return fallback
            disconnected = ancestor.returncode == 1
    except (GitError, ValueError):
        return fallback
    warning = server_text(None, "git_head_changed_details") + "; ".join(entries) if entries else fallback
    if count > 10:
        warning += server_text(None, "git_head_changed_more", remaining=count - 10)
    if disconnected:
        warning += server_text(None, "git_head_unrelated")
    return warning


def validate_message(message) -> str:
    if not isinstance(message, str) or not message.strip():
        raise ValueError(server_text(None, "git_commit_message_missing"))
    message = message.strip()
    if not _MESSAGE_TITLE.match(message.splitlines()[0]):
        raise ValueError(server_text(None, "git_commit_message_shape"))
    return message


def commit_paths(root, paths, message):
    git_checked(root, "add", "-A", "--", *paths)
    git_checked(root, "commit", "--only", "-F", "-", "--", *paths, input_text=message + "\n", timeout=COMMIT_TIMEOUT)
    return git_checked(root, "rev-parse", "HEAD").strip()


def commit(root, message):
    git_checked(root, "commit", "-F", "-", input_text=validate_message(message) + "\n", timeout=COMMIT_TIMEOUT)
    return git_checked(root, "rev-parse", "HEAD").strip()


def managed_path(root, path, plan_path, scope):
    return ((Path(root) / path).resolve() == (Path(root) / plan_path).resolve() or protected_path(root, path)
            or excluded_path(root, path, scope))


def restore_head(root, paths, plan_path, scope):
    root = Path(root).resolve()
    if not is_repo_root(root):
        raise GitError(server_text(None, "git_restore_requires_repo"))
    targets = [p for p in dict.fromkeys(paths) if not managed_path(root, p, plan_path, scope)]
    if not targets:
        return []
    tracked = set()
    if _read_repo_head(root) is not None:
        listed = git_checked(root, "ls-tree", "-r", "-z", "--name-only", "HEAD", "--", *targets)
        tracked.update(filter(None, listed.split("\0")))
    known = [p for p in targets if p in tracked]
    if known:
        git_checked(root, "restore", "--source=HEAD", "--staged", "--worktree", "--", *known)
    for relative in targets:
        if relative in tracked:
            continue
        git_checked(root, "rm", "--cached", "-f", "-q", "--ignore-unmatch", "--", relative)
        path = root / relative
        if path.is_file() or path.is_symlink():
            path.unlink()
    return targets


def _commits(root, *range_args):
    log = git_checked(root, "log", f"--max-count={PUSH_LIST_LIMIT}", "--format=%h%x00%s", *range_args)
    return [dict(hash=h, subject=s) for h, _, s in (line.partition("\0") for line in log.splitlines()) if h]


def _count(root, *range_args):
    return int(git_checked(root, "rev-list", "--count", *range_args).strip() or 0)


def uncommitted_count(root):
    out = git_checked(root, "--no-optional-locks", "status", "--porcelain=v1", "-z",
                   "--untracked-files=all", "--renames")
    entries = iter(out.split("\0"))
    count = 0
    for entry in entries:
        if not entry:
            continue
        count += 1
        if "R" in entry[:2] or "C" in entry[:2]:
            next(entries, None)
    return count


def push_status(root):
    branch = _branch_or_none(root) if is_repo_root(root) else None
    return _push_status(root, branch)


def _push_status(root, branch):
    if branch is None:
        return None
    has_head = _read_repo_head(root) is not None
    upstream = run_git(root, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    if upstream.returncode == 0 and upstream.stdout.strip():
        remote = run_git(root, "config", f"branch.{branch}.remote").stdout.strip()
        pull_range = "HEAD..@{u}" if has_head else "@{u}"
        status = dict(branch=branch, upstream=upstream.stdout.strip(), remote=remote, new_branch=False,
                    ahead=_count(root, "@{u}..HEAD") if has_head else 0,
                    behind=_count(root, pull_range),
                    commits=_commits(root, "@{u}..HEAD") if has_head else [],
                    uncommitted_count=uncommitted_count(root))
        if status["behind"] > 0:
            status["pull_commits"] = _commits(root, pull_range)
        return status
    remotes = git_checked(root, "remote").split()
    remote = "origin" if "origin" in remotes else (remotes[0] if len(remotes) == 1 else None)
    if remote is None:
        return None
    return dict(branch=branch, upstream=f"{remote}/{branch}", remote=remote, new_branch=True,
                ahead=_count(root, "HEAD", "--not", "--remotes") if has_head else 0, behind=0,
                commits=_commits(root, "HEAD", "--not", "--remotes") if has_head else [],
                uncommitted_count=uncommitted_count(root))


def current_branch(root):
    res = run_git(root, "symbolic-ref", "--short", "-q", "HEAD")
    return res.stdout.strip() if res.returncode == 0 and res.stdout.strip() else None


def _branch_or_none(root):
    try:
        return current_branch(root)
    except GitError:
        return None


def fetch(root, remote) -> None:
    git_checked(root, "fetch", "--quiet", remote)


def push(root) -> str:
    status = push_status(root)
    if status is None:
        raise GitError(server_text(None, "git_push_target_missing"))
    args = ("push", "-u", status["remote"], status["branch"]) if status["new_branch"] else ("push",)
    res = run_git(root, *args, timeout=PUSH_TIMEOUT)
    output = "\n".join(part.strip() for part in (res.stdout, res.stderr) if part and part.strip())
    if res.returncode != 0:
        raise GitError(server_text(None, "git_push_failed", returncode=res.returncode, output=output))
    return output


def pull(root) -> str:
    status = push_status(root)
    if status is None or status["new_branch"]:
        raise GitError(server_text(None, "git_pull_target_missing"))
    if status["behind"] > 0 and status["ahead"] > 0:
        raise GitError(server_text(None, "git_pull_diverged"))
    if status["behind"] <= 0:
        return server_text(None, "git_already_current")
    branch_ref = git_checked(root, "config", f"branch.{status['branch']}.merge").strip()
    return git_checked(root, "pull", "--ff-only", status["remote"], branch_ref, timeout=PUSH_TIMEOUT).strip()
