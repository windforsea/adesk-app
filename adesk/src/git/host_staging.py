from __future__ import annotations

from pathlib import Path, PureWindowsPath

from . import host_commit
from ..fileio import normalize_rel_path, resolve_in_root
from ..texts import server_text


def resolve_paths(root, paths):
    if not root:
        raise ValueError("[스테이징] 경로를 확인할 프로젝트 루트가 없습니다.")
    base = Path(root).resolve()
    resolved = []
    for value in paths:
        text = normalize_rel_path(value)
        windows = PureWindowsPath(text)
        if (not text or text.startswith(("/", ":")) or windows.drive or ":" in text
                or any(ord(char) < 32 for char in text)):
            raise ValueError(f"[스테이징] 저장소 안 상대 경로를 쓰세요: {value}")
        target = resolve_in_root(
            root,
            text,
            link_error=f"[스테이징] 링크·정션 경로는 쓸 수 없습니다: {value}",
            outside_error=f"[스테이징] 저장소 밖 경로는 쓸 수 없습니다: {value}",
        )
        if target == base:
            raise ValueError(f"[스테이징] 저장소 밖 경로는 쓸 수 없습니다: {value}")
        relative = target.relative_to(base).as_posix()
        if relative not in resolved:
            resolved.append(relative)
    return resolved


def _covers(path, entries):
    return any(entry == path or entry.startswith(path + "/") for entry in entries)


def unstaged_preexisting(baseline):
    if not baseline:
        return []
    return sorted(path for path, (status, _) in baseline.get("changes", {}).items() if status == " M")


def _z_list(root, *args):
    return [item for item in host_commit.git_checked(root, *args).split("\0") if item]


def _diff_names(root, paths, *options):
    if not paths:
        return set()
    return set(_z_list(root, "diff", *options, "--name-only", "--no-renames", "-z", "--", *paths))


def own_lines_kept(root, paths, baseline):
    preexisting = set(unstaged_preexisting(baseline))
    return _diff_names(root, [path for path in paths if path in preexisting])


def initial_staging(baseline):
    if not baseline:
        return []
    if "staged_files" in baseline:
        return baseline["staged_files"]
    return [path for path, (status, _) in baseline["changes"].items() if status[0] not in " ?"]


def remaining_staging(baseline, paths, plan_path=None):
    return sorted(set(initial_staging(baseline)).intersection(paths) - {plan_path})


def _ignored_paths(root, paths):
    if not paths:
        return set()
    result = host_commit.run_git(root, "check-ignore", "-z", "--stdin",
                                 input_text="\0".join(paths) + "\0", extra_env={"GIT_LITERAL_PATHSPECS": "0"})
    if result.returncode not in (0, 1):
        raise host_commit.GitError(server_text(None, "git_command_failed", command="check-ignore",
                                              returncode=result.returncode, detail=result.stderr.strip()))
    return set(result.stdout.split("\0")) - {""}


def stage(root, paths, baseline=None):
    initial = initial_staging(baseline)
    paths = resolve_paths(root, paths)
    if initial:
        paths = [path for path in paths if not _covers(path, initial)]
    skipped = []
    preexisting = set(unstaged_preexisting(baseline))
    kept = _diff_names(root, [path for path in paths if path in preexisting and (Path(root) / path).exists()],
                       "--cached")
    paths = [path for path in paths if path not in kept]
    missing = [path for path in paths if not (Path(root) / path).exists()]
    if missing:
        indexed = _z_list(root, "ls-files", "-z", "--", *missing)
        deleted = _z_list(root, "diff", "--cached", "--name-only", "--diff-filter=D", "--no-renames", "-z")
        absent = {path for path in missing if not _covers(path, indexed)}
        skipped = [path for path in missing if path in absent and not _covers(path, deleted)]
        paths = [path for path in paths if path not in absent]
    ignored = _ignored_paths(root, paths)
    paths = [path for path in paths if path not in ignored]
    if paths:
        host_commit.git_locked_checked(root, "add", "--", *paths, timeout=host_commit.COMMIT_TIMEOUT)
    if skipped and not staged_files(root):
        raise host_commit.GitError(server_text(None, "git_staging_empty", paths=", ".join(skipped)))
    return skipped + sorted(ignored)


def staged_files(root):
    return _z_list(root, "diff", "--cached", "--name-only", "--no-renames", "-z")


def _index_entry(root, path):
    found = _z_list(root, "ls-files", "-s", "-z", "--", path)
    return found[0].split("\t", 1)[0].split()[:2] if found else None


def _restore_index_entry(root, path, entry):
    args = ("--add", "--cacheinfo", f"{entry[0]},{entry[1]},{path}") if entry else ("--force-remove", "--", path)
    host_commit.git_locked_checked(root, "update-index", *args)


def commit_with_plan(root, message, plan_path, *, remove_plan=False):
    if not plan_path:
        files = staged_files(root)
        return host_commit.commit(root, message), files
    entry = _index_entry(root, plan_path)
    try:
        if remove_plan:
            host_commit.git_locked_checked(root, "update-index", "--force-remove", "--", plan_path)
        else:
            stage(root, [plan_path])
        files = staged_files(root)
        return host_commit.commit(root, message), files
    except (ValueError, OSError, host_commit.GitError):
        try:
            _restore_index_entry(root, plan_path, entry)
        except (OSError, host_commit.GitError):
            pass
        raise


SOURCE_DIFF_LIMIT = 300
SOURCE_DIFF_CHAR_LIMIT = 30_000
DOC_SUFFIXES = (".md", ".txt", ".csv", ".tsv", ".svg", ".lock")


def staged_tree(root):
    return _staged_tree(root) if host_commit.is_repo_root(root) else None


def _staged_tree(root):
    try:
        return host_commit.git_checked(root, "write-tree").strip() or None
    except host_commit.GitError:
        return None


def _source_paths(paths):
    return [path for path in paths if Path(path).suffix.lower() not in DOC_SUFFIXES]


def _base_tree_exists(root, tree):
    return bool(tree) and host_commit.run_git(root, "cat-file", "-e", f"{tree}^{{tree}}").returncode == 0


def _source_diff(root, staged, base_tree):
    try:
        if _base_tree_exists(root, base_tree):
            source = _source_paths(_z_list(root, "diff", "--cached", "--name-only", "--no-renames", "-z", base_tree))
            diff = host_commit.git_checked(root, "diff", "--cached", "--no-color", "--no-ext-diff", "--no-renames",
                                           base_tree, "--", *source) if source else ""
            return diff, "last_relay"
    except host_commit.GitError:
        pass
    source = _source_paths(staged)
    diff = host_commit.git_checked(root, "diff", "--cached", "--no-color", "--no-ext-diff", "--no-renames",
                                   "--", *source) if source else ""
    return diff, "head"


def review(root, planned, base_tree=None, *, include_tree=False):
    tree = None
    if host_commit.is_repo_root(root):
        root = Path(root).resolve()
        if include_tree:
            tree = _staged_tree(root)
        card = _review(root, planned, base_tree)
    else:
        card = dict(staged_files=[], outside_plan=[], missing_changes=[], uncommitted_changes=[], numstat=[])
    return (card, tree) if include_tree else card


def _review(root, planned, base_tree):
    def staged_and_diff():
        staged = staged_files(root)
        try:
            return staged, _source_diff(root, staged, base_tree)
        except host_commit.GitError as error:
            return staged, error

    (staged, source), unstaged, untracked, stats = host_commit.run_parallel(
        staged_and_diff,
        lambda: _z_list(root, "diff", "--name-only", "--no-renames", "-z"),
        lambda: _z_list(root, "ls-files", "--others", "--exclude-standard", "-z"),
        lambda: host_commit.git_checked(root, "diff", "--cached", "--numstat", "--no-renames", "-z"),
    )
    if isinstance(source, host_commit.GitError):
        raise source
    numstat = []
    for item in stats.split("\0"):
        if item:
            added, deleted, path = item.split("\t", 2)
            numstat.append(dict(path=path, added=int(added) if added.isdigit() else added,
                                deleted=int(deleted) if deleted.isdigit() else deleted))
    diff, diff_base = source
    lines = diff.splitlines()
    omitted = len(lines) > SOURCE_DIFF_LIMIT or len(diff) > SOURCE_DIFF_CHAR_LIMIT
    return dict(staged_files=staged, outside_plan=sorted(set(staged) - set(planned)),
                missing_changes=sorted(set(planned) - set(staged)),
                uncommitted_changes=sorted(set(staged + unstaged + untracked)),
                numstat=numstat, source_diff="" if omitted else diff,
                source_diff_omitted=omitted, source_diff_base=diff_base)


def validate_marker(value, root, errors):
    from ..task.report_rules import list_items
    paths = list_items("스테이징", value, errors)
    if not paths:
        errors.append("[스테이징]에 경로 목록을 쓰세요.")
        return
    try:
        resolve_paths(root, paths)
    except (ValueError, OSError) as error:
        errors.append(str(error))
