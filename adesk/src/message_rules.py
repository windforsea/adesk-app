# -*- coding: utf-8 -*-
from __future__ import annotations

from bisect import bisect_left
import re
import time
import unicodedata
from typing import Any, Dict

from .conversation.basics import is_completed_reply
from .conversation.delegation_rules import parse_delegation_marker
from .conversation.schedule_rules import parse_schedule_marker
from .plan.plan_format import fence_step


MARKER_RULES = {
    "chat": {
        "신청": "path", "작업할단계": "step", "계획종료": None,
        "재개": "body", "구현지시": "body", "구현중지": "body", "대화방제목": "title",
        "단계수락": None, "세션권고": None, "위임": "delegation", "위임중지": "body", "허브전송": "body",
        "워크트리": "worktree", "예약호출": "schedule", "예약취소": "body",
    },
    "review": {"구현지시": "body", "구현중지": "body"},
    "completion_relay": {"작업할단계": "step", "계획종료": None, "단계수락": None, "재개": "body", "구현지시": "body",
                         "세션권고": None, "커밋": "commit", "스테이징": "staging", "예약호출": "schedule"},
    "question_relay": {"작업할단계": "step", "계획종료": None, "재개": "body", "스테이징": "staging"},
    "rejected_relay": {"작업할단계": "step", "계획종료": None, "재개": "body", "스테이징": "staging"},
    "board_preparation": {},
    "user_accept_relay": {},
    "discussion": {"세션권고": None},
    "discussion_title": {"대화방제목": "title"},
    "plan_queue_check": {"계획점검": "plan_check"},
    "task_report": {
        "스테이징": "staging", "작업결과": "result", "요약": "text", "검사": "checks", "커밋": "line", "미확인": "list",
        "변경설명": "files", "계획차이": "list", "남은문제": "list", "QA": "qa",
        "사용자질문": "list", "세션권고": None,
    },
}
TASK_RESULTS = {"완료": "completed", "실패": "failed", "질문": "question"}
PLAN_CHECK_ACTIONS = {"시작": "start", "재승인": "reapproval"}
WORKTREE_KINDS = {"새작업": "new", "기존연결": "linked", "원격검토": "remote"}
MULTIPLE_MARKERS = {"위임", "위임중지", "예약호출", "예약취소"}


def _marker_types():
    return dict({name: value for rules in MARKER_RULES.values() for name, value in rules.items()}, **{name: "obsolete" for name in ("다시할단계", "되돌릴단계", "이전시도", "앱실행")})


def _marker_mask(text):
    masked, fence = [], None
    for line in text.splitlines(keepends=True):
        code, fence = fence_step(line, fence)
        ignored = code or line.lstrip().startswith(">")
        masked.append(re.sub(r"[^\r\n]", " ", line) if ignored else line)
    result = "".join(masked)
    result = re.sub(r"(?<!`)(`+)(?!`)([^\r\n]*?)(?<!`)\1(?!`)",
                    lambda m: re.sub(r"[^\r\n]", " ", m[0]), result)
    return result, fence is not None


_QUOTED_RECOMMENDATION_RE = re.compile(r"(?m)^([^\S\r\n]*)`(\[세션권고\])`(?=\s*\Z)")
_CANDIDATE_RE = re.compile(r"[\[［](/?)([^\[\]［］\r\n]+)[\]］]")


def parse_markers(text, task_report=False):
    text = text if isinstance(text, str) else ""
    masked, unclosed_fence = _marker_mask(text)
    if not task_report and not unclosed_fence and _QUOTED_RECOMMENDATION_RE.search(text):
        text = _QUOTED_RECOMMENDATION_RE.sub(r"\1\2", text)
        masked, unclosed_fence = _marker_mask(text)
    types = _marker_types()
    candidates = list(_CANDIDATE_RE.finditer(masked))
    closes = {}
    for match in candidates:
        if match[1]:
            name = re.sub(r"\s", "", match[2])
            if name in types and match[0] == f"[/{name}]":
                closes.setdefault(name, []).append(match.start())
    report_starts = None
    report_at_pos = None
    if task_report:
        names = "|".join(re.escape(n) for n in MARKER_RULES["task_report"])
        report_starts = [m.start() for m in re.finditer(r"(?m)^[^\S\r\n]*\[(?:" + names + r")\]", masked)]
        report_at_pos = re.compile(r"[^\S\r\n]*\[(?:" + names + r")\]")
    markers, errors, spans = [], [], []
    cursor, alone_at = 0, -1
    for match in candidates:
        if match.start() < cursor:
            continue
        name = re.sub(r"\s", "", match[2])
        if name not in types:
            continue
        token = match[0]
        canonical = f"[{'/' if match[1] else ''}{name}]"
        linked = masked.startswith("(", match.end())
        if token != canonical or linked:
            errors.append(f"[{name}] 표시 형식이 올바르지 않습니다.")
            spans.append((match.start(), match.end()))
            continue
        if match[1]:
            errors.append(f"[{name}] 여는 표시가 없습니다.")
            spans.append((match.start(), match.end()))
            continue
        if types[name] is None:
            start = text.rfind("\n", 0, match.start()) + 1
            end = text.find("\n", match.end())
            end = len(text) if end < 0 else end
            if text[start:end].strip() != token:
                errors.append(f"[{name}] 표시는 다른 글과 같은 줄에 쓸 수 없습니다.")
                spans.append((match.start(), match.end()))
                continue
            value, cursor = None, match.end()
            alone_at = match.start() if alone_at < 0 else alone_at
        else:
            close = f"[/{name}]"
            positions = closes.get(name)
            if positions:
                idx = bisect_left(positions, match.end())
                end = positions[idx] if idx < len(positions) else -1
            else:
                end = -1
            if end < 0:
                start = text.rfind("\n", 0, match.start()) + 1
                if not task_report or name not in MARKER_RULES["task_report"] or text[start:match.start()].strip():
                    errors.append(f"[{name}] 닫는 표시가 없습니다.")
                    spans.append((match.start(), match.end()))
                    continue
                if report_at_pos.match(masked, match.end()):
                    following = match.end()
                else:
                    idx = bisect_left(report_starts, match.end())
                    following = report_starts[idx] if idx < len(report_starts) else -1
                if unclosed_fence and following < 0:
                    errors.append(f"[{name}] 닫는 표시가 없습니다.")
                    spans.append((match.start(), match.end()))
                    continue
                end = following if following >= 0 else len(text)
                value, cursor = text[match.end():end].strip(), end
            else:
                value, cursor = text[match.end():end].strip(), end + len(close)
        markers.append(dict(name=name, value=value, order=len(markers), text=text[match.start():cursor]))
        spans.append((match.start(), cursor))
    alone = next((m for m in markers if m["value"] is None), None)
    body, cursor, trailing = [], 0, False
    for start, end in spans + [(len(text), len(text))]:
        body.append(text[cursor:start])
        trailing = trailing or (alone is not None and cursor > alone_at and bool(text[cursor:start].strip()))
        cursor = end
    if trailing:
        errors.append(f"[{alone['name']}] 표시 뒤에 본문이 있습니다. 내용 없는 표시는 답변 끝에 쓰세요.")
    return dict(body="".join(body).strip(), markers=markers, errors=errors)


def valid_commit_message(message):
    from .git.host_commit import validate_message
    try:
        validate_message(message)
    except ValueError:
        return False
    return True


def step_numbers(value):
    numbers = [part.strip() for part in value.split(",")]
    if len(set(numbers)) != len(numbers) or not all(re.fullmatch(r"[1-9][0-9]*", n) for n in numbers):
        return []
    return numbers


def check_markers(kind, parsed, context=None):
    context = context or {}
    rules, errors, found = MARKER_RULES[kind], list(parsed["errors"]), {}
    excluded = context.get("excluded_markers", ())
    schedules = []
    now = context["now"] if "now" in context else time.time()
    for marker in parsed["markers"]:
        name, value = marker["name"], marker["value"]
        if name in found and name not in MULTIPLE_MARKERS:
            errors.append(f"[{name}] 표시가 두 번 있습니다. 하나로 합치세요.")
        found[name] = value
        if name not in rules or name in excluded:
            errors.append(f"이번 호출에는 [{name}] 표시를 쓸 수 없습니다.")
            continue
        value_kind = rules[name]
        if value_kind == "staging":
            from .git.host_staging import validate_marker
            validate_marker(value, context.get("project_root"), errors)
        if value_kind == "path" and not re.fullmatch(r"adk/plans/[^/\\\r\n]+[.]md", value):
            errors.append("[신청]에는 adk/plans/<이름>.md 경로만 쓰세요.")
        elif value_kind == "schedule":
            try:
                schedules.append(parse_schedule_marker(value, now=now, active_proposal_id=context.get("active_proposal_id"),
                                                       work_root=context.get("work_root")))
            except ValueError as error:
                errors.append(str(error))
        elif name == "예약취소" and value not in context.get("scheduled_ids", ()):
            errors.append("[예약취소] 대기 중인 예약 ID를 쓰세요.")
        elif value_kind == "delegation":
            if not context.get("skip_delegation"):
                _, del_err = parse_delegation_marker(value, context)
                if del_err:
                    errors.append(del_err)
        elif value_kind == "step":
            numbers = step_numbers(value)
            if not numbers or len(numbers) > 1 and "재개" not in marker_values(parsed):
                errors.append(f"[{name}]에는 양의 정수를 쓰세요. 재개할 때만 여러 번호를 중복 없이 쉼표로 나눌 수 있습니다.")
            elif context.get("step_numbers") is not None:
                errors.extend("지금 계획서에 없는 단계 번호입니다: " + n for n in numbers if n not in context["step_numbers"])
        elif value_kind == "body" and not value:
            errors.append(f"[{name}] 내용이 비어 있습니다.")
        elif value_kind == "title" and (not 1 <= len(value) <= 80 or any(unicodedata.category(c) == "Cc" for c in value)):
            errors.append("[대화방제목]에는 제어문자 없이 1~80자 제목을 쓰세요.")
        elif value_kind == "commit" and (len(value.splitlines()) != 1 or not valid_commit_message(value)):
            errors.append("[커밋]에는 Conventional Commits 한 줄을 쓰세요.")
        elif value_kind == "line" and (not value or len(value.splitlines()) != 1):
            errors.append(f"[{name}]에는 비어 있지 않은 한 줄을 쓰세요.")
        elif value_kind == "result" and value not in TASK_RESULTS:
            errors.append("[작업결과]에는 완료·실패·질문 중 하나만 쓰세요.")
        elif value_kind == "worktree" and worktree_request(value) is None:
            errors.append("[워크트리] 첫 줄에는 새작업·기존연결·원격검토 중 하나만 쓰세요.")
        elif value_kind == "plan_check" and plan_check_result(value) is None:
            errors.append("[계획점검] 첫 줄에는 시작 또는 재승인 중 하나만 쓰세요.")
        elif value_kind == "text" and not value:
            errors.append(f"[{name}]이 비어 있습니다.")
    for first, second in (("신청", "재개"), ("신청", "구현지시"), ("신청", "구현중지"),
                          ("신청", "단계수락"), ("재개", "단계수락"), ("재개", "계획종료"), ("구현지시", "구현중지")):
        if first in found and second in found:
            errors.append(f"[{first}]과 [{second}]는 함께 쓸 수 없습니다.")
    if "예약호출" in found:
        errors.extend(_schedule_errors(kind, found, context))
    if kind == "chat" and "단계수락" in found and not context.get("waiting_next_step"):
        errors.append("[단계수락]를 처리할 대기 작업이 없습니다.")
    if "대화방제목" in found and not context.get("assigned_title"):
        errors.append("제목을 맡은 답에서만 [대화방제목]을 쓸 수 있습니다.")
    if kind == "completion_relay":
        if "단계수락" in found and context.get("completed") is False:
            errors.append("완료되지 않은 결과에는 [단계수락]을 쓸 수 없습니다.")
        if not {"단계수락", "재개", "세션권고", "계획종료", "작업할단계"}.intersection(found) and not parsed["body"]:
            errors.append("다음 표시가 없으면 본문이 필요합니다.")
        if "구현지시" in found:
            errors.extend(_next_directive_errors(found, context))
    if kind in ("question_relay", "rejected_relay"):
        if "재개" in found and not context.get("automatic_resume"):
            errors.append("자동 재개가 허용되지 않았습니다.")
        if not {"재개", "작업할단계", "계획종료"}.intersection(found) and not parsed["body"]:
            errors.append("재개 표시가 없으면 본문이 필요합니다.")
    if kind == "plan_queue_check" and "계획점검" not in found:
        errors.append("점검 호출에는 [계획점검] 표시가 필요합니다.")
    if schedules and not errors:
        parsed["schedule_requests"] = schedules
    return errors


def _schedule_errors(kind, found, context):
    if kind == "chat":
        conflicts = ("신청", "재개", "구현지시", "구현중지", "계획종료", "단계수락", "위임", "위임중지", "워크트리")
    elif kind == "completion_relay":
        if "단계수락" not in found:
            return ["완료 중계의 [예약호출]은 [단계수락]과 함께 쓰세요."]
        conflicts = ("재개", "계획종료", "작업할단계") if context.get("last_step") else ("재개", "계획종료")
    else:
        return []
    return [f"[예약호출]과 [{name}]는 함께 쓸 수 없습니다." for name in conflicts if name in found]


def _next_directive_errors(found, context):
    if "재개" in found:
        return ["완료 중계의 [구현지시]는 다음 단계에 전달합니다. 현재 단계에서 고칠 내용은 [구현지시] 없이 [재개]에 모아 쓰세요."]
    if "단계수락" not in found:
        return ["완료 중계의 [구현지시]는 [단계수락]과 함께 써야 다음 단계에 전달됩니다."]
    target = found.get("작업할단계") or context.get("next_step_number")
    if "계획종료" in found or not target:
        return ["다음 단계가 없어 [구현지시]를 전달할 대상이 없습니다. 지시를 빼거나 다음 단계를 정하세요."]
    return []


def _first_line_marker(value, mapping, head_key, body_key):
    lines = (value or "").strip().splitlines()
    head = mapping.get(lines[0].strip()) if lines else None
    if head is None:
        return None
    return {head_key: head, body_key: "\n".join(lines[1:]).strip()}


def worktree_request(value):
    return _first_line_marker(value, WORKTREE_KINDS, "kind", "task")


def plan_check_result(value):
    return _first_line_marker(value, PLAN_CHECK_ACTIONS, "action", "detail")


def marker_values(parsed):
    return {marker["name"]: marker["value"] for marker in parsed["markers"]}


def submission_path(text):
    parsed = parse_markers(text)
    return None if check_markers("chat", parsed, {"assigned_title": True, "skip_delegation": True}) else marker_values(parsed).get("신청")


def resubmit_options(text):
    parsed = parse_markers(text)
    if "신청" not in marker_values(parsed):
        return None, None
    return _step_options(parsed)


def step_options(text):
    return _step_options(parse_markers(text))


def _step_options(parsed):
    errors = check_markers("chat", parsed, dict(waiting_question=True, waiting_next_step=True,
                                               assigned_title=True, skip_delegation=True))
    if errors:
        return None, errors[0]
    number = marker_values(parsed).get("작업할단계")
    return (dict(requested_step=",".join(step_numbers(number))) if number else None), None


def recommends_new_session(text):
    parsed = parse_markers(text)
    return not parsed["errors"] and "세션권고" in marker_values(parsed)


def marker_list(kind, exclude=()):
    rules = {name: value for name, value in MARKER_RULES[kind].items() if name not in exclude}
    closed = " ".join(f"`[{name}]`" for name, value in rules.items() if value is not None)
    alone = " ".join(f"`[{name}]`" for name, value in rules.items() if value is None)
    return f"닫기: {closed or '없음'} · 단독: {alone or '없음'}"


def marker_list_line(kind, exclude=()):
    return "이번 호출의 표시 목록: " + marker_list(kind, exclude)


def is_human_message(message: Dict[str, Any]) -> bool:
    return ("ai_message" not in message and not message.get("remote")
            and "forwarded_from" not in message and message.get("request_id") is None
            and message.get("purpose") != "task_relay_progress")


def is_final_reply(message: Dict[str, Any]) -> bool:
    return ("ai_message" not in message and is_completed_reply(message)
            and not message.get("deleted_at") and not is_human_message(message)
            and (message.get("remote") or {}).get("kind") != "human"
            and message.get("sender") != "ADesk")


def is_request_answer(message: Dict[str, Any], request_id: Any) -> bool:
    return (message.get("request_id") == request_id and not message.get("progress")
            and not message.get("system_notice"))
