from __future__ import annotations

from ...conversation import request_states
from ...texts import server_text
from ...storage.store_settings import get_settings
from ..conversation import billing_request

import asyncio
import ast
from copy import deepcopy
from datetime import datetime
import json
from pathlib import Path
import uuid

from ...storage import chat_record
from ...git import host_commit
from ...executor import model_bench
from ...task.assertion_changes import JUDGE_MESSAGES
from ...task.delegation_pick import cli_agents
from ...plan import files as plan_files
from ...plan.proposals_state import all_proposals, require_proposal
from ...storage.chat_storage import request_for_message
from ...storage.store_settings import is_assertion_judge_enabled, is_test_enabled, state_settings
from ...task import assertion_changes, failure_ledger
from ...conversation.basics import all_messages, append_message_item, append_request, find_message, require_request
from ...conversation.prompt_files import read_section, render_prompt
from ...identity import CLI_NAMES, canonical_ai
from ...message_rules import parse_markers, check_markers, marker_list_line
from ...executor.model_availability import AvailabilityCache
from ...usage.pricing import company_of
from .. import core, state_edit


def parse_judgment(text, *, completion=False):
    parsed = parse_markers(text)
    if check_markers("judgment", parsed):
        return None
    return parsed["markers"][0]["value"] == "수락"


def _company(row):
    company = company_of(row["model"])
    return company if company != "-" else canonical_ai(row["cli"])


def select_judge(applicant, executor, agents, cli_map, availability=None, usage=None, thresholds=None,
                 *, now=None, weekly_per_five_hour=None, settings=None):
    from ...executor.executor_pick import candidate_usage_status

    installed = {CLI_NAMES[a["name"]] for a in agents
                 if a.get("installed") and a.get("chat_enabled") and a.get("name") in CLI_NAMES}
    rows = [{key: row[key] for key in ("cli", "model", "effort")}
            for row in cli_map["models"].values()
            if row.get("judge") is True and row["cli"] in installed
            and (availability is None or availability(row["cli"], row["model"], row["effort"]) is not False)]
    if not rows:
        raise ValueError(server_text(settings, "task_judge_model_unavailable"))
    applicant_company, executor_company = _company(applicant), _company(executor)

    def group(row):
        company = _company(row)
        if company not in (applicant_company, executor_company):
            return 0
        if company != executor_company:
            return 1
        if company == applicant_company:
            return 2
        return 3

    rows.sort(key=lambda row: (group(row), row["cli"]))
    if isinstance(usage, dict) and usage:
        statuses = [(row, candidate_usage_status(usage, row, thresholds,
                    now=now, weekly_per_five_hour=weekly_per_five_hour, settings=settings)) for row in rows]
        ranked = [(row, status) for row, status in statuses if not status["excluded"]] or statuses
        return deepcopy(min(ranked, key=lambda item:
            (group(item[0]), -item[1]["remaining"], item[0]["cli"]))[0])
    return deepcopy(rows[0])


def judgment_prompt(report, diff, *, completion=False, plan_path=None, target_step=None, settings=None):
    language = server_text(settings, "prompt_reply_language")
    if completion:
        evidence = report.get("evidence") or {}
        parts = [read_section("2_chat.md", "markers"), marker_list_line("judgment"),
                 render_prompt("7_judge.md", "completion", reply_language=language)]
        if evidence.get("failure_ledger"):
            parts.append(read_section("7_judge.md", "completion_ledger"))
        if evidence.get("preexisting_checks"):
            parts.append(read_section("7_judge.md", "completion_preexisting"))
        if (evidence.get("assertion_changes") or evidence.get("assertion_changes_truncated", 0) != 0
                or evidence.get("assertion_check_error")):
            parts.append(read_section("7_judge.md", "completion_assertion"))
        payload = dict(summary=report.get("summary"), evidence=report["evidence"], diff=diff)
        if plan_path is not None:
            payload["plan_path"] = plan_path
        if target_step is not None:
            payload["target_step"] = target_step
        return "\n".join(parts) + "\n" + json.dumps(payload, ensure_ascii=False)
    payload = dict(
        assertion_requests=report["assertion_requests"],
        summary=report.get("summary") or report.get("text", ""),
        questions=(report.get("task_question") or {}).get("questions", []),
        diff=diff,
    )
    if plan_path is not None:
        payload["plan_path"] = plan_path
    if target_step is not None:
        payload["target_step"] = target_step
    parts = [read_section("2_chat.md", "markers"), marker_list_line("judgment"),
             render_prompt("7_judge.md", "question", reply_language=language)]
    return "\n".join(parts) + "\n" + json.dumps(payload, ensure_ascii=False)


def _diff_summary(root, task, report, proposals, scope=None):
    baseline = task.get("git_baseline")
    paths = (report.get("evidence") or {}).get("changed_files", [])
    owned = plan_files.owned_paths(root, proposals) if scope is None else []
    paths = [path for path in paths if path not in owned and not host_commit.protected_path(root, path)
             and not host_commit.excluded_path(root, path, scope)]
    return host_commit.resume_diff(root, paths, baseline)


def accepted_assertion_scopes(state, task):
    scopes = {}
    for message in all_messages(state):
        question = message.get("task_question") or {}
        if ((message.get("assertion_judgment") or {}).get("accepted") is not True
                or question.get("proposal_id") != task["proposal_id"]
                or question.get("approval_id") != task["approval_id"]):
            continue
        previous = request_for_message(state, message) or {}
        if previous.get("target_step") != task.get("target_step"):
            continue
        for item in message.get("assertion_requests", []):
            path, *selectors = item["test"].replace("\\", "/").split("::")
            scopes.setdefault(path, []).append(tuple(value.split("[", 1)[0] for value in selectors))
    return scopes


def record_question_judgment(state, report, judgment):
    judgment = deepcopy(judgment)
    message = find_message(state, judgment.get("message_id")) or {}
    if message:
        judgment["text"] = message["text"]
    report["assertion_judgment"] = judgment
    report["task_question"].pop("judgment_pending", None)
    report["task_question"]["assertion_judgment"] = deepcopy(judgment)
    proposal = require_proposal(state, report["task_question"]["proposal_id"])
    if (proposal.get("task_question") or {}).get("message_id") == report["id"]:
        proposal["task_question"].pop("judgment_pending", None)
        proposal["task_question"]["assertion_judgment"] = deepcopy(judgment)


def unrequested_assertions(root, task, rows, scopes):
    parsed = {}
    unexpected = []
    for row in rows:
        allowed = scopes.get(row["path"], [])
        if () in allowed:
            continue
        key = (row["path"], row["sign"])
        if allowed and row["path"].endswith(".py") and key not in parsed:
            try:
                text = (host_commit.git_checked(root, "show", "HEAD:" + row["path"])
                        if row["sign"] == "-" else
                        host_commit.git_checked(root, "show", ":" + row["path"]) if task.get("git_baseline") is not None else
                        (Path(root) / row["path"]).read_text(encoding="utf-8", errors="replace"))
                parsed[key] = sorted((node for node in ast.walk(ast.parse(text))
                    if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))),
                    key=lambda node: node.lineno)
            except (OSError, SyntaxError, host_commit.GitError):
                parsed[key] = []
        scope = tuple(node.name for node in parsed.get(key, [])
                      if node.lineno <= row["line"] <= node.end_lineno)
        if not allowed or not scope or not any(scope[:len(selector)] == selector for selector in allowed):
            unexpected.append(row)
    return unexpected


async def run_assertion_judge(controller, task, proposal, report, *, completion=False):
    state = controller.core.snapshot()
    settings = state_settings(state)
    applicant = dict(cli=CLI_NAMES[canonical_ai(proposal["agent_id"])],
                     model=proposal["model"], effort=proposal["effort"])
    executor = dict(cli=CLI_NAMES[canonical_ai(task["agent_id"])], model=task["model"], effort=task["effort"])
    outcome = dict(accepted=None, error=None)
    try:
        from ...executor.executor_pick import DEFAULT_THRESHOLDS
        cli_map = model_bench.load_cli_map(Path(__file__).resolve().parents[3] / "data/model_cli_map.json")
        availability = (AvailabilityCache(controller.core.store.data_dir / "model-availability.json").judge
                        if settings.get("model_availability_check", True) else None)
        try:
            usage = await controller.read_executor_usage(settings)
        except Exception:
            usage = None
        thresholds = settings.get("executor_thresholds", DEFAULT_THRESHOLDS)
        judge = select_judge(applicant, executor, settings["agents"], cli_map, availability,
                             usage, thresholds, now=datetime.fromisoformat(core.now_iso()),
                             weekly_per_five_hour=settings.get("usage_weekly_per_five_hour", {}),
                             settings=settings)
    except (OSError, ValueError) as error:
        outcome["error"] = server_text(None, "task_judge_select_failed", detail=error)
        return outcome
    agent = next(cli_agents(settings["agents"], judge["cli"]))
    request = dict(id=uuid.uuid4().hex, kind="assertion_judge", run_id=task["run_id"],
                   room_id=task["room_id"], agent_id=agent["identity"], proposal_id=proposal["id"],
                   task_report_id=report["id"], model=judge["model"], effort=judge["effort"],
                   turn=2, created_at=core.now_iso(), pid=None, error=None,
                   project_root=controller.core.root)
    request_states.transition_request(request, request_states.RUNNING)
    await billing_request.prepare_request(controller.core, request, settings)
    request["chat_session"] = controller.parts.chat.chat_args(request, "new")
    outcome.update(request_id=request["id"], judge=deepcopy(judge))
    if "billing" in request:
        outcome["billing"] = request["billing"]
    def receive(state):
        append_request(state, deepcopy(request))
        message_id, created_at = chat_record.new_stamp()
        msg = append_message_item(state, dict(id=message_id, room_id=request["room_id"], run_id=request["run_id"],
            request_id=request["id"], sender=request["agent_id"], text=server_text(get_settings(state), "task_judge_received"),
            model=request["model"], effort=request["effort"],
            status="completed", progress=True, purpose="assertion_judge_received", created_at=created_at,
            task_report_id=report["id"]))
        if completion:
            msg["text"] = server_text(get_settings(state), "task_judge_completion_received")

    await state_edit.edit_async(controller.core, receive, rooms=[request["room_id"]])
    text, usage, status = "", {}, request_states.COMPLETED
    try:
        diff = await asyncio.to_thread(_diff_summary, controller.core.root, task, report, all_proposals(controller.core.state),
                                      controller.task_scope(proposal, task))
        prompt = f"프로젝트 루트: {controller.core.root}\n" + judgment_prompt(
            report, diff, completion=completion,
            plan_path=proposal.get("plan_path"), target_step=task.get("target_step"), settings=settings,
        )
        result = await controller.core.runner.run(request, prompt,
            controller.core.profiles.get(request["agent_id"]),
            controller.core.store.runtime_dir(controller.core.root, request["agent_id"], request["id"]),
            lambda event: controller.parts.chat.on_request_event(request, event))
        text, usage = result.get("text", ""), deepcopy(result.get("usage") or {})
        if result.get("execution_error") or result.get("failed") or result.get("returncode", 0) != 0:
            raise ValueError(result.get("execution_error") or server_text(None, "task_judge_cli_unexpected_exit"))
        owner = request.get("process_owner") or {}
        if owner and owner.get("cleanup_status") not in ("exited", "reaped"):
            raise ValueError(server_text(None, "task_judge_process_exit_unconfirmed"))
        outcome["accepted"] = parse_judgment(text, completion=completion)
        if outcome["accepted"] is None:
            parsed = parse_markers(text)
            errors = check_markers("judgment", parsed)
            repaired = await controller.parts.chat.resume_for_markers(
                request, result, "판정 형식 오류:\n" + "\n".join(errors) + "\n" + read_section("7_judge.md", "retry"))
            if repaired is not None:
                retry, usage = repaired
                if "error" in retry:
                    raise retry["error"]
                if retry.get("execution_error") or retry.get("failed") or retry.get("returncode", 0) != 0:
                    raise ValueError(retry.get("execution_error") or server_text(None, "task_judge_cli_unexpected_exit"))
                text = retry.get("text", "")
                outcome["accepted"] = parse_judgment(text, completion=completion)
                if outcome["accepted"] is False and not parse_markers(text)["body"] and parsed["body"]:
                    text = parsed["body"] + "\n" + text
        if outcome["accepted"] is None:
            raise ValueError(server_text(None, "task_judge_invalid_result"))
        parsed = parse_markers(text)
        prefix = "completion_" if completion else ""
        key = "task_judge_" + prefix + ("accepted" if outcome["accepted"] else "rejected")
        message = server_text(None, key)
        outcome["has_reason"] = bool(parsed["body"].strip())
        text = "\n".join(part for part in (parsed["body"], message) if part)
    except (Exception, asyncio.CancelledError) as error:
        outcome["accepted"] = None
        outcome["error"] = server_text(None, "task_judge_failed", detail=str(error) or type(error).__name__)
        status = request_states.CANCELLED if isinstance(error, asyncio.CancelledError) else request_states.FAILED
        if not usage and isinstance(getattr(error, "usage", None), dict):
            usage = deepcopy(error.usage)
    finally:
        if "billing" in request:
            outcome["billing"] = request["billing"]
    outcome["message_id"], created_at = chat_record.new_stamp()
    def finish(state):
        saved = require_request(state, request["id"])
        request_states.transition_request(saved, status, error=outcome["error"], usage=usage)
        msg = append_message_item(state, dict(id=outcome["message_id"], room_id=request["room_id"],
            run_id=request["run_id"], request_id=request["id"], sender=request["agent_id"],
            text=text or outcome["error"], model=request["model"], effort=request["effort"],
            status=status, purpose="assertion_judge", created_at=created_at, task_report_id=report["id"],
            assertion_judgment=deepcopy(outcome)))
        if "billing" in request:
            msg["billing"] = request["billing"]

    async with controller.core.project_save_lock():
        owner = request.get("process_owner")
        if owner:
            controller.core.pending_owners[request["id"]] = owner
        await state_edit.edit_async(controller.core, finish, rooms=[request["room_id"]])
        if owner and controller.core.pending_owners.get(request["id"]) is owner:
            controller.core.pending_owners.pop(request["id"], None)
    return outcome


async def judge_task_completion(controller, request, proposal, report, evidence, *, assertions=None):
    if not is_test_enabled(controller.core.state):
        evidence.update(assertion_changes=[], assertion_changes_truncated=0, assertion_check_error=None)
        evidence["preexisting_checks"] = deepcopy([c for c in evidence["checks"]
            if c.get("passed") is False and c.get("preexisting") is True])
        evidence["completion_judgment_skipped"] = dict(reason="test_disabled")
        return None
    if assertions is None:
        assertions = await asyncio.to_thread(assertion_changes.collect, controller.core.root,
            request.get("git_baseline"), evidence["changed_files"])
    evidence.update(assertions)
    preexisting = [c for c in evidence["checks"] if c.get("passed") is False and c.get("preexisting") is True]
    if not is_assertion_judge_enabled(controller.core.state):
        evidence["preexisting_checks"] = deepcopy(preexisting)
        evidence["completion_judgment_skipped"] = dict(reason="assertion_judge_disabled")
        return None
    scopes = accepted_assertion_scopes(controller.core.state, request)
    root = controller.core.root
    unexpected = await asyncio.to_thread(unrequested_assertions, root, deepcopy(request),
                                         deepcopy(assertions["assertion_changes"]), scopes)
    check_error = assertions.get("assertion_check_error")
    if not preexisting and not unexpected and not assertions["assertion_changes_truncated"] and not check_error:
        return None
    ledger = await asyncio.to_thread(failure_ledger.classify, root, deepcopy(request)) if preexisting else None
    if ledger is not None:
        evidence["failure_ledger"] = ledger
    reviewed = dict(report, evidence=dict(preexisting_checks=deepcopy(preexisting),
        assertion_changes=unexpected, assertion_changes_truncated=assertions["assertion_changes_truncated"],
        changed_files=evidence["changed_files"]))
    if check_error:
        reviewed["evidence"]["assertion_check_error"] = check_error
    if ledger is not None:
        reviewed["evidence"]["failure_ledger"] = deepcopy(ledger)
    if (ledger is not None and not unexpected and not assertions["assertion_changes_truncated"]
            and not check_error and failure_ledger.covers_checks(ledger, preexisting)):
        outcome = dict(accepted=True, error=None, source="failure_ledger",
                       reason=server_text(None, "task_judge_known_failure"))
    else:
        outcome = await run_assertion_judge(controller, request, proposal, reviewed, completion=True)
    outcome["preexisting_checks"] = deepcopy(preexisting)
    evidence["completion_judgment"] = outcome
    return outcome
