# -*- coding: utf-8 -*-
from __future__ import annotations

import asyncio
import re

from ..fileio import normalize_rel_path
from ..message_rules import TASK_RESULTS, check_markers, marker_values, parse_markers, valid_commit_message
from ..qa import qa_list
from ..texts import server_text


CHECK_RESULTS = {"통과": (True, False), "실패": (False, False), "기존실패": (False, True)}
QUESTION_MARKERS = ("사용자질문", "테스트수정확인", "테스트수정요청")
REPORT_MISSING = "[작업결과] 표시가 없습니다. 완료·실패·질문 중 하나로 쓰세요."
CHANGE_LINE = re.compile(r"\s*-\s+(\S.*?):\s+(\S.*?)\s*")


def list_items(name, value, errors):
    items = []
    for line in (value or "").splitlines():
        if not line.strip():
            continue
        match = re.fullmatch(r"\s*-\s+(\S.*?)\s*", line)
        if not match:
            errors.append(f"[{name}]의 각 줄은 `- `로 시작하는 목록 항목이어야 합니다.")
            return []
        items.append(match[1])
    return items


def _pair_items(name, value, errors, form):
    pairs = []
    for item in list_items(name, value, errors):
        match = re.fullmatch(r"(\S.*?):\s+(\S.*)", item)
        if not match:
            errors.append(f"[{name}]의 각 줄은 `- {form}` 모양이어야 합니다.")
            return []
        pairs.append((match[1], match[2]))
    return pairs


def _change_items(value, errors, strict):
    if strict:
        pairs = _pair_items("변경설명", value, errors, "경로: 한 줄 설명")
    else:
        pairs = [match.groups() for line in (value or "").splitlines() if (match := CHANGE_LINE.fullmatch(line))]
    return [dict(path=normalize_rel_path(path), summary=summary) for path, summary in pairs]


def _check_items(value, errors):
    checks = []
    for item in list_items("검사", value, errors):
        match = re.fullmatch(r"(통과|실패|기존실패):\s+(\S.*?)(?::\s+(\S.*))?", item)
        if not match:
            errors.append("[검사]의 각 줄은 `- 통과: 이름: 내용`, `- 실패: 이름: 내용`, "
                          "`- 기존실패: 이름: 내용` 중 하나여야 합니다.")
            return []
        passed, preexisting = CHECK_RESULTS[match[1]]
        checks.append(dict(name=match[2], passed=passed, detail=match[3] or match[2], **({"preexisting": True} if preexisting else {})))
    return checks


def _qa_items(value, errors):
    qa = []
    for line in (value or "").splitlines():
        if not line.strip():
            continue
        heading = re.fullmatch(r"\s*###\s+(\S.*?)\s*", line)
        step = re.fullmatch(r"\s*-\s+(\S.*?)\s*", line)
        if heading:
            qa.append(dict(area=heading[1], steps=[]))
        elif step and qa:
            qa[-1]["steps"].append(step[1])
        else:
            errors.append("[QA]는 `### 영역` 줄 아래 `- 확인 단계` 줄로 쓰세요.")
            return []
    try:
        qa_list.validate_report(qa)
    except ValueError as err:
        errors.append(f"[QA] {err}")
        return []
    return qa


def _needs_staging_check(found, context, status, staging):
    return (context.get("git_absent") is False and status == "completed"
            and not context.get("allow_commit_fallback") and not valid_commit_message(found.get("커밋"))
            and not staging and bool(context.get("project_root")))


def _has_staged_files(root):
    from ..git import host_staging
    return bool(host_staging.staged_files(root))


def _staged_check_result(root):
    from ..git import host_commit
    try:
        return _has_staged_files(root), False
    except host_commit.GitError:
        return False, True


def _task_report(found, context, errors, staged_state=None):
    status = TASK_RESULTS.get(found.get("작업결과"), "")
    if "작업결과" not in found:
        errors.append(REPORT_MISSING)
    if "요약" not in found:
        errors.append("[요약] 표시가 없습니다. 사람이 읽는 완료 요약을 쓰세요.")
    checks = _check_items(found.get("검사"), errors)
    if context.get("git_absent") and status == "completed" and "변경설명" not in found:
        errors.append("Git 저장소가 아닌 프로젝트의 완료 보고에는 [변경설명]에 이 단계에서 바꾼 파일을 모두 쓰세요.")
    staging = list_items("스테이징", found.get("스테이징"), errors)
    if (context.get("git_absent") is False and status == "completed"
            and not context.get("allow_commit_fallback") and not valid_commit_message(found.get("커밋"))):
        if staging:
            has_staged_files, staging_failed = True, False
        elif staged_state is not None:
            has_staged_files, staging_failed = staged_state
        elif context.get("project_root"):
            has_staged_files, staging_failed = _staged_check_result(context.get("project_root"))
        else:
            has_staged_files, staging_failed = False, False
        if staging_failed:
            errors.append(server_text(None, "cli_report_staging_unavailable"))
        elif has_staged_files:
            errors.append("스테이징한 파일이 있는 Git 완료 보고에는 [커밋]에 Conventional Commits 한 줄을 쓰세요.")
    if context.get("test_required") and status != "question" and not checks:
        errors.append("테스트 옵션이 켜진 프로젝트는 [검사]에 실행한 검사 결과를 한 줄 이상 쓰세요.")
    if status != "question":
        for name in QUESTION_MARKERS:
            if name in found:
                errors.append(f"[{name}]는 [작업결과]가 질문일 때만 쓸 수 있습니다.")
    if "세션권고" in found:
        if not context.get("autonomous"):
            errors.append("중계가 있는 실행에서는 [세션권고]를 쓸 수 없습니다.")
        elif not context.get("last_step"):
            errors.append("[세션권고]는 마지막 단계에서만 쓸 수 있습니다.")
        elif status != "completed":
            errors.append("완료되지 않은 결과에는 [세션권고]를 쓸 수 없습니다.")
    return dict(
        summary=found.get("요약") or "", status=status, commit_message=found.get("커밋"), checks=checks,
        staging=staging,
        unverified=list_items("미확인", found.get("미확인"), errors),
        details=dict(files=_change_items(found.get("변경설명"), errors, context.get("git_absent") is not False),
                     deviations=list_items("계획차이", found.get("계획차이"), errors),
                     open_issues=list_items("남은문제", found.get("남은문제"), errors)),
        qa=_qa_items(found.get("QA"), errors),
        questions=list_items("테스트수정확인", found.get("테스트수정확인"), errors),
        user_questions=list_items("사용자질문", found.get("사용자질문"), errors),
        assertion_requests=[dict(test=test, reason=reason) for test, reason
                            in _pair_items("테스트수정요청", found.get("테스트수정요청"), errors, "테스트: 이유")],
        session_recommended="세션권고" in found)


def parse_task_report(text, context=None):
    parsed = parse_markers(text, task_report=True)
    context = context or {}
    errors = check_markers("task_report", parsed, context)
    report = _task_report(marker_values(parsed), context, errors)
    if errors:
        return None, errors
    return report, []


async def parse_task_report_async(text, context=None):
    parsed = parse_markers(text, task_report=True)
    context = context or {}
    errors = check_markers("task_report", parsed, context)
    found = marker_values(parsed)
    status = TASK_RESULTS.get(found.get("작업결과"), "")
    probe_errors = []
    staging = list_items("스테이징", found.get("스테이징"), probe_errors)
    staged_state = None
    if _needs_staging_check(found, context, status, staging):
        staged_state = await asyncio.to_thread(_staged_check_result, context.get("project_root"))
    report = _task_report(found, context, errors, staged_state=staged_state)
    if errors:
        return None, errors
    return report, []


def report_absent(text):
    parsed = parse_markers(text, task_report=True)
    return not parsed["markers"] and not parsed["errors"]


def task_resume_body(text):
    parsed = parse_markers(text)
    if "재개" in marker_values(parsed) and not check_markers("chat", parsed, dict(waiting_question=True, assigned_title=True, skip_delegation=True)):
        return marker_values(parsed)["재개"]
    return None


def implementation_control(text):
    parsed = parse_markers(text)
    found = marker_values(parsed)
    errors = check_markers("chat", parsed, dict(assigned_title=True, waiting_question=True, waiting_next_step=True, skip_delegation=True))
    empty = {f"[{name}] 내용이 비어 있습니다." for name in ("구현지시", "구현중지")}
    if any(error not in empty for error in errors):
        return None
    name = next((name for name in ("구현지시", "구현중지") if name in found), None)
    if name is None:
        return None
    body = found[name]
    control = dict(action="instruct" if name == "구현지시" else "stop", text=body)
    if not body:
        control.update(status="format_error", reason=f"[{name}] 내용이 비어 있습니다.")
    return control
