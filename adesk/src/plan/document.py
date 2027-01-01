from ..texts import server_text
from ..fileio import atomic_text
from .plan_format import (COMMON_SECTIONS, DECISION_HEADING, KEYS, OPTION_LINE, STEP_HEADING, SUMMARY_SECTION,
                          fence_step, key, marker_language, parse, section_name, step_language)


class SelectionMismatch(ValueError):
    pass


def _decision_lines(content):
    decision, in_decisions, fence = None, False, None
    for index, line in enumerate(content.splitlines(keepends=True)):
        stripped = line.rstrip("\r\n").lstrip("\ufeff")
        code, fence = fence_step(stripped, fence)
        if code:
            continue
        if stripped.startswith("## "):
            in_decisions = section_name(stripped[3:].strip()) == "decisions"
            decision = None
        elif in_decisions and (match := DECISION_HEADING.fullmatch(stripped)):
            decision = match[1]
        yield index, decision, stripped


def _line_ranges(lines):
    sections = {}
    current, start, fence = None, None, None
    for lineno, raw in enumerate(lines, start=1):
        stripped = raw.rstrip("\r\n")
        code, fence = fence_step(stripped, fence)
        if code:
            continue
        if stripped.startswith("## "):
            if current is not None:
                sections[current] = (start, lineno - 1)
            current = stripped[3:].strip()
            start = lineno
    if current is not None:
        sections[current] = (start, len(lines))
    return sections


class _Sections:
    def __init__(self, content):
        self.lines = str(content or "").lstrip(chr(0xFEFF)).splitlines()
        self.ranges = _line_ranges(self.lines)
        self.titles = {name: title for title in self.ranges if (name := section_name(title))}
        self.steps = []
        self.language = None
        for title, span in self.ranges.items():
            if match := STEP_HEADING.fullmatch(f"## {title}"):
                if not self.steps:
                    self.language = step_language(f"## {title}")
                self.steps.append((match[1], span))


def load_for_execution(proposal):
    raw = text(proposal)
    return parse(raw), _Sections(raw)


def _range_line(source, step):
    sections, titles, language = source.ranges, source.titles, source.language
    common_spans = [sections[titles[name]] for name in COMMON_SECTIONS if name in titles]
    step_ranges = source.steps
    if step not in (None, "", "전체"):
        targets = {str(number) for number in step} if isinstance(step, (list, tuple)) else {str(step)}
        selected_steps = [(num, span) for num, span in step_ranges if num in targets]
    else:
        selected_steps = step_ranges
    if not common_spans or not selected_steps:
        return ""
    common_start = min(s for s, _ in common_spans)
    common_end = max(e for _, e in common_spans)
    labels = "·".join(titles.get(name) or key(name, language) for name in COMMON_SECTIONS)
    parts = [f"공통 절({labels}) 줄 {common_start}-{common_end}"]
    parts.extend(f"단계 {num} 줄 {start}-{end}" for num, (start, end) in selected_steps)
    if "decisions" in titles:
        dec_start, dec_end = sections[titles["decisions"]]
        parts.append(f"결정 줄 {dec_start}-{dec_end}")
    return f"읽을 범위: {', '.join(parts)}. 그 밖의 절(근거·진행 기록·인계 등)은 필요할 때만 읽는다."


def proposal_sections(proposal):
    try:
        return _Sections(text(proposal))
    except (OSError, ValueError, KeyError, TypeError):
        return _Sections("")


def step_section(proposal, number, *, sections=None):
    source = sections or proposal_sections(proposal)
    for num, (start, end) in source.steps:
        if num == str(number):
            return "\n".join(source.lines[start - 1:end])
    return ""


def reading_range_guide(proposal, step=None, *, sections=None):
    return _range_line(sections or proposal_sections(proposal), step)


def read(root, relative):
    from .sources import validate_plan_path
    path = validate_plan_path(root, relative)
    data = path.read_bytes()
    return parse(data.decode("utf-8", errors="replace")), data


def load(proposal):
    return read(proposal["project_root"], proposal["plan_path"])[0]


def title_or_path(proposal):
    try:
        return load(proposal)["title"] or proposal["plan_path"]
    except (KeyError, OSError, ValueError):
        return proposal.get("plan_path", "")


def text(proposal):
    from .sources import validate_plan_path
    return validate_plan_path(proposal["project_root"], proposal["plan_path"]).read_text(encoding="utf-8", errors="replace")


def writing_language(document, *, settings=None):
    if document.get("mixed_keys"):
        raise ValueError(server_text(settings, "plan_keys_mixed"))
    return document.get("language") or "ko"


def _answer(decision):
    if decision.get("user"):
        return {"user": " ".join(decision["user"].split())}
    return decision["selected"]


def _locked(decision):
    return not decision["options"] or (decision["selected"] and not decision.get("from_user"))


def validate_selections(document, selections, *, settings=None):
    if not isinstance(selections, dict):
        raise ValueError(server_text(settings, "plan_review_selections_type"))
    decisions = {d["id"]: d for d in document["decisions"]}
    for decision_id, value in selections.items():
        if decision_id not in decisions:
            raise SelectionMismatch(server_text(settings, "plan_decision_unknown"))
        decision = decisions[decision_id]
        if isinstance(value, dict):
            if set(value) != {"user"} or not isinstance(value["user"], str) or not value["user"].strip():
                raise ValueError(server_text(settings, "plan_decision_user_text_required"))
            value = {"user": " ".join(value["user"].split())}
        confirmed = _answer(decision)
        if _locked(decision) and value != confirmed:
            raise SelectionMismatch(server_text(settings, "plan_decision_confirmed_locked"))
        if not isinstance(value, dict) and value != confirmed and value not in [o["id"] for o in decision["options"]]:
            raise SelectionMismatch(server_text(settings, "plan_decision_unknown"))
    if decisions:
        writing_language(document, settings=settings)


def queued_fallbacks(proposal, saved):
    result = dict(saved or {})
    for decision in load(proposal)["decisions"]:
        if _answer(decision):
            result.pop(decision["id"], None)
    return result


def _choices(document, selections):
    validate_selections(document, selections)
    choices = {}
    for decision in document["decisions"]:
        value = selections.get(decision["id"]) or _answer(decision) or decision["recommended"]
        if isinstance(value, dict):
            text = " ".join(value["user"].split())
            value = text if any(o["id"] == text for o in decision["options"]) else {"user": text}
        choices[decision["id"]] = value
    return choices


def record_selections(proposal, selections):
    document, data = read(proposal["project_root"], proposal["plan_path"])
    _write_choices(proposal, document, data, _choices(document, selections), reserve=False)


def reserve_selections(proposal, document, data, selections):
    choices = _choices(document, selections)
    editable = {}
    for decision in document["decisions"]:
        if not _locked(decision):
            answer = choices[decision["id"]]
            editable[decision["id"]] = answer if isinstance(answer, dict) else {"user": answer}
    undo = _write_choices(proposal, document, data, editable, reserve=True)
    return choices, undo


def _write_choices(proposal, document, data, choices, *, reserve):
    if not choices:
        return
    language = writing_language(document)
    user_key, selected_key = key("user_decision", language), key("selected", language)
    content = data.decode("utf-8")
    newline = "\r\n" if "\r\n" in content else "\n"
    lines = content.splitlines(keepends=True)
    decision = None
    insertions, removals = [], set()
    user_lines = {}
    for index, decision_id, stripped in _decision_lines(content):
        if decision_id not in choices:
            decision_id = None
        if decision_id != decision:
            if decision is not None:
                insertions.append((index, decision))
            decision = decision_id
        elif not reserve and decision is not None and marker_language(stripped, "selected"):
            removals.add(index)
        elif decision is not None and marker_language(stripped, "user_decision"):
            user_lines.setdefault(decision, index)
            if user_lines[decision] != index or not isinstance(choices[decision], dict):
                removals.add(index)
        elif not reserve and decision is not None and (option := OPTION_LINE.fullmatch(stripped)):
            if option[1] != choices[decision]:
                removals.add(index)
            else:
                for word in KEYS["recommended"]:
                    lines[index] = lines[index].replace(word, "")
    if decision is not None:
        insertions.append((len(lines), decision))
    for index, decision_id in reversed(insertions):
        choice = choices[decision_id]
        if isinstance(choice, dict):
            value = choice["user"]
            if decision_id in user_lines:
                position = user_lines[decision_id]
                line = lines[position]
                ending = line[len(line.rstrip("\r\n")):]
                lines[position] = f"{line.partition(':')[0]}: {value}{ending}"
                continue
            record = f"- {user_key}: {value}{newline}"
        else:
            record = f"- {selected_key}: {choice}{newline}"
        if index and not lines[index - 1].endswith(("\n", "\r")):
            lines[index - 1] += newline
        lines.insert(index, record)
        removals = {i + (i >= index) for i in removals}
    updated_text = "".join(line for index, line in enumerate(lines) if index not in removals)
    _replace_plan(proposal, data, updated_text)
    if reserve and updated_text != content:
        return lambda: _replace_plan(proposal, updated_text.encode("utf-8"), content)


def _replace_plan(proposal, expected, text):
    from .sources import validate_plan_path

    def check():
        path = validate_plan_path(proposal["project_root"], proposal["plan_path"])
        if path.read_bytes() != expected:
            raise ValueError(server_text(None, "plan_decision_file_changed"))
        return path

    path = check()
    if text.encode("utf-8") != expected:
        atomic_text(path, text, before_replace=check)
