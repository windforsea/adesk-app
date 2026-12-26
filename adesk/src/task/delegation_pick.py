from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from ..texts import server_text
import logging
import re
from pathlib import Path

from ..executor import model_bench
from ..executor.executor_pick import DEFAULT_THRESHOLDS, pick_executor
from ..identity import CLI_NAMES, CLI_PROVIDERS
from ..project.room_recipient import validate_agent_profile
from ..executor.model_availability import AvailabilityCache, load_known_models
from ..fileio import atomic_json, read_json
from ..storage.store_settings import STEP_DEFAULTS
from . import delegation_states

logger = logging.getLogger(__name__)


def cli_agents(agents, cli):
    return (agent for agent in agents if CLI_NAMES.get(agent["name"]) == cli)


def task_enabled(agent):
    return agent.get("installed") and agent.get("task_enabled")


def find_task_agent(agents, cli):
    return next((agent for agent in cli_agents(agents, cli) if task_enabled(agent)), None)


def validated_task_agent(settings, executor, model_choices):
    cli = executor["cli"]
    agent = find_task_agent(settings["agents"], cli)
    if agent is None:
        if isinstance(cli, str) and cli in CLI_PROVIDERS and not any(
                item.get("installed") for item in cli_agents(settings["agents"], cli)):
            raise ValueError(server_text(settings, "cli_not_installed", name=CLI_PROVIDERS[cli]))
        raise ValueError(server_text(settings, "task_executor_not_supported"))
    validate_agent_profile(agent, executor["model"], executor["effort"], settings=settings,
                           allow_dedicated=True, choices=model_choices)
    return agent


def enabled_clis(settings):
    return {CLI_NAMES[a["name"]] for a in settings.get("agents", [])
            if task_enabled(a) and a.get("name") in CLI_NAMES}


def recommend_from_bench(settings, data_root, *, cli=None):
    data_dir = Path(__file__).resolve().parents[2] / "data"
    bench = model_bench.load_bench(data_dir / "model_bench.json")
    cli_map = model_bench.load_cli_map(data_dir / "model_cli_map.json")
    availability = AvailabilityCache(Path(data_root) / "model-availability.json",
                                     known_models=load_known_models(cli_map))
    judge = availability.judge if settings.get("model_availability_check", True) else None
    installed = {cli} if cli else enabled_clis(settings)
    table = model_bench.recommend_table(bench, cli_map, installed, settings, availability=judge)
    return dict(table=table, bench=bench, cli_map=cli_map, availability=availability, judge=judge)


def pick_for_settings(proposal, settings, usage, data_root, *, now=None):
    if not proposal.get("difficulty"):
        return dict(difficulty=None, first=None, second=None, chosen="direct",
                    reason=server_text(settings, "task_delegation_difficulty_missing"), source="수동 표", bench_failed=False)
    enabled = enabled_clis(settings)
    table = settings.get("delegation_table")
    source, fetched_at, failed = "수동 표", None, False
    availability = None
    if not isinstance(table, dict) or not table:
        source = "벤치 추천"
        try:
            loaded = recommend_from_bench(settings, data_root)
            table = loaded["table"]
            availability = loaded["availability"]
            fetched_at = loaded["bench"].get("fetched_at")
        except (OSError, ValueError, UnicodeError):
            table, failed = {}, True
    table = deepcopy(table)
    if availability is None:
        availability = AvailabilityCache(Path(data_root) / "model-availability.json")

    def eligible(item):
        return (isinstance(item, dict) and item.get("cli") in enabled
                and (not settings.get("model_availability_check", True)
                     or availability.judge(item["cli"], item.get("model"), item.get("effort")) is not False))

    for row in table.values():
        if not isinstance(row, dict):
            continue
        ranked = [item for item in (row.get("first"), row.get("second")) if eligible(item)]
        row.update(first=ranked[0] if ranked else None, second=ranked[1] if len(ranked) > 1 else None)
        if isinstance(row.get("candidates"), list):
            row["candidates"] = [item for item in row["candidates"] if eligible(item)]
    difficulty = proposal.get("difficulty")
    candidates = (table.get(difficulty) or {}).get("candidates") if source == "벤치 추천" else None
    result = pick_executor(table, difficulty, usage,
                           settings.get("executor_thresholds", DEFAULT_THRESHOLDS),
                           source, fetched_at, now=now or datetime.now(timezone.utc),
                           candidates=candidates, weekly_per_five_hour=settings.get("usage_weekly_per_five_hour", {}),
                           floor=settings.get("step_continue_five_hour", STEP_DEFAULTS["step_continue_five_hour"]), settings=settings)
    result["bench_failed"] = failed
    if result["chosen"] is None:
        result["chosen"] = "direct"
    return result


def reconcile(runtime_dir, unreadable=0):
    root = Path(runtime_dir)
    batches, cancelled, cancel_failed = [], 0, False
    for path in sorted((root / "delegation_batches").glob("*.json")):
        if not path.is_file() or not re.fullmatch(r"\d{8}T\d{6}Z-batch-[0-9a-f]{8}\.json", path.name):
            continue
        batch = read_json(path)
        if not isinstance(batch, dict) or not isinstance(batch.get("items"), list):
            unreadable += 1
            continue
        if delegation_states.is_batch_running(batch):
            delegation_states.transition_batch(batch, delegation_states.BATCH_CANCELLED)
            for item in batch["items"]:
                if delegation_states.is_item_active(item):
                    delegation_states.transition_item(item, delegation_states.ITEM_CANCELLED)
                    cancelled += 1
            try:
                atomic_json(path, batch)
            except OSError as exc:
                cancel_failed = True
                logger.warning("위임 묶음 취소 기록 저장 실패: path=%s errno=%s winerror=%s error=%s",
                               path, exc.errno, getattr(exc, "winerror", None), exc, exc_info=True)
        batches.append(batch)
    reports = []
    for batch in batches:
        for item in batch["items"]:
            if not isinstance(item, dict):
                continue
            executor = item.get("executor") or batch.get("executor")
            executor = executor if isinstance(executor, dict) else {}
            reports.append(dict(id=item.get("id", ""),
                delegate=" ".join(executor.get(key) if isinstance(executor.get(key), str) else ""
                                  for key in ("cli", "model", "effort")),
                assignment=item.get("assignment") if isinstance(item.get("assignment"), str) else "",
                **{"class": item.get("class") if isinstance(item.get("class"), str) else ""},
                attempt=item.get("attempt") if type(item.get("attempt")) is int else 0))
    warnings = []
    if cancel_failed:
        warnings.append("batch 진행 중 최종 보고: 취소 기록 실패")
    elif cancelled:
        warnings.append(f"batch 진행 중 최종 보고: 취소한 항목 {cancelled}건")
    if unreadable:
        warnings.append(f"읽지 못한 기록 {unreadable}건")
    return reports or None, " · ".join(warnings) or None
