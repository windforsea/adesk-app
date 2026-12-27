# -*- coding: utf-8 -*-
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
from fnmatch import fnmatchcase
import os
import re
import subprocess
from pathlib import Path

from ..cli_runner import winjob
from ..texts import server_text

GIT_TIMEOUT = 30.0
COMMIT_TIMEOUT = 120.0
PUSH_TIMEOUT = 120.0
PUSH_LIST_LIMIT = 50
FIXED_PROTECTED = (".git/", ".env*", "*.pem", "*.key", "*.p12", "adk/chat/")
AUTH_ERROR_MARKERS = ("authentication failed", "could not read username", "could not read password",
                      "terminal prompts disabled", "http 401", "error: 401", "http 403", "error: 403")
_MESSAGE_TITLE = re.compile(r"^[a-z]+(\([^)\s]+\))?!?: \S")
_VALUE_GLOBAL_OPTIONS = frozenset(("-c", "-C", "--git-dir", "--work-tree", "--namespace", "--exec-path"))
_PACK_OPTIONS = {
    "fetch": "--upload-pack=git-upload-pack",
    "pull": "--upload-pack=git-upload-pack",
    "ls-remote": "--upload-pack=git-upload-pack",
    "push": "--receive-pack=git-receive-pack",
}


class GitError(RuntimeError):
    pass


def _safe_git_args(args):
    items = list(args)
    index = 0
    while index < len(items):
        item = str(items[index])
        if item == "--":
            break
        if not item.startswith("-"):
            option = _PACK_OPTIONS.get(item)
            if option is not None:
                items.insert(index + 1, option)
            break
        index += 2 if item in _VALUE_GLOBAL_OPTIONS else 1
    return ["-c", "core.fsmonitor=false", *items]


def run_git(root, *args, input_text=None, timeout=GIT_TIMEOUT, binary=False, extra_env=None):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never", GIT_LITERAL_PATHSPECS="1",
               GIT_OPTIONAL_LOCKS="0")
    env.update(extra_env or {})
    try:
        return winjob.run_command(
            ["git", *_safe_git_args(args)], cwd=root, input=input_text,
            timeout=timeout, env=env, binary=binary, kill_on_close=False,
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


def git_locked_checked(root, *args, **kwargs):
    try:
        return git_checked(root, *args, **kwargs)
    except GitError as err:
        if "index.lock" not in str(err) and not isinstance(err.__cause__, subprocess.TimeoutExpired):
            raise
        try:
            found = run_git(root, "rev-parse", "--path-format=absolute", "--git-path", "index.lock")
        except GitError:
            raise err
        lock = Path(found.stdout.strip())
        if found.returncode != 0 or not lock.is_file():
            raise
        raise GitError(f"{err}\n{server_text(None, 'git_index_locked', path=lock)}") from err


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


def _status(root, paths=None):
    args = ["--no-optional-locks", "status", "--porcelain=v2", "--branch", "-z",
            "--untracked-files=all", "--no-renames"]
    extra_env = None
    if paths is not None:
        args.extend(["--", *(f":(literal){path}" for path in paths)])
        extra_env = {"GIT_LITERAL_PATHSPECS": "0"}
    out = git_checked(root, *args, extra_env=extra_env)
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


def status_changes(root, paths=None):
    root = Path(root).resolve()
    if not is_repo_root(root):
        return None
    if paths is not None:
        paths = [path for path in dict.fromkeys(paths) if path]
        if not paths:
            return {}
    _, _, entries = _status(root, paths=paths)
    return {path: status for status, path in entries if not protected_path(root, path)}


def snapshot(root, *, scope=None):
    root = Path(root).resolve()
    if not is_repo_root(root):
        return None
    head, branch, entries = _status(root)
    changes = {path: [status, file_hash(root / path)] for status, path in entries
               if not protected_path(root, path) and not excluded_path(root, path, scope)}
    result = {"head": head, "branch": branch, "changes": changes}
    staged = [path for status, path in entries if status[0] not in " ?"]
    if staged:
        result["staged_files"] = staged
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
    return value[:65536] + ("\n[변경 내용 65,536자 이후 생략: 파일을 직접 확인한다.]" if len(value) > 65536 else "")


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
    git_locked_checked(root, "add", "-A", "--", *paths)
    git_locked_checked(root, "commit", "--only", "-F", "-", "--", *paths, input_text=message + "\n",
                       timeout=COMMIT_TIMEOUT)
    return git_checked(root, "rev-parse", "HEAD").strip()


def commit(root, message):
    git_locked_checked(root, "commit", "-F", "-", input_text=validate_message(message) + "\n",
                       timeout=COMMIT_TIMEOUT)
    return git_checked(root, "rev-parse", "HEAD").strip()


def managed_path(root, path, plan_path, scope):
    return ((Path(root) / path).resolve() == (Path(root) / plan_path).resolve() or protected_path(root, path)
            or excluded_path(root, path, scope))


def _commits(root, *range_args):
    log = git_checked(root, "log", f"--max-count={PUSH_LIST_LIMIT}", "--format=%h%x00%s", *range_args)
    return [dict(hash=h, subject=s) for h, _, s in (line.partition("\0") for line in log.splitlines()) if h]


def _count(root, *range_args):
    return int(git_checked(root, "rev-list", "--count", *range_args).strip() or 0)


def porcelain_entries(output):
    items = iter(output.split("\0"))
    entries = []
    for item in items:
        if not item:
            continue
        code = item[:2]
        if "R" in code or "C" in code:
            next(items, None)
        entries.append((code, item[3:]))
    return entries


def uncommitted_count(root):
    out = git_checked(root, "--no-optional-locks", "status", "--porcelain=v1", "-z",
                   "--untracked-files=all", "--renames")
    return len(porcelain_entries(out))


def push_status(root):
    branch = _branch_or_none(root) if is_repo_root(root) else None
    return _push_status(root, branch)


def _push_target(root, branch):
    if branch is None:
        return None
    upstream = run_git(root, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    if upstream.returncode == 0 and upstream.stdout.strip():
        remote = run_git(root, "config", f"branch.{branch}.remote").stdout.strip()
        return dict(branch=branch, upstream=upstream.stdout.strip(), remote=remote, new_branch=False)
    remotes = git_checked(root, "remote").split()
    remote = "origin" if "origin" in remotes else (remotes[0] if len(remotes) == 1 else None)
    if remote is None:
        return None
    return dict(branch=branch, upstream=f"{remote}/{branch}", remote=remote, new_branch=True)


def _ahead_behind(root, has_head):
    if not has_head:
        return 0, _count(root, "@{u}")
    behind, ahead = map(int, git_checked(root, "rev-list", "--left-right", "--count", "@{u}...HEAD").split())
    return ahead, behind


def _push_status(root, branch):
    if branch is None:
        return None
    has_head = _read_repo_head(root) is not None
    status = _push_target(root, branch)
    if status is None:
        return None
    if status["new_branch"]:
        status.update(ahead=_count(root, "HEAD", "--not", "--remotes") if has_head else 0, behind=0,
                      commits=_commits(root, "HEAD", "--not", "--remotes") if has_head else [],
                      uncommitted_count=uncommitted_count(root))
        return status
    pull_range = "HEAD..@{u}" if has_head else "@{u}"
    ahead, behind = _ahead_behind(root, has_head)
    status.update(ahead=ahead, behind=behind, commits=_commits(root, "@{u}..HEAD") if has_head else [],
                  uncommitted_count=uncommitted_count(root))
    if behind > 0:
        status["pull_commits"] = _commits(root, pull_range)
    return status


def current_branch(root):
    res = run_git(root, "symbolic-ref", "--short", "-q", "HEAD")
    return res.stdout.strip() if res.returncode == 0 and res.stdout.strip() else None


def _branch_or_none(root):
    try:
        return current_branch(root)
    except GitError:
        return None


def fetch(root, remote) -> None:
    git_checked(root, "fetch", "--quiet", remote, timeout=PUSH_TIMEOUT)


def push(root) -> str:
    status = _push_target(root, _branch_or_none(root) if is_repo_root(root) else None)
    if status is None:
        raise GitError(server_text(None, "git_push_target_missing"))
    args = ("push", "-u", status["remote"], status["branch"]) if status["new_branch"] else ("push",)
    res = run_git(root, *args, timeout=PUSH_TIMEOUT)
    output = "\n".join(part.strip() for part in (res.stdout, res.stderr) if part and part.strip())
    if res.returncode != 0:
        raise GitError(server_text(None, "git_push_failed", returncode=res.returncode, output=output))
    return output


def pull(root) -> str:
    branch = _branch_or_none(root) if is_repo_root(root) else None
    has_head = branch is not None and _read_repo_head(root) is not None
    status = _push_target(root, branch)
    if status is None or status["new_branch"]:
        raise GitError(server_text(None, "git_pull_target_missing"))
    ahead, behind = _ahead_behind(root, has_head)
    if behind > 0 and ahead > 0:
        raise GitError(server_text(None, "git_pull_diverged"))
    if behind <= 0:
        return server_text(None, "git_already_current")
    branch_ref = git_checked(root, "config", f"branch.{status['branch']}.merge").strip()
    return git_checked(root, "pull", "--ff-only", status["remote"], branch_ref, timeout=PUSH_TIMEOUT).strip()
