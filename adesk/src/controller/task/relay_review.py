from __future__ import annotations

from copy import deepcopy
from pathlib import Path

from ...fileio import read_json
from ...git import host_staging
from ...plan import document as plan_document
from ...identity import canonical_ai
from .outcome import REPORT_ABSENT, REPORT_FAILURE
from .wave_run import WAVE_REPORT_NAME, WAVE_RESULT_NAME


def step_summary(step, steps):
    summary = {key: step.get(key) for key in ("number", "title")}
    if steps is not None:
        summary["total"] = len(steps)
    return summary


def relay_target(task, proposal):
    return task.get("target_step") or (proposal.get("plan_progress") or {}).get("target_step")


def _base_tree(task, proposal, plan):
    if not plan or plan.get("mode") != "resume" or not plan.get("session_id"):
        return None
    step = ((proposal.get("plan_progress") or {}).get("steps") or {}).get(relay_target(task, proposal)) or {}
    snapshot = step.get("relay_snapshot") or {}
    return snapshot.get("tree") if snapshot.get("session_id") == plan["session_id"] else None


def relay_stdout_path(controller, task):
    if task.get("id") and task.get("agent_id"):
        return controller.store.runtime_dir(controller.root, task["agent_id"], task["id"]) / f"stdout_{task['id']}.log"
    return None


def wave_payload(task, steps, runtime_dir):
    keys = list(task.get("wave_steps") or ())
    if len(keys) < 2 or not steps:
        return None
    titles = {s["key"]: s for s in steps}
    facts = read_json(Path(runtime_dir) / WAVE_RESULT_NAME) if runtime_dir and task.get("wave_delegated") else None
    payload = dict(steps=[dict(number=titles[key]["number"], title=titles[key]["title"]) for key in keys if key in titles])
    if isinstance(facts, dict):
        payload.update(items=[{key: row.get(key) for key in ("step", "item", "result", "changed_files", "report_path")}
                              for row in facts.get("items") or []],
                       verification=facts.get("verification"), held_files=facts.get("held_files") or [],
                       report_path=(Path(runtime_dir) / WAVE_REPORT_NAME).as_posix())
        if facts.get("retried_step"):
            payload["retried_step"] = facts["retried_step"]
    return payload


def review_items(evidence, details):
    return (("failed_checks", [c for c in evidence.get("checks", []) if c.get("passed") is not True]),
            ("unverified", evidence.get("unverified")), ("open_issues", details.get("open_issues")),
            ("deviations", details.get("deviations")))


def build_payload(root, stdout, task, proposal, report, evidence, rejected=False, plan=None, steps=None):
    evidence = evidence or {}
    details = report.get("details") or {}
    target = relay_target(task, proposal)
    if steps is None and proposal.get("plan_path"):
        steps = plan_document.load(proposal)["steps"]
    step = next((s for s in steps or () if s["key"] == target), {})
    wave = wave_payload(task, steps, stdout.parent if stdout is not None else None)
    files = ([path for s in steps for path in s.get("files", []) if s["key"] in task["wave_steps"]] if wave
             else step.get("files", []))
    staging, tree = host_staging.review(root, list(dict.fromkeys(files)), _base_tree(task, proposal, plan),
                                        include_tree=True)
    payload = dict(status=report.get("status"), success=report.get("status") == "completed",
                   step=step_summary(step, steps),
                   commit=deepcopy(evidence.get("commit")), commit_message=report.get("commit_message") or "없음",
                   staging=staging)
    if wave:
        payload["wave"] = wave
    summary = report.get("summary") or ""
    if summary and not report.get("report_format_errors") and not summary.startswith((REPORT_FAILURE, REPORT_ABSENT)):
        payload["summary"] = summary
    for key, value in (*review_items(evidence, details), ("assertion_changes", evidence.get("assertion_changes")),
                       ("assertion_changes_truncated", evidence.get("assertion_changes_truncated")),
                       ("assertion_check_error", evidence.get("assertion_check_error")),
                       ("completion_judgment", evidence.get("completion_judgment"))):
        if value:
            payload[key] = deepcopy(value)
    if rejected:
        if report.get("report_format_errors"):
            payload["report_format_errors"] = deepcopy(report["report_format_errors"])
        question = report.get("task_question") or {}
        if payload.get("failed_checks"):
            payload["failed_checks"] = [dict(c, preexisting=c.get("preexisting") is True) for c in payload["failed_checks"]]
        reason_codes = question.get("reason_codes")
        payload.update(questions=deepcopy(question.get("questions", [])),
                       auto_resume_count=question.get("auto_resume_count", 0))
        for key in ("execution_error", "processing_errors"):
            value = report.get(key)
            if key == "processing_errors":
                if reason_codes is None:
                    value = [error for error in (value or []) if "처리 오류: " + error not in payload["questions"]]
                elif "processing_failed" in reason_codes:
                    value = None
            elif value and ("execution_failed" in reason_codes if reason_codes is not None
                            else "실행 오류: " + value in payload["questions"]):
                value = None
            if value:
                payload[key] = deepcopy(value)
        if evidence.get("commit_error"):
            payload["commit_error"] = deepcopy(evidence["commit_error"])
    judgment = evidence.get("completion_judgment") or {}
    sources = dict(report_message_id=report.get("id"),
        judgment_message_ids=list(dict.fromkeys(j["message_id"] for j in (
            judgment, report.get("assertion_judgment") or {},
            (report.get("task_question") or {}).get("assertion_judgment") or {}) if j.get("message_id"))),
        cli=canonical_ai(task["agent_id"]) if task.get("agent_id") else None,
        session_saved=bool(task.get("session_id")))
    if stdout is not None:
        if stdout.is_file():
            sources["stdout_path"] = stdout.as_posix()
        else:
            sources["stdout_unavailable"] = "실행 로그가 없거나 보관 기간 정리로 삭제되었습니다."
    else:
        sources["stdout_unavailable"] = "구현 요청의 실행 로그 위치가 없습니다."
    payload["sources"] = sources
    return payload, dict(step=target, tree=tree)
