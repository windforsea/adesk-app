from __future__ import annotations

from collections import OrderedDict
from fnmatch import fnmatchcase
from pathlib import Path
from stat import S_ISREG
import threading

from ..texts import server_text
from ..fileio import normalize_rel_path
from ..git import host_commit

MAX_TEST_REFS = 10
UNAVAILABLE_TEXT = "검색 불가"
_MAX_CACHED_TEST_FILES = 4096
_MAX_CACHED_REPOS = 32
_CACHE_LOCK = threading.Lock()
_TRACKED_CACHE: OrderedDict[Path, tuple[tuple[int, int], list[str]]] = OrderedDict()
_CONTENT_CACHE: OrderedDict[Path, tuple[tuple[int, int], str]] = OrderedDict()
_TERM_CACHE: OrderedDict[Path, tuple[tuple[tuple[str, tuple[int, int]], ...], dict[str, set[str]]]] = OrderedDict()


def _norm(path: str) -> str:
    return normalize_rel_path(path).strip("/")


def is_test_file(path: str) -> bool:
    norm = _norm(path)
    if not norm:
        return False
    parts = norm.split("/")
    dirs = [part.lower() for part in parts[:-1]]
    name = parts[-1].lower()
    if "tests" in dirs or "test" in dirs:
        return True
    return (
        name.startswith("test_")
        or fnmatchcase(name, "*_test.*")
        or fnmatchcase(name, "*.test.*")
    )


def search_terms(path: str) -> list[str]:
    norm = _norm(path)
    if not norm:
        return []
    parts = norm.split("/")
    name = parts[-1]
    terms = [norm, name]
    if len(parts) > 1:
        for idx in range(1, len(parts) - 1):
            terms.append("/".join(parts[idx:]))
    if name.lower().endswith(".py"):
        stem = name[:-3]
        mod_parts = parts[:-1] if stem == "__init__" else [*parts[:-1], stem]
        if mod_parts and all(part.isidentifier() for part in mod_parts):
            for idx in range(len(mod_parts)):
                sub = mod_parts[idx:]
                if len(sub) >= 2:
                    terms.append(".".join(sub))
            if "src" in mod_parts:
                src_idx = mod_parts.index("src")
                after_src = mod_parts[src_idx + 1:]
                if len(after_src) >= 2:
                    terms.append(".".join(after_src))
            target_mod = mod_parts[-1]
            terms.extend([f"import {target_mod}", f"{target_mod}."])
            if "_" in target_mod:
                terms.append(target_mod)
    return list(dict.fromkeys(term for term in terms if term))


def _git_index_path(base: Path) -> Path | None:
    dot_git = base / ".git"
    if dot_git.is_dir():
        return dot_git / "index"
    if dot_git.is_file():
        try:
            first = dot_git.read_text(encoding="utf-8", errors="replace").splitlines()[0].strip()
        except (OSError, IndexError):
            return None
        if first.lower().startswith("gitdir:"):
            target = Path(first[7:].strip())
            if not target.is_absolute():
                target = (base / target).resolve()
            return target / "index"
    return None


def _file_sig(path: Path) -> tuple[int, int] | None:
    try:
        info = path.stat()
    except OSError:
        return None
    if not S_ISREG(info.st_mode):
        return None
    return info.st_mtime_ns, info.st_size


def tracked_files(root) -> list[str] | None:
    base = Path(root).resolve()
    index_path = _git_index_path(base)
    index_sig = _file_sig(index_path) if index_path is not None else None
    if index_sig is not None:
        with _CACHE_LOCK:
            cached = _TRACKED_CACHE.get(base)
            if cached is not None and cached[0] == index_sig:
                _TRACKED_CACHE.move_to_end(base)
                return list(cached[1])
    try:
        check = host_commit.run_git(root, "rev-parse", "--show-toplevel")
        if check.returncode != 0 or not check.stdout.strip():
            return None
        top = Path(check.stdout.strip()).resolve()
        if top != base and not (base / ".git").exists():
            return None
        res = host_commit.run_git(root, "ls-files", "-z")
    except (OSError, host_commit.GitError):
        return None
    if res.returncode != 0:
        return None
    files = list(dict.fromkeys(_norm(item) for item in res.stdout.split("\0") if _norm(item)))
    if index_sig is not None:
        with _CACHE_LOCK:
            _TRACKED_CACHE[base] = (index_sig, files)
            _TRACKED_CACHE.move_to_end(base)
            while len(_TRACKED_CACHE) > _MAX_CACHED_REPOS:
                _TRACKED_CACHE.popitem(last=False)
    return list(files)


def _load_test_contents_with_sig(root, files: list[str]) -> tuple[list[tuple[str, str]], tuple[tuple[str, tuple[int, int]], ...]]:
    base = Path(root).resolve()
    loaded = []
    sigs = []
    for rel in files:
        if not is_test_file(rel):
            continue
        path = (base / rel).resolve()
        if not path.is_relative_to(base):
            continue
        sig = _file_sig(path)
        if sig is None:
            with _CACHE_LOCK:
                _CONTENT_CACHE.pop(path, None)
            continue
        with _CACHE_LOCK:
            cached = _CONTENT_CACHE.get(path)
            if cached is not None and cached[0] == sig:
                _CONTENT_CACHE.move_to_end(path)
                text = cached[1]
            else:
                text = None
        if text is None:
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            with _CACHE_LOCK:
                _CONTENT_CACHE[path] = (sig, text)
                _CONTENT_CACHE.move_to_end(path)
                while len(_CONTENT_CACHE) > _MAX_CACHED_TEST_FILES:
                    _CONTENT_CACHE.popitem(last=False)
        loaded.append((rel, text))
        sigs.append((rel, sig))
    return loaded, tuple(sigs)


def _get_term_cache(root, snapshot_sig: tuple[tuple[str, tuple[int, int]], ...]) -> dict[str, set[str]]:
    base = Path(root).resolve()
    with _CACHE_LOCK:
        cached = _TERM_CACHE.get(base)
        if cached is not None and cached[0] == snapshot_sig:
            _TERM_CACHE.move_to_end(base)
            return cached[1]
        term_cache: dict[str, set[str]] = {}
        _TERM_CACHE[base] = (snapshot_sig, term_cache)
        _TERM_CACHE.move_to_end(base)
        while len(_TERM_CACHE) > _MAX_CACHED_REPOS:
            _TERM_CACHE.popitem(last=False)
        return term_cache


def _step_excluded(step: dict) -> set[str]:
    excluded = set()
    for key in ("files", "read_files", "keep_tests"):
        for item in step.get(key) or []:
            norm = _norm(item)
            if norm:
                excluded.add(norm)
                excluded.add(norm.lower())
    return excluded


def _match_step_tests(
    step: dict,
    test_contents: list[tuple[str, str]],
    term_cache: dict[str, set[str]] | None = None,
) -> list[str]:
    terms = []
    for target in step.get("files") or []:
        terms.extend(search_terms(target))
    terms = list(dict.fromkeys(terms))
    if not terms:
        return []
    excluded = _step_excluded(step)
    if term_cache is None:
        term_cache = {}
    matched_set: set[str] = set()
    for term in terms:
        with _CACHE_LOCK:
            hit = term_cache.get(term)
        if hit is None:
            hit = {rel for rel, content in test_contents if term in content}
            with _CACHE_LOCK:
                term_cache[term] = hit
        matched_set.update(hit)
    return [
        rel for rel, _ in test_contents
        if rel in matched_set and rel not in excluded and rel.lower() not in excluded
    ]


def format_test_refs(refs: list[str], limit: int = MAX_TEST_REFS, *, settings=None) -> str:
    if not refs:
        return ""
    shown = ", ".join(refs[:limit])
    extra = len(refs) - limit
    return server_text(settings, "plan_refs_more", files=shown, count=extra) if extra > 0 else shown


def step_warnings(root, steps: list[dict]) -> list[str]:
    if not steps:
        return []
    files = tracked_files(root)
    if files is None:
        unavailable = server_text(None, "plan_ref_search_unavailable")
        return [server_text(None, "plan_refs_warning", files=unavailable) for _ in steps]
    has_any_files = any(step.get("files") for step in steps)
    if has_any_files:
        test_contents, snapshot_sig = _load_test_contents_with_sig(root, files)
        term_cache = _get_term_cache(root, snapshot_sig)
    else:
        test_contents, term_cache = [], {}
    warnings = []
    for step in steps:
        refs = _match_step_tests(step, test_contents, term_cache)
        warnings.append(server_text(None, "plan_refs_warning", files=format_test_refs(refs)) if refs else "")
    return warnings


def prompt_line(root, steps_or_step) -> str:
    steps = [steps_or_step] if isinstance(steps_or_step, dict) else list(steps_or_step or [])
    if not steps:
        return ""
    files = tracked_files(root)
    if files is None:
        return ""
    if not any(step.get("files") for step in steps):
        return ""
    test_contents, snapshot_sig = _load_test_contents_with_sig(root, files)
    term_cache = _get_term_cache(root, snapshot_sig)
    refs = list(dict.fromkeys(rel for step in steps for rel in _match_step_tests(step, test_contents, term_cache)))
    if not refs:
        return ""
    formatted = format_test_refs(refs, settings={"ui_language": "ko"})
    return f"확인할 테스트(앱 검색): {formatted}"
