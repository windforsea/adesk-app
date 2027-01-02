from collections import defaultdict
from pathlib import Path
import re

from ..fileio import normalize_rel_path
from ..git import host_commit
from . import referenced_tests


_DEFINITION = re.compile(r"^\s*(?:(?:export|async|pub)\s+)*(?:def|class|function|func|fn)\s+(\w+)")
_LIMIT = 10
_NOT_CODE = tuple(f":(exclude)*.{suffix}" for suffix in
                  ("md", "rst", "txt", "json", "jsonl", "csv", "tsv", "lock", "svg"))


def _names(base, tracked, step, body):
    candidates = dict.fromkeys(
        name for span in re.findall(r"`([^`\n]+)`", body)
        for name in re.findall(r"\w{4,}", span)
        if name.isidentifier() and not name.startswith("test_")
    )
    if not candidates:
        return []
    defined = set()
    for item in step.get("files") or []:
        rel = normalize_rel_path(item).strip("/")
        if rel not in tracked or referenced_tests.is_test_file(rel):
            continue
        path = (base / rel).resolve()
        if not path.is_relative_to(base) or not path.is_file():
            continue
        with path.open(encoding="utf-8", errors="replace") as source:
            for line in source:
                if match := _DEFINITION.match(line):
                    defined.add(match[1])
    return [name for name in candidates if name in defined]


def _search(root, names):
    result = host_commit.run_git(
        root, "grep", "--no-color", "-I", "-z", "-F", "-f", "-", "--", ".", *_NOT_CODE,
        input_text="\n".join(names).encode("utf-8"), binary=True, extra_env={"GIT_LITERAL_PATHSPECS": "0"},
    )
    if result.returncode > 1 or result.returncode < 0:
        raise host_commit.GitError(result.stderr)
    if result.returncode == 1:
        return None
    definitions = defaultdict(list)
    uses = defaultdict(set)
    for record in result.stdout.decode("utf-8", errors="replace").split("\n"):
        path, sep, line = record.partition("\0")
        if not sep:
            continue
        match = _DEFINITION.match(line)
        if match and match[1] in names:
            definitions[match[1]].append(path)
        for name in names.intersection(re.findall(r"\w+", line)):
            uses[name].add(path)
    return definitions, uses


def _usage_line(pairs, definitions, uses):
    found = {}
    for step, names, tests in pairs:
        excluded = referenced_tests.step_excluded(step)
        for name in names:
            if len(definitions[name]) != 1:
                continue
            refs = [path for path in sorted(uses[name], key=lambda item: (referenced_tests.is_test_file(item), item))
                    if path.lower() not in excluded
                    and (tests or not referenced_tests.is_test_file(path))]
            if refs:
                found.setdefault(name, {}).update(dict.fromkeys(refs))
    if not found:
        return ""
    items = [
        f"`{name}` — {referenced_tests.format_test_refs(list(paths), settings={'ui_language': 'ko'})}"
        for name, paths in list(found.items())[:_LIMIT]
    ]
    extra = f" 외 {len(found) - _LIMIT}개" if len(found) > _LIMIT else ""
    return "사용처(앱 검색, 고칠 파일 밖): " + " / ".join(items) + extra + ". 함수 형식을 바꾸면 함께 맞춘다."


def prompt_lines(root, steps, bodies, test_required):
    try:
        base = Path(root).resolve()
        tracked = set(referenced_tests.tracked_files(root) or [])
        if not tracked:
            return ""
        pairs = [(step, _names(base, tracked, step, body), referenced_tests.include_tests(step, test_required))
                 for step, body in zip(steps, bodies)]
        tests = referenced_tests.prompt_line(root, [step for step, _, enabled in pairs if enabled])
        names = {name for _, candidates, _ in pairs for name in candidates}
        try:
            result = _search(root, names) if names else None
        except (OSError, host_commit.GitError):
            return tests
        if not result:
            return tests
        line = _usage_line(pairs, *result)
        return "\n".join(filter(None, [line, tests]))
    except (OSError, host_commit.GitError):
        return ""
