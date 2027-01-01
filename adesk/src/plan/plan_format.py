import json
import re
import textwrap
from pathlib import Path

DIFFICULTIES = ("mechanical", "small", "standard", "complex", "expert")
MAP_NAME = "adk/mapping.adesk.md"
_BUILTIN_LANGUAGES = ("ko", "en")
_KEY_NAMES = (
    "current_problem", "changes", "expected_outcome", "acceptance", "constraints",
    "step", "work", "read_files", "files", "keep_tests", "difficulty", "depends_on",
    "decisions", "rationale", "recommended", "required", "selected", "user_decision",
    "none", "goal", "current_work",
)


def _load_keys(folder):
    if not folder.is_dir():
        raise FileNotFoundError(f"계획서 키 폴더를 찾지 못했습니다: {folder}")
    paths = {path.stem: path for path in folder.glob("*.json") if path.is_file()}
    for language in _BUILTIN_LANGUAGES:
        if language not in paths:
            raise FileNotFoundError(f"계획서 키 파일을 찾지 못했습니다: {folder / (language + '.json')}")
    languages = (*_BUILTIN_LANGUAGES, *sorted(paths.keys() - set(_BUILTIN_LANGUAGES)))
    expected = set(_KEY_NAMES)
    catalogs, used_words = {}, {}
    for language in languages:
        path = paths[language]
        try:
            catalog = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        except json.JSONDecodeError as err:
            raise ValueError(f"{path}: 계획서 키 JSON 형식이 잘못되었습니다. ({err.lineno}줄)") from err
        if not isinstance(catalog, dict):
            raise ValueError(f"{path}: 계획서 키는 JSON 객체여야 합니다.")
        missing = ", ".join(sorted(expected - catalog.keys()))
        extra = ", ".join(sorted(catalog.keys() - expected))
        if missing or extra:
            raise ValueError(f"{path}: 계획서 키 이름이 맞지 않습니다. (누락: {missing}, 추가: {extra})")
        for name, word in catalog.items():
            if not isinstance(word, str) or not word or word.strip() != word or word.splitlines() != [word]:
                raise ValueError(f"{path}: {name}의 계획서 키 낱말이 잘못되었습니다: {word!r}")
            if word in used_words:
                other_file, other_name = used_words[word]
                raise ValueError(f"{path}: 계획서 키 낱말 {word!r}이 겹칩니다. ({name}, {other_file}: {other_name})")
            used_words[word] = (path.name, name)
        catalogs[language] = catalog
    return languages, {name: tuple(catalogs[language][name] for language in languages) for name in _KEY_NAMES}


LANGUAGES, KEYS = _load_keys(Path(__file__).resolve().parents[2] / "data" / "plan_keys")
SECTION_NAMES = ("current_problem", "changes", "expected_outcome", "acceptance", "constraints", "decisions", "rationale")
COMMON_SECTIONS = SECTION_NAMES[:5]
SUMMARY_SECTION = "current_problem"
FIELD_NAMES = ("read_files", "files", "keep_tests", "difficulty", "depends_on")
STEP_HEADING = re.compile(r"^## (?:" + "|".join(map(re.escape, KEYS["step"])) + r") ([1-9][0-9]*)[.]\s+(.+)$")
DECISION_HEADING = re.compile(r"^### (D[1-9][0-9]*)[.]\s+(.+)$")
OPTION_LINE = re.compile(r"^- ([A-Z])[.]\s+(.+)$")
_FIELDS = {word: name for name in FIELD_NAMES for word in KEYS[name]}
_FIELD_LINE = re.compile(r"- (" + "|".join(map(re.escape, _FIELDS)) + r"):\s*(.*)")
_TEXT_FIELDS = {word: name for name in ("work", "acceptance") for word in KEYS[name]}
_TEXT_LINE = re.compile(r"- (" + "|".join(map(re.escape, _TEXT_FIELDS)) + r"):(.*)")
_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})")


def key(name, language):
    return KEYS[name][LANGUAGES.index(language if language in LANGUAGES else "en")]


def key_language(name, word):
    words = KEYS[name]
    return LANGUAGES[words.index(word)] if word in words else None


def section_name(title):
    return next((name for name in SECTION_NAMES if title in KEYS[name]), None)


def step_language(line):
    match = STEP_HEADING.fullmatch(line)
    return key_language("step", line[3:match.start(1) - 1]) if match else None


def prompt_keys(language):
    return {"plan_" + name: key(name, language) for name in KEYS}


def marker_language(line, name):
    for language in LANGUAGES:
        if line.startswith(f"- {key(name, language)}:"):
            return language
    return None


def fence_step(line, fence):
    match = _FENCE.match(line)
    if fence is None:
        return bool(match), (match[1][0], len(match[1])) if match else None
    closed = (bool(match) and match[1][0] == fence[0] and len(match[1]) >= fence[1]
              and not line[match.end():].strip())
    return True, None if closed else fence


def _items(value):
    value = value.strip()
    if value in ("", "-", "[]", *KEYS["none"]):
        return []
    return [item.strip().strip("`").strip() for item in value.split(",") if item.strip()]


def _paths(value):
    items = _items(value)
    for item in items:
        from pathlib import PureWindowsPath
        if (PureWindowsPath(item).drive or item.startswith(("/", "\\"))
                or ".." in item.replace("\\", "/").split("/") or item in (".", "./")):
            raise ValueError("단계 파일은 프로젝트 안의 상대 경로여야 합니다.")
    return list(dict.fromkeys(item.replace("\\", "/") for item in items))


def _decision_line(decision, line, seen):
    match = OPTION_LINE.fullmatch(line)
    if match:
        label = match[2].strip()
        marks = [word for word in KEYS["recommended"] if word in label]
        seen.extend(key_language("recommended", word) for word in marks)
        for word in KEYS["recommended"]:
            label = label.replace(word, "")
        decision["options"].append(dict(id=match[1], label=label.strip()))
        if marks:
            if decision["recommended"] is not None:
                raise ValueError("결정의 권장안은 하나여야 합니다.")
            decision["recommended"] = match[1]
    elif line.strip() in (f"- {word}" for word in KEYS["required"]):
        seen.append(key_language("required", line.strip()[2:]))
        decision["required"] = True
    elif language := marker_language(line, "selected"):
        seen.append(language)
        decision["selected"] = line.partition(":")[2].strip() or None
    elif language := marker_language(line, "user_decision"):
        seen.append(language)
        decision["user"] = line.partition(":")[2].strip()


def parse(text):
    lines = text.lstrip("﻿").splitlines()
    document = dict(title="", steps=[], decisions=[], sections={}, language=None, mixed_keys=False)
    step, decision, section, fence, text_block = None, None, None, None, None
    section_lines, seen = [], []
    for index, line in enumerate(lines):
        code, fence = fence_step(line, fence)
        if code:
            if section is not None:
                section_lines.append(line)
            continue
        if line.startswith("## "):
            if section is not None:
                document["sections"][section] = "\n".join(section_lines).strip()
            title = line[3:].strip()
            section, section_lines = section_name(title) or title, []
            step, decision, text_block = None, None, None
            if section == "decisions":
                seen.append(key_language("decisions", title))
            match = STEP_HEADING.fullmatch(line)
            if match:
                seen.append(step_language(line))
                document["language"] = document["language"] or seen[-1]
                number = match[1]
                step = dict(number=number, key=number, title=match[2].strip(),
                            read_files=[], files=[], keep_tests=[], difficulty="", depends_on=[],
                            work="", acceptance="")
                document["steps"].append(step)
            continue
        if section is not None:
            section_lines.append(line)
        if not document["title"] and line.startswith("# "):
            document["title"] = line[2:].strip()
        if step is not None:
            if text_block is not None and line[:1] in (" ", "\t") and line.strip():
                text_block[1].append(line)
                step[text_block[0]] = textwrap.dedent("\n".join(text_block[1])).strip()
                continue
            text_block = None
            match = _TEXT_LINE.fullmatch(line)
            if match:
                field = _TEXT_FIELDS[match[1]]
                step[field] = match[2].strip()
                text_block = None if step[field] else (field, [])
                continue
            match = _FIELD_LINE.fullmatch(line)
            if match:
                field, value = _FIELDS[match[1]], match[2].strip()
                seen.append(key_language(field, match[1]))
                step[field] = (_paths(value) if field in ("read_files", "files", "keep_tests")
                               else _items(value) if field == "depends_on" else value)
        if section != "decisions":
            continue
        match = DECISION_HEADING.fullmatch(line)
        if match:
            decision = dict(id=match[1], question=match[2].strip(), required=False,
                            options=[], recommended=None, selected=None)
            document["decisions"].append(decision)
        elif decision is not None:
            _decision_line(decision, line, seen)
    if section is not None:
        document["sections"][section] = "\n".join(section_lines).strip()
    document["mixed_keys"] = len(set(seen)) > 1
    if not document["title"] or not document["steps"]:
        raise ValueError("계획에 # 제목과 ## 단계 N. 제목이 필요합니다.")
    numbers = [step["number"] for step in document["steps"]]
    if len(set(numbers)) != len(numbers):
        raise ValueError("계획 단계 번호가 중복됩니다.")
    graph = {step["number"]: step["depends_on"] for step in document["steps"]}
    visited, active = set(), set()
    def visit(number):
        if number not in graph or number in active:
            raise ValueError("선행 단계가 없거나 순환합니다.")
        if number in visited:
            return
        active.add(number)
        for dependency in graph[number]:
            visit(dependency)
        active.remove(number)
        visited.add(number)
    for step in document["steps"]:
        if not step["difficulty"]:
            raise ValueError(f"단계 {step['number']}의 - 난이도:는 필수입니다.")
        if step["difficulty"] not in DIFFICULTIES:
            raise ValueError("단계 난이도는 mechanical·small·standard·complex·expert 중 하나여야 합니다.")
        visit(step["number"])
    ids = [decision["id"] for decision in document["decisions"]]
    if len(set(ids)) != len(ids):
        raise ValueError("결정 키가 중복됩니다.")
    for decision in document["decisions"]:
        options = [option["id"] for option in decision["options"]]
        confirmed = decision["selected"] is not None or bool(decision.get("user"))
        if len(set(options)) != len(options) or (not confirmed and (
                not options or decision["recommended"] not in options)):
            raise ValueError("결정에는 중복 없는 선택지와 권장안이 필요합니다.")
        if decision["selected"] is not None:
            decision.pop("user", None)
        elif decision.get("user") in options:
            decision["selected"] = decision.pop("user")
            decision["from_user"] = True
        if decision["selected"] is not None and options and decision["selected"] not in options:
            raise ValueError("결정 선택이 선택지에 없습니다.")
    return document
