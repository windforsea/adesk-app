# -*- coding: utf-8 -*-
from __future__ import annotations

from collections import OrderedDict
from copy import deepcopy
from dataclasses import dataclass, field
import heapq
import os
from pathlib import Path
import re
from stat import S_ISREG
import threading

from ..fileio import file_version
from ..storage.store_settings import ui_language
from ..texts import server_text
from ..git import host_commit

MAP_NAME = "adk/mapping.adesk.md"
MAP_FORMAT = Path(__file__).resolve().parents[2] / "data" / "guides" / "map-format.md"
FUNC_CHAR_HINT = 15
FUNC_CHAR_WARNING = 20
RESP_CHAR_HINT = 80
MAX_FILES = 20000
GIT_TIMEOUT = 15.0
MAP_ROW_RULE = (
    "맵 행은 경로·기능·책임·권고만 맞춘다. "
    f"기능은 {FUNC_CHAR_HINT}자 안팎으로 적고 {FUNC_CHAR_WARNING + 1}자부터 경고한다. "
    "표에 그 밖의 열(의존·테스트 등)이 있으면 새 행과 다시 쓰는 행 모두 그 칸을 `-`로 적고 손대지 않는 행은 고치지 않는다. "
    f"책임은 {RESP_CHAR_HINT}자 안팎의 한 문장으로 적는다. "
    "권고에는 다른 파일과의 약속(순서·짝·단일 위치), 검사·테스트가 막는 제약, OS·스레드·외부 프로그램 제약만 적고, 없으면 비운다(상수 값·분기 조건·처리 순서는 적지 않는다). "
    "일반 테스트 행은 경로와 기능만 적고 나머지 칸은 `-`로 적되, 공용 테스트 도우미와 실제 키·모델·레지스트리 접근을 막거나 실행 환경을 격리하는 파일만 권고를 남긴다. "
    f"새 절·설명 줄·경계 줄을 쓰거나 형식이 모호하면 지침 파일을 읽는다: {MAP_FORMAT}"
)
FOLDER_DESCRIPTION_RULE = (
    "새 맵은 모든 폴더 절에 설명을 넣는다. 기존 맵은 작업 대상 폴더에 설명이 없을 때만 추가한다. "
    "절 제목 바로 아래에 `> 설명` 한 줄로 폴더 역할을 화면 언어로 40자 안팎으로 적는다. 파일 목록은 적지 않는다."
)
SKELETON = (
    "# 프로젝트 매핑\n\n"
    "AI가 파일을 추가·이동·삭제하거나 책임을 바꾸면 이 파일의 행도 함께 고친다. "
    "고치기 전에 대상 파일의 행을 먼저 읽는다.\n\n"
    "폴더마다 `## <폴더 경로>` 절(루트는 `## .`)을 두고 그 폴더 바로 아래 파일만 적는다. "
    f"{FOLDER_DESCRIPTION_RULE} 기능 폴더는 설명 아래에 `> 경계:` 줄을 둘 수 있다. "
    f"열은 경로(백틱 상대 경로)·기능({FUNC_CHAR_HINT}자 안팎, {FUNC_CHAR_WARNING + 1}자부터 경고)·"
    f"책임({RESP_CHAR_HINT}자 안팎 한 문장)·권고(코드로 알 수 없는 현재 주의, 없으면 비움)다. "
    "행에는 현재 상태만 적고 이력·날짜·작업명은 적지 않는다. "
    "일반 테스트 행은 경로와 기능만 적고 나머지 칸은 `-`로 적되, 공용 테스트 도우미와 실제 키·모델·레지스트리 접근을 막거나 실행 환경을 격리하는 파일만 권고를 남긴다.\n\n"
    "표에 행이 하나도 없으면 계획서를 쓰는 AI가 사용자에게 최초 색인을 안내하고 동의를 받은 뒤 채운다. "
    "구현 단계 AI는 자기가 고친 파일의 행만 적는다. "
    "빌드 결과·외부 라이브러리·가상 환경·대량 에셋·데이터 파일과 ADesk가 관리하는 파일(`adk/chat/`·`adk/plans/`·`adk/mapping.adesk.md`)은 적지 않는다.\n\n"
    "자세한 양식과 예시는 ADesk 폴더의 `data/guides/map-format.md`를 본다.\n\n"
    "| 경로 | 기능 | 책임 | 권고 |\n"
    "| --- | --- | --- | --- |\n"
)

def map_language_rule(settings) -> str:
    return f"맵의 기능·책임·권고 칸과 `> 설명` 줄은 {server_text(settings, 'prompt_reply_language')}로 적는다. {FOLDER_DESCRIPTION_RULE}"


BOUNDARY_PREFIX = "경계:"
_HEADING = re.compile(r"^## (.+?)\s*$")
_PATH_CELL = re.compile(r"^`([^`]+)`$")
_SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".mypy_cache", ".pytest_cache"}
_PIPE_PLACEHOLDER = "\x00"
_MAX_LOAD_CACHE = 32
_LOAD_CACHE_LOCK = threading.Lock()
_LOAD_CACHE: OrderedDict[tuple[Path, str, int], tuple[tuple[tuple[int, int] | None, tuple[int, int]], dict]] = OrderedDict()
_MAX_ROWS_CACHE = 8
_ROWS_CACHE_LOCK = threading.Lock()
_ROWS_CACHE: OrderedDict[Path, tuple[tuple[int, int, int], list[str], list["Section"]]] = OrderedDict()


@dataclass
class MapRow:
    path: str
    func: str
    line: int


@dataclass
class Section:
    folder: str
    start: int
    end: int
    rows: list[MapRow] = field(default_factory=list)
    description: str = ""
    boundary: str = ""


def split_map_cells(line: str) -> list[str]:
    inner = line.strip().replace("\\|", _PIPE_PLACEHOLDER)[1:]
    if inner.endswith("|"):
        inner = inner[:-1]
    return [c.replace(_PIPE_PLACEHOLDER, "|").strip() for c in inner.split("|")]


def _row_parent(path: str) -> str:
    return path.rsplit("/", 1)[0] if "/" in path else "."


def parse_map(text: str, *, settings=None) -> tuple[list[Section], list[str]]:
    lines = text.splitlines()
    sections: list[Section] = []
    warnings: list[str] = []
    seen: dict[str, int] = {}
    table_started = False
    for number, line in enumerate(lines, 1):
        heading = _HEADING.match(line)
        if heading:
            sections.append(Section(heading.group(1).strip().strip("/") or ".", number, number))
            table_started = False
            continue
        stripped = line.strip()
        if sections and not table_started and stripped.startswith("> "):
            note, section = stripped[2:].strip(), sections[-1]
            if note.startswith(BOUNDARY_PREFIX):
                section.boundary = section.boundary or note[len(BOUNDARY_PREFIX):].strip()
            elif not section.description:
                section.description = note
            continue
        if not stripped.startswith("|"):
            continue
        cells = split_map_cells(line)
        match = _PATH_CELL.match(cells[0]) if cells else None
        if not match:
            table_started = True
            continue
        table_started = True
        path = match.group(1).strip()
        func = cells[1] if len(cells) > 1 else ""
        if not sections:
            warnings.append(server_text(settings, "project_map_entry_outside_section", line=number, path=path))
            continue
        section = sections[-1]
        if path in seen:
            warnings.append(server_text(settings, "project_map_duplicate_path", line=number, path=path, original_line=seen[path]))
            continue
        seen[path] = number
        parent = _row_parent(path)
        if parent != section.folder:
            warnings.append(server_text(settings, "project_map_wrong_section", line=number, path=path, folder=section.folder))
        if not func:
            warnings.append(server_text(settings, "project_map_function_empty", line=number, path=path))
        elif len(func) > FUNC_CHAR_WARNING:
            warnings.append(server_text(settings, "project_map_function_length", line=number, path=path, count=len(func), limit=FUNC_CHAR_WARNING, recommended=FUNC_CHAR_HINT))
        section.rows.append(MapRow(path, func, number))
    for index, section in enumerate(sections):
        end = sections[index + 1].start - 1 if index + 1 < len(sections) else len(lines)
        while end > section.start and not lines[end - 1].strip():
            end -= 1
        section.end = end
    return sections, warnings


def git_text(root: Path, *args: str) -> str | None:
    try:
        result = host_commit.run_git(root, "-c", "core.quotepath=false", *args, timeout=GIT_TIMEOUT)
    except host_commit.GitError:
        return None
    return result.stdout if result.returncode == 0 else None


def _is_repo_root(root: Path) -> bool:
    top = (git_text(root, "rev-parse", "--show-toplevel") or "").strip()
    return bool(top) and Path(top).resolve() == root.resolve()


def git_index_path(root: Path) -> Path | None:
    dot_git = root / ".git"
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
                target = (root / target).resolve()
            return target / "index"
    return None


def file_sig(path: Path) -> tuple[int, int] | None:
    try:
        info = path.stat()
    except OSError:
        return None
    if not S_ISREG(info.st_mode):
        return None
    return info.st_mtime_ns, info.st_size


def list_files(root) -> tuple[list[str], bool]:
    root = Path(root)
    listed = (git_text(root, "ls-files", "-z", "-t", "--cached", "--deleted", "--others", "--exclude-standard")
              if _is_repo_root(root) else None)
    if listed is not None:
        deleted = set()
        unique = set()
        for entry in listed.split("\0"):
            if not entry:
                continue
            tag, _, path = entry.partition(" ")
            if tag == "R":
                deleted.add(path)
            else:
                unique.add(path)
        if deleted:
            unique -= deleted
        truncated = len(unique) > MAX_FILES
        files = heapq.nsmallest(MAX_FILES, unique) if truncated else sorted(unique)
        return files, truncated
    files = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS)
        base = Path(dirpath).relative_to(root).as_posix()
        files.extend(name if base == "." else f"{base}/{name}" for name in sorted(filenames))
        if len(files) > MAX_FILES:
            break
    return files[:MAX_FILES], len(files) > MAX_FILES


def _new_dir(name: str, path: str) -> dict:
    return {"name": name, "path": path, "dir": True, "children": []}


def build_tree(files: list[str], sections: list[Section]) -> dict:
    funcs = {row.path: row.func for section in sections for row in section.rows}
    ranges = {section.folder: (section.start, section.end) for section in sections}
    descriptions = {section.folder: section.description for section in sections if section.description}
    root = _new_dir("", "")
    dirs = {"": root}
    for path in files:
        parts = path.split("/")
        parent = root
        for depth in range(1, len(parts)):
            key = "/".join(parts[:depth])
            if key not in dirs:
                dirs[key] = _new_dir(parts[depth - 1], key)
                parent["children"].append(dirs[key])
            parent = dirs[key]
        parent["children"].append({"name": parts[-1], "path": path, "dir": False,
                                   "func": funcs.get(path, ""), "mapped": path in funcs})
    for key, node in dirs.items():
        node["children"].sort(key=lambda child: (not child["dir"], child["name"].lower()))
        node["section"] = ranges.get(key or ".")
        node["description"] = descriptions.get(key or ".", "")
    return root


def _totals(node: dict) -> tuple[int, int]:
    total = mapped = 0
    for child in node["children"]:
        if child["dir"]:
            sub_total, sub_mapped = _totals(child)
            total, mapped = total + sub_total, mapped + sub_mapped
        else:
            total, mapped = total + 1, mapped + child["mapped"]
    return total, mapped


def _path_entries(files: list[str]) -> set[str]:
    entries = set(files)
    for path in files:
        parts = path.split("/")
        entries.update("/".join(parts[:depth]) for depth in range(1, len(parts)))
    return entries


def _cache_signature(root, settings=None):
    root = Path(root)
    resolved = root.resolve()
    map_path = root / MAP_NAME
    map_sig = file_sig(map_path)
    index_path = git_index_path(resolved)
    index_sig = file_sig(index_path) if index_path is not None else None
    return resolved, map_path, map_sig, index_sig, ui_language(settings)


def view_version(root, *, settings=None) -> str | None:
    if not root:
        return None
    _, _, map_sig, index_sig, lang = _cache_signature(root, settings)
    if index_sig is None:
        return None
    map_part = f"{map_sig[0]}:{map_sig[1]}" if map_sig is not None else "missing"
    return f"{map_part}|{index_sig[0]}:{index_sig[1]}|{lang}|{MAX_FILES}"


def _load(root, settings=None) -> tuple[dict, bool]:
    resolved, map_path, map_sig, index_sig, lang = _cache_signature(root, settings)
    cache_key = (resolved, lang, MAX_FILES)
    if index_sig is not None:
        sig = (map_sig, index_sig)
        with _LOAD_CACHE_LOCK:
            cached = _LOAD_CACHE.get(cache_key)
            if cached is not None and cached[0] == sig:
                _LOAD_CACHE.move_to_end(cache_key)
                return cached[1], True
    exists = map_sig is not None
    sections, warnings = parse_map(map_path.read_text(encoding="utf-8", errors="replace"), settings=settings) if exists else ([], [])
    files, truncated = list_files(root)
    known = set(files)
    from ..task.path_case import check_path, fold_entries
    entries = folded = None
    for section in sections:
        for row in section.rows:
            if row.path not in known and not truncated:
                if entries is None:
                    entries = _path_entries(files)
                    folded = fold_entries(entries)
                status, candidates = check_path(row.path, entries, folded=folded)
                if status in ("case_mismatch", "ambiguous"):
                    warnings.append(server_text(settings, "project_map_case_mismatch_prefix", line=row.line, path=row.path) + ", ".join(candidates))
                else:
                    warnings.append(server_text(settings, "project_map_file_missing", line=row.line, path=row.path))
    result = {"exists": exists, "sections": sections, "warnings": warnings,
              "truncated": truncated, "tree": build_tree(files, sections)}
    if index_sig is not None:
        with _LOAD_CACHE_LOCK:
            _LOAD_CACHE[cache_key] = ((map_sig, index_sig), result)
            _LOAD_CACHE.move_to_end(cache_key)
            while len(_LOAD_CACHE) > _MAX_LOAD_CACHE:
                _LOAD_CACHE.popitem(last=False)
    return result, index_sig is not None


def load(root, *, settings=None) -> dict:
    result, shared = _load(root, settings)
    return deepcopy(result) if shared else result


def ensure_skeleton(root) -> bool:
    root = Path(root)
    target = root / MAP_NAME
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(target, "x", encoding="utf-8", errors="replace", newline="\n") as handle:
            handle.write(SKELETON)
    except FileExistsError:
        return False
    return True


def _render_dir(node: dict, out: list[str]) -> None:
    total, mapped = _totals(node)
    label = f"{node['path']}/" if node["path"] else "./"
    desc = node.get("description", "")
    if not mapped:
        if total:
            parts = [label]
            if desc:
                parts.append(f"— {desc}")
            parts.append(f"(+{total}개 미기재)")
            out.append("  ".join(parts))
        return
    files = [child for child in node["children"] if not child["dir"]]
    unmapped = sum(1 for child in files if not child["mapped"])
    parts = [label]
    if desc:
        parts.append(f"— {desc}")
    if unmapped:
        parts.append(f"(+{unmapped}개 미기재)")
    if node["path"] or len(parts) > 1 or node["section"] or any(child["mapped"] for child in files):
        out.append("  ".join(parts))
    for child in node["children"]:
        if child["dir"]:
            _render_dir(child, out)


def render_index(data: dict) -> str:
    if not data["exists"]:
        return f"[프로젝트 구조] {MAP_NAME} 없음."
    head = f"[프로젝트 구조] 색인: 폴더의 파일 행은 {MAP_NAME}에서 `## 폴더 경로` 절이나 파일 경로를 검색해 읽는다."
    body = []
    _render_dir(data["tree"], body)
    return "\n".join([head] + body)


def index_block(root) -> str:
    return render_index(_load(root)[0]) if root else ""


def _map_rows(path: Path) -> tuple[list[str], list[Section]]:
    key = path.absolute()
    version = file_version(path)
    with _ROWS_CACHE_LOCK:
        cached = _ROWS_CACHE.get(key)
        if cached is not None and version is not None and cached[0] == version:
            _ROWS_CACHE.move_to_end(key)
            return cached[1], cached[2]
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    sections, _ = parse_map("\n".join(lines))
    if version is not None and file_version(path) == version:
        with _ROWS_CACHE_LOCK:
            _ROWS_CACHE[key] = (version, lines, sections)
            _ROWS_CACHE.move_to_end(key)
            while len(_ROWS_CACHE) > _MAX_ROWS_CACHE:
                _ROWS_CACHE.popitem(last=False)
    return lines, sections


def task_rows_block(root, paths, other_paths=(), limit: int = 6000, title: str = "[승인 대상 파일의 맵 행]") -> str:
    path = Path(root) / MAP_NAME
    try:
        lines, sections = _map_rows(path)
    except OSError:
        return f"{title}\n({MAP_NAME}를 읽을 수 없다. 대상 파일과 관련 테스트를 직접 확인한다.)"
    paths = [str(p).replace("\\", "/").rstrip("/") for p in paths]
    other_paths = [str(p).replace("\\", "/").rstrip("/") for p in other_paths]
    boundaries = [f"- 경계 `{section.folder}`: {section.boundary}" for section in sections
                  if section.boundary and any(p == section.folder or _row_parent(p) == section.folder for p in paths)]
    rows = {row.line: row for section in sections for row in section.rows}
    groups = [[], [], []]
    for section in sections:
        columns = []
        for number in range(section.start, section.end):
            line = lines[number]
            if not line.strip().startswith("|"):
                continue
            cells = split_map_cells(line)
            if cells and cells[0] in ("경로", "파일", "Path", "File"):
                columns = cells
            row = rows.get(number + 1)
            if row is None:
                continue
            if row.path in paths:
                group = 0
            elif row.path in other_paths:
                group = 1
            elif any(row.path.startswith(p + "/") for p in paths + other_paths):
                group = 2
            else:
                continue
            detail = " | ".join(f"{columns[i] if i < len(columns) else f'열{i + 1}'}: {cell}"
                                for i, cell in enumerate(cells[1:], 1))
            rendered = f"- `{row.path}` ({MAP_NAME}:{row.line}): {detail}"
            groups[group].append(rendered)
    out = [title] + boundaries + groups[0]
    extra_size = 0
    seen = set(groups[0])
    for group in groups[1:]:
        for rendered in group:
            if rendered in seen:
                continue
            size = len(rendered) + bool(extra_size)
            if extra_size + size > limit:
                out.append(f"(한도 초과. 나머지 대상 행은 {MAP_NAME}에서 직접 확인한다.)")
                return "\n".join(out)
            out.append(rendered)
            seen.add(rendered)
            extra_size += size
    if len(out) == 1 + len(boundaries):
        out.append("(대응 행 없음. 새 파일의 책임·관련 테스트를 확인하고 맵을 갱신한다.)")
    return "\n".join(out)


def feature_labels(root, paths) -> dict:
    try:
        text = (Path(root) / MAP_NAME).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    sections, _ = parse_map(text)
    funcs = {row.path: row.func for section in sections for row in section.rows if row.func}
    return {path: funcs[path] for path in paths if path in funcs}


def _map_row_values(text):
    lines = text.splitlines()
    sections, _ = parse_map(text)
    return {row.path: tuple((split_map_cells(lines[row.line - 1])[1:] + [""] * 5)[:5])
            for section in sections for row in section.rows}


def _unchanged_map_rows(root, text, paths, baseline_head, *, staged=False):
    if not isinstance(baseline_head, str) or not re.fullmatch(r"[0-9a-fA-F]{40,64}", baseline_head):
        return []

    def baseline_map():
        prefix = git_text(root, "rev-parse", "--show-prefix")
        return None if prefix is None else git_text(root, "show", f"{baseline_head}:{prefix.strip()}{MAP_NAME}")

    before, diff = host_commit.run_parallel(
        baseline_map,
        lambda: git_text(root, "diff", *(["--cached"] if staged else []), "--numstat", "-z", "--no-renames",
                         "--relative", baseline_head, "--"),
    )
    if before is None:
        return []
    old_rows, current_rows = _map_row_values(before), _map_row_values(text)
    changed = set(paths)
    candidates = []
    for record in (diff or "").split("\0"):
        fields = record.split("\t", 2)
        if len(fields) != 3:
            continue
        added, deleted, path = fields
        if (path not in changed or path not in old_rows or path not in current_rows
                or old_rows[path] != current_rows[path] or path.startswith("tests/")
                or Path(path).suffix.lower() not in (".py", ".js", ".css")
                or not added.isdigit() or not deleted.isdigit() or int(added) + int(deleted) == 0):
            continue
        target = (root / path).resolve()
        if target.is_relative_to(root) and target.is_file():
            candidates.append(dict(path=path, added=int(added), deleted=int(deleted)))
    return sorted(candidates, key=lambda item: item["path"])


def completion_map_audit(root, changed_paths=(), baseline_head=None, *, staged=False):
    root = Path(root).resolve()
    try:
        text = (root / MAP_NAME).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {"new_files": [], "stale_rows": []}
    if staged:
        indexed, (files, _) = host_commit.run_parallel(
            lambda: git_text(root, "show", ":" + MAP_NAME), lambda: list_files(root))
        text = indexed or text
    else:
        files, _ = list_files(root)
    sections, warnings = parse_map(text)
    known = set(files)
    from ..task.path_case import check_path, fold_entries
    entries = folded = None
    stale_rows = []
    rows = {row.path for section in sections for row in section.rows}
    for path in rows - known:
        target = (root / path).resolve()
        if target.is_relative_to(root) and target != root and target.exists():
            continue
        if entries is None:
            entries = _path_entries(files)
            folded = fold_entries(entries)
        status, _ = check_path(path, entries, folded=folded)
        if status not in ("case_mismatch", "ambiguous"):
            stale_rows.append(path)
    scopes = {section.folder for section in sections
              if any(Path(row.path).suffix.lower() in (".py", ".js", ".css")
                     and not row.path.startswith("tests/") for row in section.rows)}
    if isinstance(changed_paths, str):
        changed_paths = [changed_paths]
    changed_paths = [value.replace("\\", "/") for value in changed_paths if isinstance(value, str)]
    new_files = []
    for value in changed_paths:
        if not isinstance(value, str):
            continue
        path = value.replace("\\", "/")
        parts = path.split("/")
        if (not path or path.startswith("/") or any(part in ("", ".", "..") for part in parts)
                or ":" in parts[0] or path.startswith("tests/")
                or Path(path).suffix.lower() not in (".py", ".js", ".css") or path in rows):
            continue
        parent = _row_parent(path)
        if not any(parent == folder or folder != "." and parent.startswith(folder + "/") for folder in scopes):
            continue
        target = (root / Path(*parts)).resolve()
        if target.is_relative_to(root) and target.is_file():
            new_files.append(path)
    audit = {"new_files": sorted(set(new_files)), "stale_rows": sorted(set(stale_rows))}
    if warnings:
        audit["map_warnings"] = warnings
    misplaced = [{"path": row.path, "section": section.folder}
                 for section in sections for row in section.rows
                 if _row_parent(row.path) != section.folder]
    if misplaced:
        audit["misplaced_rows"] = misplaced
    unchanged = _unchanged_map_rows(root, text, changed_paths, baseline_head, staged=staged)
    if unchanged:
        audit["unchanged_rows"] = unchanged
    return audit


def view(root, *, settings=None) -> dict:
    data = load(root, settings=settings)

    def strip(node: dict) -> dict:
        if not node["dir"]:
            return node
        return {"name": node["name"], "path": node["path"], "dir": True,
                "children": [strip(child) for child in node["children"]]}

    return {"map_name": MAP_NAME, "exists": data["exists"], "warnings": data["warnings"],
            "truncated": data["truncated"], "tree": strip(data["tree"])}
