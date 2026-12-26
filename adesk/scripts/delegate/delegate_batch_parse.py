from __future__ import annotations

from pathlib import Path, PurePosixPath
import sys

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from adesk.src.fileio import normalize_rel_path
from adesk.src.identity import CLI_PROVIDERS
from adesk.src.task import delegation_states

ACTIONS = {
    delegation_states.ITEM_DONE: "보고 원문을 읽고 항목 diff 검토 후 최종 검증",
    delegation_states.ITEM_BOUNDARY_VIOLATION: "병렬 항목·보호 경로·삭제 위반 검토 또는 실패 보고",
    delegation_states.ITEM_RUN_ERROR: "직접 수행 또는 실패 보고",
    delegation_states.ITEM_SKIPPED: "앞선 중단 원인을 판단",
}


norm = normalize_rel_path


def in_files(path, files):
    return any(norm(f).rstrip("/") in ("", ".") or path == norm(f).rstrip("/") or
               path.startswith(norm(f).rstrip("/") + "/") for f in files)


def validate_plan(plan):
    errors = []
    if not isinstance(plan, dict):
        return ["위임 입력은 JSON 객체여야 합니다."]
    if type(plan.get("version")) is not int or plan["version"] != 1:
        errors.append("version은 1이어야 합니다.")
    for field in ("task_id", "delegator"):
        if not isinstance(plan.get(field), str) or not plan[field].strip():
            errors.append(f"{field}는 비어 있지 않은 문자열이어야 합니다.")
    if "max_parallel" in plan and (type(plan["max_parallel"]) is not int or plan["max_parallel"] < 1):
        errors.append("max_parallel은 1 이상 정수여야 합니다.")
    items = plan.get("items")
    if not isinstance(items, list) or not items:
        return errors + ["items는 비어 있지 않은 항목 목록이어야 합니다."]
    ids = []
    for index, item in enumerate(items, 1):
        label = f"d{index}"
        if not isinstance(item, dict):
            errors.append(f"{label}: 항목은 객체여야 합니다.")
            continue
        ids.append(item.get("id"))
        if item.get("id") != label:
            errors.append(f"{label}: 항목 ID는 d1부터 순서대로 적어야 합니다.")
        if not isinstance(item.get("assignment"), str):
            errors.append(f"{label}: assignment는 문자열이어야 합니다.")
        if item.get("difficulty") not in ("mechanical", "small", "standard", "complex", "expert"):
            errors.append(f"{label}: difficulty가 올바르지 않습니다.")
        cli = item.get("cli")
        if cli is not None and cli not in CLI_PROVIDERS:
            errors.append(f"{label}: cli는 {'·'.join(CLI_PROVIDERS)} 중 하나여야 합니다.")
        model = item.get("model")
        if model is not None:
            if not cli:
                errors.append(f"{label}: model은 cli를 지정했을 때만 쓸 수 있습니다.")
            elif not isinstance(model, str) or not model.strip():
                errors.append(f"{label}: model은 비어 있지 않은 문자열이어야 합니다.")
        effort = item.get("effort")
        if effort is not None:
            if not cli:
                errors.append(f"{label}: effort는 cli를 지정했을 때만 쓸 수 있습니다.")
            elif effort not in ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"):
                errors.append(f"{label}: effort가 올바르지 않습니다.")
        files = item.get("files")
        if not isinstance(files, list):
            errors.append(f"{label}: files는 경로 목록이어야 합니다.")
        else:
            normalized_files = []
            for f in files:
                if not isinstance(f, str) or not f.strip() or f.startswith(("/", "\\")) or ":" in f:
                    errors.append(f"{label}: files 경로는 프로젝트 안의 상대 경로여야 합니다.")
                    continue
                cleaned = norm(f)
                if (not cleaned or PurePosixPath(cleaned).is_absolute()
                        or ".." in PurePosixPath(cleaned).parts):
                    errors.append(f"{label}: files 경로는 프로젝트 안의 상대 경로여야 합니다.")
                else:
                    normalized_files.append(cleaned)
            if len(normalized_files) == len(files):
                item["files"] = normalized_files
    groups = plan.get("groups")
    if (not isinstance(groups, list) or not groups or
            any(not isinstance(g, list) or not g or
                any(not isinstance(i, str) for i in g) for g in groups)):
        errors.append("groups는 비어 있지 않은 항목 ID 묶음 목록이어야 합니다.")
    elif sorted(i for g in groups for i in g) != sorted(str(i) for i in ids):
        errors.append("groups는 모든 항목 ID를 정확히 한 번 포함해야 합니다.")
    return errors


def classify(run_error, violation):
    if run_error:
        return delegation_states.ITEM_RUN_ERROR
    if violation:
        return delegation_states.ITEM_BOUNDARY_VIOLATION
    return delegation_states.ITEM_DONE


def artifact(batch_path, item, suffix):
    return Path(batch_path).with_suffix("") / f"{item['id']}-{item['attempt']}.{suffix}"


def summary(batch):
    print(f"{batch['batch_id']} · {batch['status']}" + (" · 경계 미검사" if not batch["git_checked"] else ""))
    for item in batch["items"]:
        print(f"{item['id']} [묶음 {item['group']}, 시도 {item['attempt']}] {item['class']} · "
              f"바뀐 파일 {len(item['actual_changed'])} · 보고 {item['report_path']} · "
              f"{ACTIONS.get(item['class'], '진행 확인')}")
        warnings = []
        if item.get("additional_files"):
            print("  추가 파일: " + ", ".join(item["additional_files"]))
        if item["untracked_outside"]:
            warnings.append("untracked_outside: " + ", ".join(item["untracked_outside"]))
        if warnings:
            print("  경고: " + " · ".join(warnings))
