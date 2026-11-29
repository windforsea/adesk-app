from __future__ import annotations

from ..identity import validate_agent_id as _validate_agent_id
from ..qa import qa_list


def normalize_report(report):
    from copy import deepcopy
    defaults = dict(summary="", status="", commit_message=None, staging=[], checks=[], unverified=[],
                    details={}, qa=[], questions=[], user_questions=[], assertion_requests=[],
                    session_recommended=False)
    value = {key: deepcopy(report.get(key, default)) for key, default in defaults.items()}
    if isinstance(value["details"], dict):
        value["details"] = {key: value["details"].get(key, []) for key in ("files", "deviations", "open_issues")}
    if isinstance(value["qa"], list):
        value["qa"] = [{key: item.get(key) for key in ("area", "steps")} if isinstance(item, dict) else item
                       for item in value["qa"]]
    return value


def validate_assertion_evidence(evidence: dict) -> None:
    if "assertion_changes" in evidence:
        items = evidence["assertion_changes"]
        if not isinstance(items, list) or len(items) > 40:
            raise ValueError("assertion_changes는 최대 40개의 객체 배열이어야 합니다.")
        for item in items:
            if (not isinstance(item, dict) or not isinstance(item.get("path"), str) or not item["path"]
                    or item.get("sign") not in ("-", "+") or type(item.get("line")) is not int or item["line"] < 1
                    or not isinstance(item.get("text"), str) or type(item.get("pre_existing")) is not bool):
                raise ValueError("assertion_changes 항목의 경로·부호·줄·본문·작업 전 변경 표시가 유효하지 않습니다.")
    if "assertion_changes_truncated" in evidence:
        count = evidence["assertion_changes_truncated"]
        if type(count) is not int or count < 0:
            raise ValueError("assertion_changes_truncated는 0 이상의 정수여야 합니다.")
    error = evidence.get("assertion_check_error")
    if error is not None and (not isinstance(error, str) or not error.strip() or "\n" in error or "\r" in error):
        raise ValueError("assertion_check_error는 한 줄 문자열 또는 null이어야 합니다.")


def _validate_evidence(evidence: dict) -> dict:
    if not isinstance(evidence, dict):
        raise ValueError("evidence는 객체여야 합니다.")
    for key in ("changed_files", "checks", "unverified", "commit"):
        if key not in evidence:
            raise ValueError(f"evidence에 {key} 필드가 필요합니다.")

    changed_files = evidence["changed_files"]
    if not isinstance(changed_files, list) or any(not isinstance(f, str) for f in changed_files):
        raise ValueError("changed_files는 문자열 리스트여야 합니다.")

    checks = evidence["checks"]
    if not isinstance(checks, list):
        raise ValueError("evidence의 checks는 리스트여야 합니다.")
    for item in checks:
        if not isinstance(item, dict):
            raise ValueError("checks 항목은 객체여야 합니다.")
        for field in ("name", "passed", "detail"):
            if field not in item:
                raise ValueError(f"checks 항목에 {field} 필드가 필요합니다.")
        if not isinstance(item["name"], str) or not item["name"].strip():
            raise ValueError("check name은 비어 있지 않은 문자열이어야 합니다.")
        if type(item["passed"]) is not bool:
            raise ValueError("check passed는 bool이어야 합니다.")
        if "preexisting" in item and type(item["preexisting"]) is not bool:
            raise ValueError("check preexisting은 bool이어야 합니다.")
        if not isinstance(item["detail"], str):
            raise ValueError("check detail은 문자열이어야 합니다.")

    unverified = evidence["unverified"]
    if not isinstance(unverified, list) or any(not isinstance(u, str) for u in unverified):
        raise ValueError("unverified는 문자열 리스트여야 합니다.")

    commit = evidence["commit"]
    if commit is not None and not isinstance(commit, str):
        raise ValueError("commit은 문자열 또는 null이어야 합니다.")

    validate_assertion_evidence(evidence)
    return evidence


def report_format_error(report: dict, approved_checks: list[str]) -> str | None:
    report = normalize_report(report)
    if not isinstance(report.get("summary"), str) or not report["summary"].strip():
        return "완료 요약이 빠졌거나 올바른 문자열이 아닙니다."
    if report.get("status") not in ("", "completed", "failed", "question"):
        return "status는 completed·failed·question이어야 합니다."
    requests = report["assertion_requests"]
    if not isinstance(requests, list) or any(
            not isinstance(item, dict) or any(not isinstance(item.get(key), str)
            for key in ("test", "reason")) for item in requests):
        return "assertion_requests는 test·reason 문자열이 있는 객체 목록이어야 합니다."
    if requests and report["status"] != "question":
        return "assertion_requests는 status=question일 때만 허용합니다."
    for key in ("questions", "user_questions"):
        questions = report[key]
        if not isinstance(questions, list) or any(not isinstance(item, str) or not item.strip()
                or len(item.splitlines()) != 1 for item in questions):
            return f"{key}는 비어 있지 않은 한 줄 문자열 목록이어야 합니다."
    try:
        _validate_evidence(dict(changed_files=[], commit=None, checks=report["checks"], unverified=report["unverified"]))
        qa_list.validate_report(report["qa"])
    except ValueError as err:
        return str(err)
    details = report.get("details")
    if not isinstance(details, dict) or not {"files", "deviations", "open_issues"} <= set(details):
        return "details는 files·deviations·open_issues가 있는 객체여야 합니다."
    if not isinstance(details["files"], list):
        return "details.files는 path·summary 객체 목록이어야 합니다."
    for item in details["files"]:
        if not isinstance(item, dict) or "path" not in item:
            return "details.files 항목에는 path·summary가 필요합니다."
        for key in ("path",):
            value = item[key]
            if not isinstance(value, str) or not value.strip() or len(value.splitlines()) != 1:
                return f"details.files의 {key}는 비어 있지 않은 한 줄 문자열이어야 합니다."
    for key in ("deviations", "open_issues"):
        if not isinstance(details[key], list) or any(
                not isinstance(item, str) or not item.strip() for item in details[key]):
            return f"details.{key}는 비어 있지 않은 문자열 목록이어야 합니다."
    return None
