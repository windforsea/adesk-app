# -*- coding: utf-8 -*-
from __future__ import annotations

from ...plan import step_states
from ...texts import server_text
from ...storage.store_settings import get_settings
import asyncio
import hashlib
import json

from ...git import host_commit
from ...plan import lifecycle as plan_lifecycle, progress as plan_progress
from ...storage.chat_storage import request_for_message
from ...conversation import session_resume
from ...conversation.basics import find_message
from ...conversation.prompt_files import read_section, render_prompt
from ...conversation.prompt_items import RETRY_INSTRUCTION_PRIORITY_RULE
from ...identity import CLI_NAMES, CLI_PROVIDERS, canonical_ai
from ...storage.store_settings import SETTINGS_DEFAULTS, state_settings
from ..task.step_executor import restore_executor
from ..task import wait_guard
from . import sync as plan_sync


def _token(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def failure_reason(report, state=None):
    evidence = report.get("evidence") or {}
    judgment = evidence.get("completion_judgment")
    judgment_lines = []
    if isinstance(judgment, dict) and judgment.get("accepted") is not True:
        found = find_message(state or {}, judgment.get("message_id"))
        message = (found or {}).get("text", "")
        judgment_lines = [judgment.get("error") or "", judgment.get("reason") or "",
                          judgment.get("text") or "", message,
                          server_text(get_settings(state), "task_completion_judgment_rejected") if not (
                              judgment.get("error") or judgment.get("reason") or judgment.get("text") or message
                          ) else ""]
    lines = [
        report.get("execution_error") or "",
        *(report.get("processing_errors") or []),
        evidence.get("commit_error") or "",
        *judgment_lines,
        *[c["name"] + ": " + c.get("detail", "") for c in evidence.get("checks", []) if c.get("passed") is False],
    ]
    return "\n".join(dict.fromkeys(line.strip() for line in lines if isinstance(line, str) and line.strip()))


class PlanRetryMixin:
    def rework_escalation(self, old, target, settings, session_id):
        from ...task import delegation_pick as task_delegation_pick
        from ...executor import model_bench
        loaded = task_delegation_pick.recommend_from_bench(settings, self.core.store.data_dir)
        bench, cli_map = loaded["bench"], loaded["cli_map"]
        scored = {row["label"] for row in bench["agents"] if row.get("index") is not None}
        registered = any(label in scored and all(row.get(k) == old[k] for k in ("cli", "model", "effort"))
                         for label, row in cli_map["models"].items())
        if not registered:
            return None, None
        effort = model_bench.next_effort(bench, cli_map, **old)
        if effort is not None and session_id:
            return dict(old, effort=effort), "resume"
        levels = list(model_bench.DEFAULT_MIN_CONTEXT)
        difficulty = levels[min(levels.index(target["difficulty"]) + 1, len(levels) - 1)]
        first = loaded["table"][difficulty].get("first")
        if not session_id and effort is not None and first and all(first[k] == old[k] for k in old):
            return dict(old, effort=effort), "new"
        return ({k: first[k] for k in ("cli", "model", "effort")} if first else None), difficulty

    def retry_baseline(self, proposal, previous, report, target_step, current):
        baseline = previous.get("git_baseline")
        if (baseline is not None and current is not None
                and previous.get("target_step") == target_step
                and not (report.get("evidence") or {}).get("commit")
                and baseline.get("head") == current.get("head")
                and baseline.get("branch") == current.get("branch")):
            return host_commit.scoped_snapshot(self.core.root, baseline,
                self.parts.task_execution.task_scope(proposal, target_step=target_step))
        return current

    def _retry_changes(self, proposal, previous, report, target_step, root):
        current = self.parts.task_execution.task_snapshot(proposal, target_step=target_step)
        baseline = self.retry_baseline(proposal, previous, report, target_step, current)
        changes = host_commit.existing_changes(current)
        return baseline, changes

    def task_session_exists(self, cli, session_id, cwd=None):
        if not session_id:
            return False
        from ...cli_runner import CliRunner
        if isinstance(getattr(self.core, 'runner', None), CliRunner):
            from ...cli_runner.session_cleanup import task_session_exists
            engine = CLI_PROVIDERS.get(cli, cli)
            return task_session_exists(engine, session_id)
        return True

    def retry_target(self, state, proposal, report, action, values):
        synced = plan_sync.apply(state, proposal)
        if synced["reason"]:
            raise ValueError(plan_sync.fail(self, proposal["id"], synced))
        if proposal.get("run_id") not in self.core.tasks:
            plan_lifecycle.release_reaped_lock(state, proposal.get("run_id"))
        reason = plan_lifecycle.continue_reason(state, proposal)
        finishing = self.core.tasks.get(proposal.get("run_id")) is asyncio.current_task()
        if (reason or (proposal.get("run_id") in self.core.tasks and not finishing)
                or (self.parts.rooms.room_busy(proposal["room_id"], task_only=True) and not finishing)):
            raise ValueError(reason or server_text(None, "plan_retry_wait_exit"))
        step = (values or {}).get("step") if isinstance(values, dict) else None
        if action == "preview_retry" and (values or {}).get("mode") not in (None, "retry", "rework"):
            raise ValueError(server_text(None, "plan_retry_mode_invalid"))
        target = plan_progress.next_step(proposal, retry=True, document=synced["document"])
        if action == "rework" or (action == "preview_retry" and (values or {}).get("mode") == "rework"):
            key = proposal["plan_progress"]["target_step"]
            if step is not None and step != key:
                raise ValueError(server_text(None, "plan_retry_choose_current_step"))
            target = next((s for s in synced["document"]["steps"] if s["key"] == key), None)
            if target is None:
                raise ValueError(server_text(get_settings(state), "plan_retry_step_missing"))
        if target is None:
            raise ValueError(server_text(None, "plan_retry_no_unfinished_step"))
        if action != "preview_retry" and action not in plan_lifecycle.control_actions(
                proposal, dict(report, auto_rework=False)):
            raise ValueError(server_text(None, "plan_retry_action_disallowed"))
        return target

    async def retry_report(self, candidate, proposal, report, action, values):
        if values is not None and not isinstance(values, dict):
            raise ValueError(server_text(None, "plan_retry_confirmation_type"))
        target = self.retry_target(candidate, proposal, report, action, values)
        root = self.core.root
        previous = request_for_message(candidate, report)
        settings = state_settings(candidate)

        preview, check_usage, digest = await self._retry_preview(candidate, proposal, report, target, previous, settings, root)
        if action == "preview_retry":
            return dict(ok=True, **preview)
        if not isinstance(values, dict) or values.get("token") != preview["token"]:
            raise ValueError(server_text(None, "plan_retry_selection_changed"))
        choice = values.get("choice", "previous")
        actual, retry_choice, agent = self._select_retry_executor(choice, preview, settings, check_usage)
        instruction = values.get("instruction", "")
        if not isinstance(instruction, str) or len(instruction) > 10000:
            raise ValueError(server_text(None, "plan_retry_instruction_invalid"))
        retry = dict(retry_of=previous["run_id"], retry_mode=action, retry_step=target["key"],
                     retry_choice=retry_choice, retry_instruction=instruction, retry_plan_hash=digest)
        resume_previous = choice == "previous" or choice == "escalated" and preview.get("escalation") == "resume"
        if resume_previous:
            request = dict(agent_id=agent["identity"], project_root=root)
            resume = session_resume.plan_call(candidate, request, actual["model"], actual["effort"], {}, execution=previous)
            if resume["mode"] != "resume":
                raise ValueError(server_text(None, "task_resume_failed_choose_executor", detail=resume["reason"]))
            retry.update(continue_session_id=resume["session_id"], strict_resume=True)
        return await self._launch_retry(
            candidate, proposal, report, action, target, previous, preview, choice, actual, agent,
            instruction, retry, resume_previous)

    async def _retry_preview(self, candidate, proposal, report, target, previous, settings, root):
        from ..task.approval_start import executor_usage_from
        from ...executor.executor_pick import DEFAULT_THRESHOLDS, step_continue_usage

        async def read_usage():
            try:
                snapshot, _ = await self.parts.usage.usage_manager.get_usage_snapshot(settings["agents"], refresh=True)
                return executor_usage_from(snapshot)
            except Exception:
                return {}
        usage = await wait_guard.wait(self.core, candidate, proposal["id"], read_usage())
        pick = self.parts.task_execution.pick_proposal_executor(dict(proposal, difficulty=target["difficulty"]), settings, usage)
        applicant = dict(cli=CLI_NAMES[canonical_ai(proposal["agent_id"])], model=proposal["model"], effort=proposal["effort"])
        recommended = pick.get(pick["chosen"]) if pick["chosen"] in ("first", "second") else applicant
        recommended = {k: recommended[k] for k in ("cli", "model", "effort")}
        first = {k: pick["first"][k] for k in ("cli", "model", "effort")} if isinstance(pick.get("first"), dict) else dict(recommended)
        second = {k: pick["second"][k] for k in ("cli", "model", "effort")} if isinstance(pick.get("second"), dict) else None
        direct = dict(applicant)
        custom_candidates = [
            dict(name=a["name"], cli=CLI_NAMES.get(a["name"]), identity=a["identity"])
            for a in settings.get("agents", [])
            if a.get("installed") and a.get("task_enabled") and CLI_NAMES.get(a["name"])
        ]
        old = restore_executor(previous, proposal)
        baseline, changes = await wait_guard.wait(self.core, candidate, proposal["id"], asyncio.to_thread(
            self._retry_changes, proposal, previous, report, target["key"], root))
        changes_text = server_text(None, "plan_retry_remaining_changes", count=len(changes or []))
        document, digest = plan_progress.retry_document(proposal)
        preview = dict(title=document["title"], step=target["key"],
            previous=old, recommended=recommended, first=first, second=second, second_recommended=second,
            direct=direct, pick=pick, custom_candidates=custom_candidates, session_id=previous.get("session_id"),
            existing_changes=changes, changes_text=changes_text)
        five_hour = settings.get("step_continue_five_hour", SETTINGS_DEFAULTS["step_continue_five_hour"])
        weekly = settings.get("executor_thresholds", DEFAULT_THRESHOLDS)["weekly"]

        def check_usage(executor):
            return step_continue_usage(usage, executor, five_hour, weekly, settings=settings)

        preview["checks"] = {}
        for key, cand in (("previous", old), ("recommended", recommended), ("first", first), ("direct", direct)):
            check = check_usage(cand)
            check["usable"] = True
            preview["checks"][key] = check
        if second is not None:
            sec_check = check_usage(second)
            sec_check["usable"] = True
            preview["checks"]["second"] = sec_check
        else:
            preview["checks"]["second"] = dict(allowed=False, usable=False, reason=server_text(None, "plan_retry_second_unavailable"))
        prev_agent = next((a for a in settings["agents"] if CLI_NAMES.get(a["name"]) == old["cli"]
                           and a.get("installed") and a.get("task_enabled")), None)
        session_id = previous.get("session_id")
        usable = True
        unusable_reason = None
        if not session_id:
            usable = False
            unusable_reason = server_text(None, "plan_retry_session_id_missing")
        elif prev_agent is None:
            usable = False
            unusable_reason = server_text(None, "plan_retry_selected_ai_unsupported")
        else:
            resume_check = session_resume.plan_call(
                candidate, dict(agent_id=prev_agent["identity"], project_root=root),
                old["model"], old["effort"], {}, execution=previous)
            if resume_check["mode"] != "resume":
                usable = False
                unusable_reason = resume_check["reason"]
            elif not self.task_session_exists(old["cli"], session_id, root):
                usable = False
                unusable_reason = server_text(None, "plan_retry_session_file_missing")
        preview["checks"]["previous"]["usable"] = usable
        if not usable:
            preview["checks"]["previous"]["allowed"] = False
            preview["checks"]["previous"]["reason"] = unusable_reason
        escalated, escalation = self.rework_escalation(old, target, settings, session_id if usable else None)
        if escalated:
            check = check_usage(escalated)
            check["usable"] = True
            preview.update(escalated=escalated, escalation=escalation, default_choice="escalated")
            preview["checks"]["escalated"] = check
        preview["token"] = _token(dict(
            proposal=proposal, target=target, plan_hash=digest, changes=changes, baseline=baseline, previous=old,
            recommended=recommended, second=second, direct=direct, escalated=preview.get("escalated"),
            escalation=preview.get("escalation"),
        ))
        return preview, check_usage, digest

    def _select_retry_executor(self, choice, preview, settings, check_usage):
        pick = preview["pick"]
        if isinstance(choice, dict):
            allowed_keys = {"cli", "agent_id", "model", "effort"}
            if not choice or not set(choice).issubset(allowed_keys) or ("cli" not in choice and "agent_id" not in choice):
                raise ValueError(server_text(None, "plan_retry_custom_keys_invalid"))
            raw_cli = choice.get("cli")
            if not raw_cli and choice.get("agent_id"):
                raw_cli = CLI_NAMES.get(canonical_ai(choice["agent_id"]))
            elif raw_cli in CLI_NAMES:
                raw_cli = CLI_NAMES[raw_cli]
            model = choice.get("model")
            effort = choice.get("effort")
            if not isinstance(raw_cli, str) or not isinstance(model, str) or not isinstance(effort, str):
                raise ValueError(server_text(None, "plan_retry_custom_fields_invalid"))
            selected = dict(cli=raw_cli, model=model, effort=effort)
            agent = next((a for a in settings["agents"] if CLI_NAMES.get(a["name"]) == selected["cli"]
                          and a.get("installed") and a.get("task_enabled")), None)
            if not agent:
                raise ValueError(server_text(None, "plan_retry_selected_ai_unsupported"))
            from ...project.room_recipient import validate_agent_profile
            validate_agent_profile(agent, selected["model"], selected["effort"], allow_dedicated=True)
            custom_check = check_usage(selected)
            if not custom_check["allowed"]:
                raise ValueError(custom_check["reason"])
            actual = dict(selected, choice="custom", reason=server_text(None, "plan_retry_custom"), source=pick["source"])
            retry_choice = "custom"
        elif choice == "escalated" and preview.get("escalated"):
            if not preview["checks"]["escalated"]["allowed"]:
                raise ValueError(preview["checks"]["escalated"]["reason"])
            actual = dict(preview["escalated"], choice="custom", reason=server_text(None, "plan_retry_rework_recommended"), source="벤치 추천")
            retry_choice = choice
        elif choice == "previous":
            if not preview["checks"]["previous"].get("usable"):
                raise ValueError(server_text(None, "task_resume_failed_detail", detail=preview["checks"]["previous"]["reason"]))
            if not preview["checks"]["previous"]["allowed"]:
                raise ValueError(preview["checks"]["previous"]["reason"])
            actual = dict(preview["previous"], choice="custom", reason=pick["reason"], source=pick["source"])
            retry_choice = "previous"
        elif choice in ("recommended", "first"):
            check_key = "first" if choice == "first" else "recommended"
            selected = preview.get(choice) or preview["recommended"]
            if not isinstance(selected, dict):
                raise ValueError(server_text(None, "plan_retry_rank_empty"))
            if not preview["checks"][check_key]["allowed"]:
                raise ValueError(preview["checks"][check_key]["reason"])
            chosen_name = "first" if choice == "first" else "custom"
            actual = dict(selected, choice=chosen_name, reason=pick["reason"], source=pick["source"])
            retry_choice = choice
        elif choice == "second":
            if not isinstance(preview.get("second"), dict):
                raise ValueError(server_text(None, "plan_retry_rank_empty"))
            if not preview["checks"]["second"]["allowed"]:
                raise ValueError(preview["checks"]["second"]["reason"])
            actual = dict(preview["second"], choice="second", reason=server_text(None, "plan_retry_second"), source=pick["source"])
            retry_choice = "second"
        elif choice == "direct":
            if not preview["checks"]["direct"]["allowed"]:
                raise ValueError(preview["checks"]["direct"]["reason"])
            actual = dict(preview["direct"], choice="direct", reason=server_text(None, "plan_retry_direct"), source=pick["source"])
            retry_choice = "direct"
        else:
            raise ValueError(server_text(None, "plan_retry_executor_invalid"))
        agent = next((a for a in settings["agents"] if CLI_NAMES.get(a["name"]) == actual["cli"]), None)
        if not agent or not agent["installed"] or not agent["task_enabled"]:
            raise ValueError(server_text(None, "plan_retry_selected_ai_unsupported"))
        return actual, retry_choice, agent

    async def _launch_retry(self, candidate, proposal, report, action, target, previous, preview, choice, actual,
                            agent, instruction, retry, resume_previous):
        notes = [{"step": k, "state": v["state"], "note": v["note"]} for k, v in proposal["plan_progress"]["steps"].items()
                 if k == target["key"]]
        failure = failure_reason(report, candidate)
        if instruction.strip():
            retry["retry_instruction_block"] = f"사용자 재작업 지시: {instruction.strip()}\n{RETRY_INSTRUCTION_PRIORITY_RULE}\n"
        reason, todo = "", ""
        if not instruction.strip():
            reason = "\n재작업 사유: " + (failure.strip() or report.get("summary") or report.get("text") or "이전 실패 내용을 해결하세요.")
            todo = read_section("4_step.md", "retry_todo") + "\n"
        retry["retry_context"] = render_prompt(
            "4_step.md", "retry", value_0=json.dumps(notes, ensure_ascii=False),
            value_1=report.get("summary", report.get("text", ""))[:10000], value_2=reason, value_3=todo) + "\n"
        if action == "rework" and proposal["plan_progress"]["steps"][target["key"]]["state"] in step_states.DONE:
            step_entry = proposal["plan_progress"]["steps"][target["key"]]
            step_states.transition(step_entry, step_states.VERIFICATION_FAILED)
            step_entry.pop("review_message_id", None)
            step_entry.pop("reviewed_at", None)
            if report.get("plan_result"):
                report["plan_result"]["review"] = "pending"
                report["plan_result"].pop("reviewed_at", None)
        self.ensure_plan_file(candidate, proposal)
        key = target["key"]
        snapshots = await wait_guard.wait(self.core, candidate, proposal["id"], asyncio.to_thread(
            self.parts.task_execution.start_snapshots, proposal, key,
            lambda current: self.retry_baseline(proposal, previous, report, key, current)))
        if resume_previous:
            relayed = previous.get("task_relay")
        else:
            relayed = choice != "direct" and (choice != "recommended" or preview["pick"]["chosen"] in ("first", "second"))
        return await self.parts.task_execution.launch_approved_task(candidate, proposal, agent, snapshots["baseline"],
                                                "custom" if relayed else "direct", actual,
                                                continue_session=False, retry=retry, snapshots=snapshots)
