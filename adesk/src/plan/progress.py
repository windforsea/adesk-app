from copy import deepcopy
from hashlib import sha256

from . import document as plan_document, step_states
from ..fileio import normalize_rel_path
from ..texts import server_text
from ..storage.store_settings import get_settings


def state_label(state, settings):
    key = "plan_state_" + state if state in step_states.STATES else "plan_state_verification_pending"
    return server_text(settings, key)


def _pending_step():
    return step_states.transition({}, step_states.PENDING, note="", checks=[])


def initial(proposal, document=None):
    document = plan_document.load(proposal) if document is None else document
    return dict(format_version=1,
                steps={s["key"]: _pending_step() for s in document["steps"]},
                report_error=None, execution="not_started")


def requested_start(proposal):
    number = (proposal.get("resubmit_options") or {}).get("requested_step")
    if proposal.get("plan_progress") or not number:
        return None
    document = plan_document.load(proposal)
    progress = dict(initial(proposal, document), requested_step=number)
    numbers = [s["number"] for s in document["steps"]]
    for step in document["steps"][:numbers.index(number) if number in numbers else 0]:
        step_states.transition(progress["steps"][step["key"]], step_states.SKIPPED)
    proposal["plan_progress"] = progress
    return number


def later_done(document, progress, key):
    steps = (progress or {}).get("steps", {})
    keys = [s["key"] for s in document.get("steps", [])]
    if key not in keys:
        return None
    done = [s["number"] for s in document["steps"][keys.index(key) + 1:]
            if steps.get(s["key"], {}).get("state") in step_states.DONE]
    return done[-1] if done else None


def check_resubmit(state, proposal, document, options):
    number = options.get("requested_step") if isinstance(options, dict) else None
    if number is not None:
        check_operations(state, proposal, document, {}, dict(requested_step=number), "", "")
    return dict(requested_step=number) if number else {}


def check_operations(state, proposal, document, saved, options, where, retry):
    number = options.get("requested_step")
    if number is not None and number not in {s["number"] for s in document["steps"]}:
        raise ValueError(server_text(get_settings(state), "task_relay_invalid_step", number=number))


def checked_document(proposal, settings=None):
    try:
        return plan_document.load(proposal), ""
    except (ValueError, OSError) as error:
        return None, server_text(settings, "task_step_read_failed", detail=str(error) or type(error).__name__)


def read_error(proposal, settings=None):
    return checked_document(proposal, settings)[1]


def sync_steps(progress, document, keep=()):
    steps = progress.get("steps") or {}
    synced = {s["key"]: deepcopy(steps[s["key"]]) if s["key"] in steps else _pending_step()
              for s in document["steps"]}
    kept = {key: deepcopy(steps[key]) for key in keep if key in steps and key not in synced}
    added = [s["number"] for s in document["steps"] if s["key"] not in steps]
    removed = [key for key in steps if key not in synced]
    progress["steps"] = dict(synced, **kept)
    if progress.get("requested_step") and progress["requested_step"] not in {s["number"] for s in document["steps"]}:
        progress.pop("requested_step")
    for name in ("wave_steps", "selected_steps"):
        if name in progress:
            left = [key for key in progress[name] if key in progress["steps"]]
            if left:
                progress[name] = left
            else:
                progress.pop(name)
    return dict(added=added, removed=removed)


def at_end(proposal, *, document=None):
    if document is None:
        document, reason = checked_document(proposal)
        if reason:
            return False
    return next_step(proposal, document=document) is None


def next_step(proposal, *, retry=False, document=None):
    if document is None:
        document, reason = checked_document(proposal)
        if reason:
            return None
    progress = proposal.get("plan_progress") or initial(proposal, document)
    steps = progress["steps"]
    requested = progress.get("requested_step")
    if requested:
        return next((s for s in document["steps"] if s["number"] == requested), None)
    by_number = {s["number"]: s["key"] for s in document["steps"]}
    def state(key):
        return steps.get(key, {}).get("state", step_states.PENDING)
    chosen = set(progress.get("selected_steps") or ()) if retry else set()
    for only in ([chosen] if chosen else []) + [None]:
        found = next((s for s in document["steps"] if (only is None or s["key"] in only)
                      and (state(s["key"]) not in step_states.PASSED if retry
                           else state(s["key"]) == step_states.PENDING)
                      and all(state(by_number.get(n)) in step_states.PASSED for n in s.get("depends_on", []))), None)
        if found is not None:
            return found
    return None


def _area(path):
    value = normalize_rel_path(path).rstrip("/")
    return "" if value == "." else value


def _overlap(first, second):
    return (not first or not second or first == second
            or first.startswith(second + "/") or second.startswith(first + "/"))


def next_wave(proposal, document, *, dirty_paths=(), ignored_paths=()):
    progress = proposal.get("plan_progress") or initial(proposal, document)
    steps = progress["steps"]
    by_number = {s["number"]: s["key"] for s in document["steps"]}
    ignored = {_area(path) for path in ignored_paths}
    taken = [_area(path) for path in dirty_paths]

    def state(key):
        return steps.get(key, {}).get("state", step_states.PENDING)

    chosen = []
    for step in document["steps"]:
        if (state(step["key"]) != step_states.PENDING
                or any(state(by_number.get(n)) not in step_states.PASSED for n in step.get("depends_on", []))):
            continue
        files = [area for area in map(_area, step.get("files", [])) if area not in ignored]
        if any(_overlap(area, other) for area in files for other in taken):
            continue
        chosen.append(step)
        taken.extend(files)
    return chosen if len(chosen) > 1 else []


def run_steps(progress):
    return list((progress or {}).get("wave_steps") or [(progress or {}).get("target_step")])


def retry_document(proposal):
    document, data = plan_document.read(proposal["project_root"], proposal["plan_path"])
    return document, sha256(data).hexdigest()


def start(proposal, request, *, settings=None, records=None, target_key=None, selected=None):
    previous = proposal.get("plan_progress")
    if previous and previous["execution"] == "running":
        raise ValueError(server_text(settings, "task_step_run_not_ended"))
    key = request.get("retry_step")
    wave = list(request.get("wave_steps") or [])
    expected = request.pop("retry_plan_hash", None)
    if expected is not None:
        document, digest = retry_document(proposal)
        if digest != expected:
            raise ValueError(server_text(settings, "task_step_retry_target_changed"))
    elif wave or target_key or key:
        document = plan_document.load(proposal)
    else:
        document, _ = checked_document(proposal, settings)
        if document is None:
            raise ValueError(server_text(settings, "task_step_prerequisites_unverified"))
    if wave or target_key or key:
        first_key = wave[0] if wave else target_key or key
        target = next((s for s in document["steps"] if s["key"] == first_key), None)
    else:
        target = next_step(proposal, document=document)
    if target is None:
        raise ValueError(server_text(settings, "task_step_prerequisites_unverified"))
    value = deepcopy(previous) if previous else initial(proposal, document)
    if key and not ((previous or {}).get("requested_step") and request.get("retry_mode") == "revision"):
        definitions = {s["number"]: s["key"] for s in document["steps"]}
        if (value["steps"][key]["state"] in step_states.PASSED
                or key != value.get("target_step") and any(
                    value["steps"][definitions[n]]["state"] not in step_states.PASSED
                    for n in target.get("depends_on", []))):
            raise ValueError(server_text(settings, "task_step_retry_target_changed"))
    if value.get("requested_step") == target["number"]:
        value.pop("requested_step", None)
    for item in wave or [target["key"]]:
        value["steps"][item].pop("inherited_from", None)
        step_states.transition(value["steps"][item], step_states.RUNNING, records=records, checks=[])
    value.update(execution="running", target_step=target["key"], report_error=None)
    if wave:
        value["wave_steps"] = wave
    else:
        value.pop("wave_steps", None)
    if selected:
        value["selected_steps"] = list(selected)
    elif not key:
        value.pop("selected_steps", None)
    request["target_step"] = target["key"]
    proposal["plan_progress"] = value


def _text(value, label, limit=2000, *, empty=False):
    if not isinstance(value, str) or len(value) > limit or not empty and not value.strip():
        raise ValueError(f"진행 보고 {label}이 유효하지 않습니다.")


def _checks(items):
    if not isinstance(items, list):
        raise ValueError("진행 보고의 단계 검증 목록이 유효하지 않습니다.")
    names = []
    for item in items:
        if not isinstance(item, dict) or set(item) != {"name", "passed", "detail"}:
            raise ValueError("단계 검증에는 name·passed·detail이 필요합니다.")
        if not isinstance(item["name"], str) or not item["name"].strip() or (
                item["passed"] is not None and type(item["passed"]) is not bool):
            raise ValueError("단계 검증 이름·결과가 유효하지 않습니다.")
        _text(item["detail"], "검증 근거")
        names.append(item["name"])
    if len(names) != len(set(names)):
        raise ValueError("단계 검증 이름이 중복됩니다.")


def validate_saved(proposal):
    progress = proposal.get("plan_progress")
    if progress is None:
        return
    if (not isinstance(progress, dict) or type(progress.get("format_version")) is not int or progress["format_version"] != 1
            or progress.get("execution") not in ("running", "completed", "interrupted", "not_started", "question")):
        raise ValueError("저장된 단계 진행 버전·순번이 유효하지 않습니다.")
    if "report_error" not in progress or (progress["report_error"] is not None and not isinstance(progress["report_error"], str)):
        raise ValueError("저장된 단계 보고 오류가 유효하지 않습니다.")
    steps = progress.get("steps")
    if not isinstance(steps, dict) or any(not isinstance(k, str) or not k.isdigit() for k in steps):
        raise ValueError("저장된 단계 진행 키가 계획과 다릅니다.")
    if progress.get("target_step") is not None and progress.get("target_step") not in steps:
        raise ValueError("저장된 실행 대상 단계가 계획과 다릅니다.")
    wave = progress.get("wave_steps")
    if wave is not None and (not isinstance(wave, list) or not wave
                             or any(not isinstance(key, str) or key not in steps for key in wave)):
        raise ValueError("저장된 함께 실행 단계가 계획과 다릅니다.")
    chosen = progress.get("selected_steps")
    if chosen is not None and (not isinstance(chosen, list) or not chosen
                               or any(not isinstance(key, str) or key not in steps for key in chosen)):
        raise ValueError("저장된 함께 실행 단계가 계획과 다릅니다.")
    for key, step in steps.items():
        if not isinstance(step, dict) or not step_states.is_saved_state(step.get("state")):
            raise ValueError("저장된 단계 상태가 유효하지 않습니다.")
        _text(step.get("note"), "단계 설명", empty=True)
        _checks(step.get("checks"))
        inherited = step.get("inherited_from")
        if inherited is not None and (not isinstance(inherited, dict)
                or set(inherited) not in ({"proposal_id"}, {"proposal_id", "commit"})
                or not isinstance(inherited["proposal_id"], str) or not inherited["proposal_id"]
                or step["state"] not in step_states.DONE):
            raise ValueError("이어받은 단계의 신청·커밋 근거가 유효하지 않습니다.")
        count = step.get("auto_rework_count")
        if count is not None and (type(count) is not int or count < 0):
            raise ValueError("저장된 자동 재작업 횟수가 유효하지 않습니다.")


def report_format_invalid(result):
    if "report_format_invalid" in result:
        return result["report_format_invalid"] is True
    return result.get("report_note") == "형식 없음" or any(
        "미확인: 보고" in error for error in (result.get("processing_errors") or []))


def question_lines(report):
    return (report.get("questions") or []) + (report.get("user_questions") or [])


def finish(proposal, result, *, checks_required=True, settings=None, records=None):
    from .lifecycle import check_passed
    progress = proposal.get("plan_progress")
    if not progress:
        return
    evidence = result.get("evidence") or {}
    verified_checks = evidence.get("checks", [])
    checks_passed = (bool(verified_checks) or not checks_required) and all(
        check_passed(c, evidence) for c in verified_checks)
    execution_failed = not result.get("process_ended") or result.get("execution_error")
    success = result["status"] == "completed" and not execution_failed
    unverified_report = not execution_failed and report_format_invalid(result)
    progress["execution"] = "completed" if success else "interrupted"
    for key in run_steps(progress):
        step = progress["steps"][key]
        if result["status"] == "question" and result["process_ended"]:
            progress["execution"] = "question"
            step_states.transition(step, step_states.QUESTION, records=records,
                                   note="\n".join(question_lines(result))[:2000])
        elif not success and not unverified_report:
            reason = result.get("execution_error") or result.get("summary") or server_text(settings, "plan_step_execution_failed")
            step_states.transition(step, step_states.INTERRUPTED, records=records,
                                   note=" ".join(str(reason).splitlines())[:2000])
        elif unverified_report:
            step_states.transition(step, step_states.VERIFICATION_PENDING, records=records,
                                   note=server_text(settings, "plan_step_report_unverified"))
        elif checks_passed:
            step_states.transition(step, step_states.VERIFIED, records=records, note=result.get("summary", "")[:2000],
                                   checks=[{field: check[field] for field in ("name", "passed", "detail")}
                                           for check in verified_checks])
        else:
            step_states.transition(step, step_states.VERIFICATION_PENDING, records=records,
                                   note=server_text(settings, "plan_step_validation_pending"))


def interrupt(progress, error, note):
    progress.update(execution="interrupted", report_error=error)
    for step in (progress.get("steps") or {}).values():
        if step.get("state") in step_states.IN_FLIGHT:
            step_states.transition(step, step_states.INTERRUPTED, note=note)


def recover(proposal, *, settings=None):
    progress = proposal.get("plan_progress")
    if not progress or progress.get("execution") != "running":
        return False
    progress["execution"] = "interrupted"
    progress["report_error"] = server_text(settings, "plan_step_restart_review")
    for step in progress["steps"].values():
        if step["state"] == step_states.RUNNING:
            step_states.transition(step, step_states.INTERRUPTED, note=server_text(settings, "plan_step_restart_interrupted"))
    return True
