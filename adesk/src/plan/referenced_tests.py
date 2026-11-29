from __future__ import annotations

from fnmatch import fnmatchcase
from ..texts import server_text
from pathlib import Path

from ..fileio import normalize_rel_path
from ..git import host_commit

MAX_TEST_REFS = 10
UNAVAILABLE_TEXT = "검색 불가"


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


def tracked_files(root) -> list[str] | None:
    try:
        check = host_commit.run_git(root, "rev-parse", "--show-toplevel")
        if check.returncode != 0 or not check.stdout.strip():
            return None
        base = Path(root).resolve()
        top = Path(check.stdout.strip()).resolve()
        if top != base and not (base / ".git").exists():
            return None
        res = host_commit.run_git(root, "ls-files", "-z")
    except (OSError, host_commit.GitError):
        return None
    if res.returncode != 0:
        return None
    return list(dict.fromkeys(_norm(item) for item in res.stdout.split("\0") if _norm(item)))


def _load_test_contents(root, files: list[str]) -> list[tuple[str, str]]:
    base = Path(root).resolve()
    loaded = []
    for rel in files:
        if not is_test_file(rel):
            continue
        path = (base / rel).resolve()
        if not path.is_relative_to(base) or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        loaded.append((rel, text))
    return loaded


def _step_excluded(step: dict) -> set[str]:
    excluded = set()
    for key in ("files", "read_files", "keep_tests"):
        for item in step.get(key) or []:
            norm = _norm(item)
            if norm:
                excluded.add(norm)
                excluded.add(norm.lower())
    return excluded


def _match_step_tests(step: dict, test_contents: list[tuple[str, str]]) -> list[str]:
    terms = []
    for target in step.get("files") or []:
        terms.extend(search_terms(target))
    terms = list(dict.fromkeys(terms))
    if not terms:
        return []
    excluded = _step_excluded(step)
    matched = []
    for rel, content in test_contents:
        if rel in excluded or rel.lower() in excluded:
            continue
        if any(term in content for term in terms):
            matched.append(rel)
    return matched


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
    test_contents = _load_test_contents(root, files) if has_any_files else []
    warnings = []
    for step in steps:
        refs = _match_step_tests(step, test_contents)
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
    test_contents = _load_test_contents(root, files)
    refs = list(dict.fromkeys(rel for step in steps for rel in _match_step_tests(step, test_contents)))
    if not refs:
        return ""
    formatted = format_test_refs(refs, settings={"ui_language": "ko"})
    return f"확인할 테스트(앱 검색): {formatted}"
