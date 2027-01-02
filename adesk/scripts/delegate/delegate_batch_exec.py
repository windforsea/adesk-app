from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import threading

from adesk.scripts.test_gate import SCOPE_ENV, WORKERS_ENV, auto_test_workers
from adesk.scripts.delegate.delegate_batch_parse import artifact, classify, in_files
from adesk.src.cli_runner.process import kill_verified_tree, process_created_at, process_start_id
from adesk.src.conversation.desk_guide import COMMAND_CHECK_SECONDS, verification_command, verification_guide
from adesk.src.conversation.prompt_files import read_section, render_prompt
from adesk.src.conversation.work_rules import work_guide, work_rules_block
from adesk.src.executor.executor_pick import step_continue_usage
from adesk.src.executor.model_choices import EFFORTS
from adesk.src.fileio import atomic_json, read_json as _read_json_file
from adesk.src.git import host_commit
from adesk.src.identity import CLI_PROVIDERS
from adesk.src.project import project_map
from adesk.src.storage.store import user_data_dir
from adesk.src.task import delegation_states
from adesk.src.task.delegation_pick import cli_agents, pick_for_settings, recommend_from_bench
from adesk.src.task.temporary import make_request_temporary
from adesk.src.texts import server_text

STOP_CLASSES = delegation_states.ITEM_STOP_TRIGGERS
LOCK = threading.Lock()


def select_executor(difficulty, settings, store, usage=None):
    pick = pick_for_settings(dict(difficulty=difficulty, agent_id="Claude(batch)", model="", effort=""),
                             settings, usage or {}, store.data_dir)
    if pick["chosen"] == "first":
        return pick["first"]
    if pick.get("usage_exclusions"):
        raise ValueError(server_text(settings, "delegate_usage_excluded", difficulty=difficulty,
                                     details="\n".join(pick["usage_exclusions"])))
    raise ValueError(f"{difficulty} · " + server_text(settings, "executor_none_for_difficulty"))


def _match_cli_candidate(entry, cli):
    if isinstance(entry, dict) and entry.get("cli") == cli and entry.get("model") and entry.get("effort"):
        out = dict(cli=cli, model=entry["model"], effort=entry["effort"])
        if entry.get("context_cap") is not None:
            out["context_cap"] = entry["context_cap"]
        return out
    return None


def _first_candidate(candidates, cli, judge=None):
    for candidate in candidates:
        matched = _match_cli_candidate(candidate, cli)
        if matched is not None and (judge is None or judge(cli, matched["model"], matched["effort"]) is not False):
            return matched
    return None


def _saved_cli_profile(cli, settings):
    for agent in cli_agents(settings.get("agents") or [], cli):
        if agent.get("installed") is not True:
            continue
        model, effort = agent.get("model"), agent.get("effort")
        if isinstance(model, str) and model.strip() and model != "default" and effort in EFFORTS:
            return dict(cli=cli, model=model, effort=effort)
    return None


def _ensure_cli_agent(cli, settings):
    agents = settings.get("agents") or []
    if not agents or any(agent.get("installed") for agent in cli_agents(agents, cli)):
        return
    raise ValueError(server_text(settings, "cli_not_installed", name=CLI_PROVIDERS.get(cli, cli)))


def _ensure_cli_usage(cli, executor, settings, usage):
    if not isinstance(usage, dict) or not usage.get(cli):
        return
    check = step_continue_usage(usage, executor, 0, 0, settings=settings, custom=True)
    if check["blocked"]:
        raise ValueError(check["reason"])


def _recommend_for_cli(cli, difficulty, settings, store):
    try:
        loaded = recommend_from_bench(settings, store.data_dir, cli=cli)
        row = loaded["table"].get(difficulty) or {}
        matched = (_first_candidate((row.get("first"), *(row.get("candidates") or [])), cli)
                   or _first_candidate(loaded["cli_map"].get("models", {}).values(), cli, loaded["judge"]))
        if matched is not None:
            return matched
    except (OSError, ValueError, UnicodeError):
        pass
    return _saved_cli_profile(cli, settings)


def select_item_executor(item, settings, store, usage=None):
    cli = item.get("cli")
    if not cli:
        return select_executor(item["difficulty"], settings, store, usage)
    _ensure_cli_agent(cli, settings)
    model = item.get("model")
    effort = item.get("effort")
    if model and effort:
        executor = dict(cli=cli, model=model, effort=effort)
        _ensure_cli_usage(cli, executor, settings, usage)
        return executor
    recommended = _recommend_for_cli(cli, item["difficulty"], settings, store) or {}
    final_model = model or recommended.get("model")
    final_effort = effort or recommended.get("effort")
    if not final_model or not final_effort:
        raise ValueError(f"{cli} CLI의 추천 모델·사고레벨을 찾을 수 없습니다.")
    executor = dict(cli=cli, model=final_model, effort=final_effort)
    if not model and recommended.get("context_cap") is not None:
        executor["context_cap"] = recommended["context_cap"]
    _ensure_cli_usage(cli, executor, settings, usage)
    return executor


def read_json(path):
    value = _read_json_file(path)
    if value is None:
        raise ValueError(f"JSON 파일을 읽을 수 없습니다: {path}")
    return value


def save_batch(path, batch):
    atomic_json(path, batch)


def _stop_requested(path, item):
    requests = _read_json_file(path.with_suffix("") / delegation_states.STOP_REQUESTS_FILENAME)
    return isinstance(requests, list) and item["id"] in requests


def _cancel_item(path, batch, item):
    delegation_states.transition_item(
        item, delegation_states.ITEM_CANCELLED, ended_at=datetime.now(timezone.utc).isoformat())
    save_batch(path, batch)


def _kill_process_tree(proc, created_at, start_id=None):
    if proc is None:
        return
    kill_verified_tree(getattr(proc, "pid", None), created_at, expected_start_id=start_id)
    try:
        proc.kill()
    except Exception:
        pass
    try:
        proc.communicate(timeout=5)
    except Exception:
        pass


DELEGATE_FILE = "8_delegate.md"
RETRY_HEADING = "## 재위임 피드백\n"
FALLBACK_NAME = "fallback.md"


def _only_ids(only):
    if isinstance(only, str):
        return [only]
    return list(only) if only else []


def _running_share(plan, item, args):
    only = _only_ids(getattr(args, "only", None))
    if only:
        return min(len(only), plan["max_parallel"])
    group = next((g for g in plan["groups"] if item["id"] in g), [item["id"]])
    return min(len(group), plan["max_parallel"])


def delegation_temporary(root, settings=None):
    directory = os.environ.get("ADESK_DELEGATION_DIR")
    if not directory:
        return None
    try:
        return str(make_request_temporary(root, Path(directory).parent, settings=settings))
    except (ValueError, OSError):
        return None


def _instruction_head(plan, item, group, settings, *, root, test_enabled, temporary):
    executor = item["executor"]
    others = [f"{i['id']}: {', '.join(i['files'])}" for i in plan["items"]
              if plan["max_parallel"] > 1 and i["id"] in group and i["id"] != item["id"]]
    header = [render_prompt(DELEGATE_FILE, "header", delegator=plan["delegator"],
                            executor=f"{executor['cli']} {executor['model']} {executor['effort']}",
                            task_id=plan["task_id"], item_id=item["id"])]
    header.append(render_prompt(DELEGATE_FILE, "start_files",
                                files=", ".join(item["files"]) or read_section(DELEGATE_FILE, "parallel_none")))
    header.append(render_prompt(DELEGATE_FILE, "parallel_files",
                                parallel_files="; ".join(others) or read_section(DELEGATE_FILE, "parallel_none")))
    if temporary:
        header.append(render_prompt(DELEGATE_FILE, "temporary", value_0=temporary))
    if root and not plan.get("app_verification") and (Path(root) / project_map.MAP_NAME).is_file():
        rule = f"{project_map.MAP_ROW_RULE} {project_map.map_language_rule(settings)}"
        header.append(render_prompt("2_chat.md", "map_update", value_0=rule))
        header.append(read_section(DELEGATE_FILE, "map_edit"))
    if test_enabled:
        scope = os.environ.get(SCOPE_ENV)
        task = f"{plan['task_id']}-{item['id']}"
        if plan.get("app_verification"):
            header.append(read_section(DELEGATE_FILE, "verify_by_app"))
        else:
            header.append(render_prompt(DELEGATE_FILE, "verify", value_0=verification_guide(root, task, scope=scope)))
            header.append(read_section(DELEGATE_FILE, "verify_quick"))
        if scope:
            python, tool = verification_command(root, task)[:2]
            command = [python, str(Path(tool).with_name("run_related.py")), "--scope", scope, "--"]
            header.append(render_prompt(DELEGATE_FILE, "related", value_0=json.dumps(command, ensure_ascii=False)))
    elif os.environ.get("ADESK_DELEGATION_DIR"):
        header.append(read_section("3_task.md", "verification_off"))
    header.append(render_prompt(DELEGATE_FILE, "background", value_0=COMMAND_CHECK_SECONDS))
    return header


def instruction(plan, item, group, body, settings=None, *, root=None, test_enabled=False, temporary=None,
                common_rules="", skills=""):
    executor = item["executor"]
    header = _instruction_head(plan, item, group, settings, root=root, test_enabled=test_enabled, temporary=temporary)
    if root and item["files"] and (Path(root) / project_map.MAP_NAME).is_file():
        header.insert(3, project_map.task_rows_block(root, item["files"],
                                                     title=read_section(DELEGATE_FILE, "map_rows")))
    header.extend([common_rules, skills, read_section(DELEGATE_FILE, "rules")])
    if test_enabled:
        header.append(read_section(DELEGATE_FILE, "assertion_rule"))
    if executor.get("context_cap") is not None:
        header.append(work_guide(settings, "delegate_context_cap", context_cap=executor["context_cap"]))
    header.extend([work_rules_block(settings), work_rules_block(settings, "task", "code", "code_map")])
    if test_enabled:
        header.append(work_guide(settings, "task_test"))
    return "\n".join(filter(None, header)) + "\n\n" + body + "\n"


def resume_instruction(plan, item, group, feedback, *, settings=None, root=None, test_enabled=False, temporary=None,
                       common_rules="", skills=""):
    header = _instruction_head(plan, item, group, settings, root=root, test_enabled=test_enabled, temporary=temporary)
    header += [read_section(DELEGATE_FILE, "resume"), read_section(DELEGATE_FILE, "rules")]
    return "\n".join(filter(None, header)) + "\n\n" + RETRY_HEADING + feedback + "\n"


def boundaries(before, after, items, specs, *, root=None, parallel=True):
    violations = set()
    if before is None or after is None:
        return violations
    old, new = before["changes"], after["changes"]
    changed = {p for p in old.keys() | new.keys() if old.get(p) != new.get(p)}
    assigned = {item["id"]: set() for item in items}
    for item in items:
        item["additional_files"] = []
    for path in sorted(changed):
        owners = [i for i in items if in_files(path, specs[i["id"]]["files"])] or items
        untracked = path not in old and new.get(path, [None])[0] == "??"
        deleted = path in new and ("D" in new[path][0] or new[path][1] is None)
        deleted = deleted or (path not in new and old[path][0] == "??")
        protected = (host_commit.protected_path(root, path) if root is not None
                     else host_commit.is_protected(path))
        for item in owners:
            assigned[item["id"]].add(path)
            outside = not in_files(path, specs[item["id"]]["files"])
            other = parallel and any(
                key != item["id"] and spec.get("group") == specs[item["id"]].get("group")
                and in_files(path, spec["files"]) for key, spec in specs.items())
            if protected or deleted or other:
                violations.add(item["id"])
            elif outside:
                item["additional_files"].append(path)
            if outside and untracked:
                item["untracked_outside"].append(path)
    for item in items:
        actual = {p for p in changed if in_files(p, specs[item["id"]]["files"])}
        item["actual_changed"] = sorted(actual | assigned[item["id"]])
    return violations


def command(plan, item, batch_path, args):
    executor = item["executor"]
    cli = executor["cli"]
    common = ["--task", f"{plan['task_id']}-{item['id']}",
              "--delegator", plan["delegator"], "--out", item["report_path"],
              "--events", str(artifact(batch_path, item, "events.jsonl"))]
    cmd = [sys.executable, str(args.scripts_dir / f"{cli}_delegate.py"),
           "--instruction", str(artifact(batch_path, item, "instruction.md"))]
    if cli == "agy":
        cmd += ["--cwd", str(args.cd)]
        if executor.get("model"):
            cmd += ["--model", executor["model"]]
        if executor.get("effort"):
            cmd += ["--effort", executor["effort"]]
    else:
        cmd += ["--cd", str(args.cd), "--model", executor["model"], "--effort", executor["effort"]]
    if item.get("resume_session"):
        cmd += ["--resume", item["resume_session"]]
    elif plan.get("keep_session"):
        cmd += ["--keep-session"]
    return cmd + common


def _summary(stdout):
    lines = [line for line in (stdout or "").splitlines() if line.strip()]
    try:
        value = json.loads(lines[-1])
    except (ValueError, IndexError):
        return {}
    return value if isinstance(value, dict) else {}


def _record_session(plan, item, summary, fallback):
    executor = item["executor"]
    if fallback:
        item.update(resume_session=None, session_id=None, session_cli=None, session_model=None)
        return
    session_id = summary.get("session_id")
    if not (plan.get("keep_session") or item.get("resume_session")) or not isinstance(session_id, str) or not session_id:
        return
    old = item.get("session_id")
    if old and old != session_id:
        item.setdefault("previous_sessions", []).append(dict(cli=item.get("session_cli"), session_id=old))
    item.update(session_id=session_id, session_cli=executor["cli"], session_model=executor.get("model"))


def _use_fallback(path, item):
    fallback = artifact(path, item, FALLBACK_NAME)
    if fallback.is_file():
        artifact(path, item, "instruction.md").write_text(
            fallback.read_text(encoding="utf-8", errors="replace"), encoding="utf-8", errors="replace")


def execute(plan, batch, item, path, args):
    with LOCK:
        if _stop_requested(path, item):
            _cancel_item(path, batch, item)
            return False
        delegation_states.transition_item(item, delegation_states.ITEM_RUNNING)
        item.pop("ended_at", None)
        item.pop("exhaustion", None)
        save_batch(path, batch)
    run_error, delegation_ids, proc, created_at, exhaustion = False, [], None, None, None
    try:
        env = os.environ.copy()
        if env.get(SCOPE_ENV):
            env.pop(WORKERS_ENV, None)
        else:
            env[WORKERS_ENV] = str(auto_test_workers(_running_share(plan, item, args)))
        while True:
            proc = subprocess.Popen(command(plan, item, path, args), stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                    encoding="utf-8", errors="replace",
                                    env=env)
            pid = getattr(proc, "pid", None)
            created_at = process_created_at(pid)
            start_id = process_start_id(pid)
            with LOCK:
                item["pid"] = pid
                item["pid_created_at"] = created_at
                item["pid_start_id"] = start_id
                save_batch(path, batch)
                stop_requested = _stop_requested(path, item)
            if stop_requested:
                _kill_process_tree(proc, created_at, start_id)
                with LOCK:
                    _cancel_item(path, batch, item)
                return False
            stdout, stderr = proc.communicate()
            returncode = proc.returncode
            print(f"{item['id']}: 종료 코드 {returncode}", flush=True)
            if stderr:
                print(stderr, flush=True)
            summary = _summary(stdout)
            exhaustion = summary.get("exhaustion")
            record = summary.get("record")
            if isinstance(record, str) and record:
                delegation_ids.append(Path(record).stem)
            fallback = bool(item.get("resume_session")) and summary.get("session_missing") is True
            with LOCK:
                _record_session(plan, item, summary, fallback)
                if fallback:
                    _use_fallback(path, item)
                save_batch(path, batch)
            if not fallback:
                break
            print(f"{item['id']}: 이어 쓸 세션이 없어 원래 본문으로 새 세션을 시작합니다", flush=True)
        out = Path(item["report_path"])
        text = out.read_text(encoding="utf-8", errors="replace") if out.is_file() else ""
        run_error = returncode != 0 or not text.strip()
    except OSError as exc:
        run_error = True
        print(f"{item['id']}: 실행 오류 {exc}", flush=True)
    with LOCK:
        if _stop_requested(path, item):
            _cancel_item(path, batch, item)
            return False
        item["ended_at"] = datetime.now(timezone.utc).isoformat()
        item["delegation_ids"].extend(delegation_ids)
        if run_error and isinstance(exhaustion, dict) and exhaustion.get("kind"):
            item["exhaustion"] = exhaustion
        else:
            item.pop("exhaustion", None)
        save_batch(path, batch)
    return run_error


def run_batch(args):
    path = args.batch_path
    batch = read_json(path)
    try:
        plan = read_json(args.plan)
        plan["max_parallel"] = batch["max_parallel"]
        inherited_scope = os.environ.get("ADESK_TASK_GIT_SCOPE")
        scope = (json.loads(inherited_scope) if inherited_scope else dict(
            data_root=str(Path(os.environ.get("ADESK_DATA_DIR") or user_data_dir()).resolve()),
            plan_paths=[p for item in plan["items"] for p in item["files"]]))
        by_id = {i["id"]: i for i in batch["items"]}
        only = _only_ids(args.only)
        if only:
            if len(only) != len(set(only)):
                raise ValueError("중복된 항목 ID가 있습니다.")
            if any(item_id not in by_id for item_id in only):
                raise ValueError("항목이 없습니다.")
            groups = [only]
        else:
            groups = plan["groups"]
        for group in groups:
            items = [by_id[i] for i in group]
            before = host_commit.snapshot(args.cd, scope=scope)
            with ThreadPoolExecutor(max_workers=plan["max_parallel"]) as pool:
                futures = [pool.submit(execute, plan, batch, i, path, args) for i in items]
                errors = [future.result() for future in futures]
            after = host_commit.snapshot(args.cd, scope=scope)
            with LOCK:
                if before is None or after is None:
                    batch["git_checked"] = False
                violations = boundaries(before, after, items, by_id, root=args.cd,
                                        parallel=plan["max_parallel"] > 1)
                for item, error in zip(items, errors):
                    if item["class"] != delegation_states.ITEM_CANCELLED:
                        delegation_states.transition_item(item, classify(error, item["id"] in violations))
                stop = any(i["class"] in STOP_CLASSES for i in items)
                if stop:
                    for item in batch["items"]:
                        if item["class"] == delegation_states.ITEM_PENDING:
                            delegation_states.transition_item(item, delegation_states.ITEM_SKIPPED)
                save_batch(path, batch)
            if stop:
                break
        delegation_states.transition_batch(
            batch,
            delegation_states.BATCH_STOPPED
            if any(i["class"] in delegation_states.ITEM_BATCH_STOPPED for i in batch["items"])
            else delegation_states.BATCH_FINISHED,
        )
    except Exception as exc:
        print(f"batch 실행 중 예외: {exc}", flush=True)
        delegation_states.transition_batch(batch, delegation_states.BATCH_STOPPED)
        for item in batch["items"]:
            if item["class"] == delegation_states.ITEM_RUNNING:
                delegation_states.transition_item(item, delegation_states.ITEM_RUN_ERROR)
            elif item["class"] == delegation_states.ITEM_PENDING:
                delegation_states.transition_item(item, delegation_states.ITEM_SKIPPED)
    with LOCK:
        save_batch(path, batch)
    return 0


def spawn(path, args, only=None):
    log_path = path.with_suffix("") / "runner.log"
    context = dict(plan=str(args.plan), cd=str(args.cd), scripts_dir=str(args.scripts_dir))
    cmd = [sys.executable, str(Path(__file__).with_name("delegate_batch.py").resolve()), "_run", str(path),
           "--plan", str(args.plan), "--cd", str(args.cd),
           "--scripts-dir", str(args.scripts_dir)]
    only_ids = _only_ids(only)
    if only_ids:
        cmd += ["--only", *only_ids]
    options = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW}
               if sys.platform == "win32" else {"start_new_session": True})
    with log_path.open("a", encoding="utf-8", errors="replace") as log:
        if not only_ids:
            log.write(json.dumps(context, ensure_ascii=False) + "\n")
            log.flush()
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                close_fds=True, **options)
        pid = getattr(proc, "pid", None)
        created_at = process_created_at(pid)
        if isinstance(pid, int) and pid > 0 and created_at is not None:
            atomic_json(path.with_suffix("") / "runner.pid.json",
                        dict(pid=pid, created_at=created_at, start_id=process_start_id(pid)))
