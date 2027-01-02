from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
import time
import uuid


ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from adesk.scripts import test_gate
from adesk.scripts.delegate import delegate_batch_exec
from adesk.scripts.delegate.delegate_batch_parse import artifact, summary, validate_plan
from adesk.src.cli_runner.session_cleanup import task_session_exists
from adesk.src.conversation.desk_rules import rules_text_block
from adesk.src.conversation.desk_skills import delegate_skills_block
from adesk.src.fileio import atomic_json, read_json
from adesk.src.identity import CLI_PROVIDERS
from adesk.src.storage.store import LocalStore, StoreError, user_data_dir
from adesk.src.storage.store_settings import is_test_enabled
from adesk.src.task import delegation_states
from adesk.src.texts import server_text


def _prepare_tests(store, root, batch):
    enabled = _project_test_enabled(store, root)
    scope = os.environ.get(test_gate.SCOPE_ENV) or batch.get("test_scope")
    if enabled and scope:
        batch["test_scope"] = scope
        os.environ[test_gate.SCOPE_ENV] = scope
    else:
        os.environ.pop(test_gate.SCOPE_ENV, None)
        batch.pop("test_scope", None)
    return enabled


def _project_test_enabled(store, root):
    try:
        try:
            state = store.read_project_listing(root)
        except (OSError, ValueError, StoreError):
            state = store.read_state(root)
        return is_test_enabled(state)
    except (OSError, ValueError, StoreError):
        return False


def _instruction_context(store, root, batch, settings):
    return dict(root=root, test_enabled=_prepare_tests(store, root, batch),
                temporary=delegate_batch_exec.delegation_temporary(root, settings),
                common_rules=rules_text_block(store.data_dir, delegate_batch_exec.DELEGATE_FILE),
                skills=delegate_skills_block(store.data_dir, settings, root))


def _write_artifact(path, item, name, text):
    artifact(path, item, name).write_text(text, encoding="utf-8", errors="replace")


def _write_body(path, item, body):
    item["report_path"] = str(artifact(path, item, "out.md"))
    _write_artifact(path, item, "body.md", body)


def _plan_settings(settings, plan):
    agents = plan.get("agents")
    return dict(settings, agents=agents) if isinstance(agents, list) else settings


def _select_executors(items, settings, store, usage):
    picked = {}
    for item in items:
        key = (item.get("cli"), item.get("model"), item.get("effort"), item["difficulty"])
        if key not in picked:
            picked[key] = delegate_batch_exec.select_item_executor(item, settings, store, usage)
        item["executor"] = deepcopy(picked[key])


def start(args):
    plan = delegate_batch_exec.read_json(args.plan)
    errors = validate_plan(plan)
    bodies = {}
    if not errors:
        for item in plan["items"]:
            body_path = args.bodies / f"{item['id']}.md"
            if not body_path.is_file():
                errors.append(f"{item['id']}: 본문 파일 없음: {body_path}")
            else:
                bodies[item["id"]] = body_path.read_text(encoding="utf-8", errors="replace")
    if errors:
        raise ValueError("\n".join(errors))
    store = LocalStore(Path(os.environ.get("ADESK_DATA_DIR") or user_data_dir()))
    settings = _plan_settings(store.load_settings(), plan)
    plan.setdefault("max_parallel", settings.get("delegation_max_running", 5))
    args.scripts_dir = args.scripts_dir or Path(__file__).parent
    _select_executors(plan["items"], settings, store, plan.get("executor_usage"))
    batch_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-batch-" + uuid.uuid4().hex[:8]
    path = args.plan.parent / "delegation_batches" / f"{batch_id}.json"
    path.with_suffix("").mkdir(parents=True)
    batch = delegation_states.transition_batch(
        dict(version=1, batch_id=batch_id, task_id=plan["task_id"],
             max_parallel=plan["max_parallel"], git_checked=True, items=[]),
        delegation_states.BATCH_RUNNING,
    )
    specs = {i["id"]: i for i in plan["items"]}
    context = _instruction_context(store, args.cd, batch, settings)
    for index, group in enumerate(plan["groups"], 1):
        for item_id in group:
            item = delegation_states.transition_item(
                dict(id=item_id, assignment=specs[item_id]["assignment"],
                     files=list(specs[item_id]["files"]), executor=specs[item_id]["executor"],
                     difficulty=specs[item_id]["difficulty"], group=index, attempt=1,
                     pid=None, pid_created_at=None, pid_start_id=None,
                     delegation_ids=[], report_path="", actual_changed=[],
                     untracked_outside=[], additional_files=[]),
                delegation_states.ITEM_PENDING,
            )
            _write_body(path, item, bodies[item_id])
            _write_artifact(path, item, "instruction.md", delegate_batch_exec.instruction(
                plan, specs[item_id], group, bodies[item_id], settings=settings, **context))
            batch["items"].append(item)
    with delegate_batch_exec.LOCK:
        delegate_batch_exec.save_batch(path, batch)
    try:
        delegate_batch_exec.spawn(path, args)
    except OSError:
        delegation_states.transition_batch(batch, delegation_states.BATCH_STOPPED)
        for item in batch["items"]:
            delegation_states.transition_item(item, delegation_states.ITEM_SKIPPED)
        with delegate_batch_exec.LOCK:
            delegate_batch_exec.save_batch(path, batch)
        raise
    print(batch_id)
    print(f"wait --plan {json.dumps(str(args.plan), ensure_ascii=False)} --batch {batch_id} --seconds N (셸 명령 시간 제한보다 짧은 N을 쓰세요)")
    return 0


def batch_path(args):
    folder = args.plan.parent / "delegation_batches"
    if args.batch:
        if not re.fullmatch(r"\d{8}T\d{6}Z-batch-[0-9a-f]{8}", args.batch):
            raise ValueError("batch ID 형식이 잘못됐습니다.")
        return folder / f"{args.batch}.json"
    paths = list(folder.glob("*-batch-*.json"))
    if not paths:
        raise ValueError("batch 기록이 없습니다.")
    return max(paths, key=lambda p: (p.stat().st_mtime_ns, p.name))


def wait(args):
    path = batch_path(args)
    deadline = time.monotonic() + args.seconds
    previous = None
    while time.monotonic() < deadline:
        try:
            stat = path.stat()
            current = stat.st_mtime_ns, stat.st_size, stat.st_ino
            changed = current != previous
            if changed:
                batch = delegate_batch_exec.read_json(path)
                previous = current
        except PermissionError:
            changed = False
        except (OSError, ValueError):
            break
        if changed and not delegation_states.is_batch_running(batch):
            summary(batch)
            return 0
        time.sleep(min(0.2, max(0, deadline - time.monotonic())))
    batch = delegate_batch_exec.read_json(path)
    if not delegation_states.is_batch_running(batch):
        summary(batch)
        return 0
    done = sum(not delegation_states.is_item_active(i) for i in batch["items"])
    running = "·".join(i["id"] for i in batch["items"] if i["class"] == delegation_states.ITEM_RUNNING) or "없음"
    print(f"진행 중: 끝난 항목 {done}/{len(batch['items'])}, 실행 중 {running}")
    print(f"wait --plan {json.dumps(str(args.plan), ensure_ascii=False)} --batch {batch['batch_id']} --seconds N")
    return 0


def _resume_session(plan, item, executor):
    session_id = item.get("session_id")
    if not session_id:
        return None
    same = (item.get("session_cli") == executor["cli"] and item.get("session_model") == executor.get("model")
            and plan.get("keep_session"))
    if same and task_session_exists(CLI_PROVIDERS.get(executor["cli"]), session_id):
        return session_id
    item.setdefault("previous_sessions", []).append(dict(cli=item.get("session_cli"), session_id=session_id))
    item.update(session_id=None, session_cli=None, session_model=None)
    return None


def _retry_item_ids(args):
    raw = getattr(args, "item_ids", None)
    if raw is None:
        single = getattr(args, "item_id", None)
        raw = [single] if single is not None else []
    if not raw:
        raise ValueError("항목이 없습니다.")
    if len(raw) != len(set(raw)):
        raise ValueError("중복된 항목 ID가 있습니다.")
    return list(raw)


def _read_feedbacks(path, item_ids):
    if path.is_dir():
        feedbacks, errors = {}, []
        for item_id in item_ids:
            fb_path = path / f"{item_id}.md"
            if not fb_path.is_file():
                errors.append(f"{item_id}: 피드백 파일 없음: {fb_path}")
            else:
                feedbacks[item_id] = fb_path.read_text(encoding="utf-8", errors="replace")
        if errors:
            raise ValueError("\n".join(errors))
        return feedbacks
    if path.is_file():
        text = path.read_text(encoding="utf-8", errors="replace")
        return {item_id: text for item_id in item_ids}
    raise ValueError(f"피드백 경로가 없습니다: {path}")


def retry(args):
    path = batch_path(args)
    batch = delegate_batch_exec.read_json(path)
    if delegation_states.is_batch_running(batch):
        raise ValueError("실행 중 batch는 재위임할 수 없습니다.")
    item_ids = _retry_item_ids(args)
    by_id = {i["id"]: i for i in batch["items"]}
    items = [by_id.get(item_id) for item_id in item_ids]
    if any(item is None for item in items):
        raise ValueError("항목이 없습니다.")
    feedbacks = _read_feedbacks(args.feedback, item_ids)
    with (path.with_suffix("") / "runner.log").open(encoding="utf-8", errors="replace") as log:
        context = json.loads(log.readline())
    args.cd = args.cd or Path(context["cd"])
    args.scripts_dir = args.scripts_dir or Path(context["scripts_dir"])
    originals = {item["id"]: artifact(path, item, "body.md").read_text(encoding="utf-8", errors="replace")
                 for item in items}
    store = LocalStore(Path(os.environ.get("ADESK_DATA_DIR") or user_data_dir()))
    raw_plan = delegate_batch_exec.read_json(args.plan)
    settings = _plan_settings(store.load_settings(), raw_plan)
    executors = {}
    for item in items:
        orig_spec = next((i for i in raw_plan.get("items", []) if i.get("id") == item["id"]), None)
        spec = orig_spec if orig_spec and orig_spec.get("cli") else dict(difficulty=item["difficulty"])
        executors[item["id"]] = delegate_batch_exec.select_item_executor(
            spec, settings, store, raw_plan.get("executor_usage"))
    plan = dict(raw_plan, items=batch["items"], max_parallel=batch["max_parallel"])
    instruction_ctx = _instruction_context(store, args.cd, batch, settings)
    for item in items:
        item.pop("ended_at", None)
        item.pop("exhaustion", None)
        delegation_states.transition_item(
            item, delegation_states.ITEM_RUNNING,
            attempt=item["attempt"] + 1, pid=None, pid_created_at=None, pid_start_id=None,
            actual_changed=[], untracked_outside=[], additional_files=[],
        )
        feedback = feedbacks[item["id"]]
        body = originals[item["id"]] + "\n" + delegate_batch_exec.RETRY_HEADING + feedback
        _write_body(path, item, body)
        item["executor"] = executors[item["id"]]
        item["resume_session"] = _resume_session(raw_plan, item, executors[item["id"]])
        group = list(dict.fromkeys([*(i["id"] for i in batch["items"] if i["group"] == item["group"]), *item_ids]))
        full = delegate_batch_exec.instruction(plan, item, group, body, settings=settings, **instruction_ctx)
        if item["resume_session"]:
            _write_artifact(path, item, delegate_batch_exec.FALLBACK_NAME, full)
            full = delegate_batch_exec.resume_instruction(plan, item, group, feedback, settings=settings, **instruction_ctx)
        _write_artifact(path, item, "instruction.md", full)
    delegation_states.transition_batch(batch, delegation_states.BATCH_RUNNING)
    retrying = set(item_ids)
    with delegate_batch_exec.LOCK:
        request_path = path.with_suffix("") / delegation_states.STOP_REQUESTS_FILENAME
        requests = read_json(request_path)
        if isinstance(requests, list) and any(item_id in requests for item_id in retrying):
            atomic_json(request_path, [item_id for item_id in requests if item_id not in retrying])
        delegate_batch_exec.save_batch(path, batch)
    try:
        delegate_batch_exec.spawn(path, args, item_ids)
    except OSError:
        for item in items:
            delegation_states.transition_item(item, delegation_states.ITEM_RUN_ERROR)
        delegation_states.transition_batch(batch, delegation_states.BATCH_STOPPED)
        with delegate_batch_exec.LOCK:
            delegate_batch_exec.save_batch(path, batch)
        raise
    if len(items) == 1:
        print(f"{batch['batch_id']} · {items[0]['id']} 재위임 시도 {items[0]['attempt']}")
    else:
        joined = "·".join(f"{item['id']}(시도 {item['attempt']})" for item in items)
        print(f"{batch['batch_id']} · {joined} 재위임")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, epilog=(
        "start --plan <위임 JSON> --cd <프로젝트> --bodies <지시문 폴더>. "
        "JSON: version=1, task_id, delegator, groups=[[항목 ID]], "
        "items=[{id: d1, assignment: 할 일, files: [시작 경로], difficulty: standard}]. "
        "difficulty는 mechanical·small·standard·complex·expert이며 실행자는 앱 설정에서 고릅니다. "
        "max_parallel을 생략하면 앱 설정을 씁니다. 지시문은 폴더의 d1.md처럼 UTF-8로 쓰고, "
        "`- 작업:`·`- 완료 기준:`·`- 읽을 파일:`·`- 지킬 테스트:` 줄과 수임자가 알아야 할 맥락을 넣습니다. "
        "수임자는 계획서와 대화를 받지 않습니다."))
    sub = parser.add_subparsers(dest="action", required=True)
    for name in ("start", "wait", "retry", "_run"):
        child = sub.add_parser(name)
        child.add_argument("--plan", type=Path, required=True)
        if name in ("wait", "retry"):
            child.add_argument("--batch")
        if name in ("start", "retry", "_run"):
            child.add_argument("--cd", type=Path, required=name != "retry")
            child.add_argument("--scripts-dir", type=Path, default=None if name in ("start", "retry") else Path(__file__).parent)
        if name == "start":
            child.add_argument("--bodies", type=Path, required=True)
        elif name == "wait":
            child.add_argument("--seconds", type=int, default=300)
        elif name == "retry":
            child.add_argument("item_ids", nargs="+")
            child.add_argument("--feedback", type=Path, required=True)
        else:
            child.add_argument("batch_path", type=Path)
            child.add_argument("--only", nargs="+")
    args = parser.parse_args(argv)
    try:
        if args.plan is None:
            raise ValueError("--plan이 필요합니다.")
        args.plan = args.plan.resolve()
        for key in ("cd", "scripts_dir", "batch_path", "bodies", "feedback"):
            if getattr(args, key, None) is not None:
                setattr(args, key, getattr(args, key).resolve())
        if getattr(args, "seconds", 0) < 0:
            raise ValueError("seconds는 0 이상이어야 합니다.")
        return {"start": start, "wait": wait, "retry": retry, "_run": delegate_batch_exec.run_batch}[args.action](args)
    except (ValueError, OSError, StoreError) as exc:
        print(server_text(None, "delegate_batch_error", detail=exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
