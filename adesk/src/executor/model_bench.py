from __future__ import annotations

from ..identity import CLI_PROVIDERS
from ..texts import server_text
import json
import math
from pathlib import Path

from ..storage.store_settings import is_finite_number as _number
from ..usage.parse_helpers import usage_group_key, usage_window_key

DEFAULT_MIN_CONTEXT = {"mechanical": None, "small": 200000, "standard": 200000, "complex": 200000, "expert": 200000}
ORCHESTRATOR_MIN_SCORE = 0.50
DEFAULT_COST_TOLERANCE = 0.05
SURPLUS_FACTOR_FLOOR = 0.05
SHORTFALL_PENALTY_RATE = 20
NUMERIC_FIELDS = ("index", "cost_per_task")


def _require(condition, field, expected):
    if not condition:
        raise ValueError(server_text(None, "bench_field_required", field=field, expected=server_text(None, expected)))


def _read_json(path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(server_text(None, "bench_json_invalid", path=path, detail=exc)) from exc
    _require(isinstance(data, dict), "$", "bench_expect_object")
    return data


def load_bench(path, *, tolerate_invalid_index=False) -> dict:
    data = _read_json(path)
    _require(type(data.get("schema")) is int and data["schema"] == 2, "schema", "bench_expect_integer_two")
    for field in ("fetched_at",):
        _require(isinstance(data.get(field), str) and bool(data[field]), field, "bench_expect_text")
    _require("index_version" in data and (data["index_version"] is None or isinstance(data["index_version"], str)),
             "index_version", "bench_expect_text_or_null")
    _require(isinstance(data.get("agents"), list), "agents", "bench_expect_list")
    scores = data.setdefault("min_scores", {})
    _require(isinstance(scores, dict) and not set(scores) - set(DEFAULT_MIN_CONTEXT),
             "min_scores", "bench_expect_difficulty_object")
    for difficulty, score in scores.items():
        _require(_number(score), f"min_scores.{difficulty}", "bench_expect_number")
    names = set()
    for index, model in enumerate(data["agents"]):
        prefix = f"agents[{index}]"
        _require(isinstance(model, dict), prefix, "bench_expect_object")
        for field in ("label", "agent"):
            _require(isinstance(model.get(field), str) and bool(model[field]), f"{prefix}.{field}", "bench_expect_text")
        _require(model["label"] not in names, f"{prefix}.label", "bench_expect_unique_label")
        names.add(model["label"])
        for field in ("model", "creator", "basis"):
            _require(field in model and (model[field] is None or isinstance(model[field], str)),
                     f"{prefix}.{field}", "bench_expect_text_or_null")
        for field in NUMERIC_FIELDS:
            if field == "index" and tolerate_invalid_index:
                continue
            _require(field in model and (model[field] is None or _number(model[field])),
                     f"{prefix}.{field}", "bench_expect_number_or_null")
        for field in ("unavailable", "estimated"):
            _require(type(model.get(field)) is bool, f"{prefix}.{field}", "bench_expect_boolean")
    return data


def select_title_candidate(bench, cli_map, candidates):
    scored = []
    for candidate in candidates:
        scores = [row["index"] for row in bench["agents"]
                  if _number(row.get("index")) and (target := cli_map["models"].get(row["label"]))
                  and all(target.get(key) == candidate.get(key) for key in ("cli", "model", "effort"))]
        scored.append(dict(candidate, index=max(scores) if scores else None))
    return max(scored, key=lambda row: (row["index"] is not None,
                                       row["index"] if row["index"] is not None else 0)) if scored else None


def model_tiers(bench, cli_map) -> dict:
    scores = bench.get("min_scores", {})
    thresholds = [scores[d] for d in DEFAULT_MIN_CONTEXT if _number(scores.get(d))]
    if len(thresholds) == len(DEFAULT_MIN_CONTEXT) and ORCHESTRATOR_MIN_SCORE > max(thresholds):
        thresholds.append(ORCHESTRATOR_MIN_SCORE)
    tiers = {}
    for row in bench["agents"]:
        target = cli_map["models"].get(row["label"])
        if not target or not thresholds or not _number(row.get("index")):
            continue
        key = f"{target['model']}|{target['effort']}"
        tier = max(1, sum(row["index"] >= score for score in thresholds))
        tiers[key] = max(tiers.get(key, 1), tier)
    return tiers


def load_cli_map(path) -> dict:
    data = _read_json(path)
    _require(type(data.get("version")) is int and data["version"] == 2, "version", "bench_expect_integer_two")
    _require(isinstance(data.get("models"), dict), "models", "bench_expect_object")
    divisors = data.get("recommendation_cost_divisors", {})
    _require(isinstance(divisors, dict), "recommendation_cost_divisors", "bench_expect_object")
    for model, divisor in divisors.items():
        _require(_number(divisor) and divisor > 0,
                 f"recommendation_cost_divisors[{model!r}] (> 0)", "bench_expect_number")
    for name, target in data["models"].items():
        prefix = f"models[{name!r}]"
        _require(bool(name), prefix, "bench_expect_name")
        _require(isinstance(target, dict), prefix, "bench_expect_object")
        _require(isinstance(target.get("cli"), str) and target["cli"] in CLI_PROVIDERS, f"{prefix}.cli", "bench_expect_cli")
        for field in ("model", "effort"):
            _require(isinstance(target.get(field), str) and bool(target[field]), f"{prefix}.{field}", "bench_expect_text")
        for field in ("context_limit", "context_cap", "surcharge_above"):
            if field in target:
                _require(type(target[field]) is int and target[field] > 0,
                         f"{prefix}.{field}", "bench_expect_positive_integer")
        _require(("surcharge_above" in target) == ("surcharge_multiplier" in target),
                 f"{prefix}.surcharge_above/surcharge_multiplier", "bench_expect_both_or_none")
        if "surcharge_multiplier" in target:
            _require(_number(target["surcharge_multiplier"]) and target["surcharge_multiplier"] > 1,
                     f"{prefix}.surcharge_multiplier", "bench_expect_number_above_one")
    return data


def next_effort(bench, cli_map, cli, model, effort):
    scores = {}
    for row in bench["agents"]:
        target = cli_map["models"].get(row["label"], {})
        if target.get("cli") == cli and target.get("model") == model and _number(row.get("index")):
            level = target["effort"]
            scores[level] = max(scores.get(level, -math.inf), row["index"])
    levels = sorted(scores, key=lambda level: (scores[level], level))
    if effort not in levels or levels.index(effort) == len(levels) - 1:
        return None
    return levels[levels.index(effort) + 1]


def _candidates(bench, cli_map, installed_clis, availability=None):
    installed = set(installed_clis)
    rows = []
    for model in bench["agents"]:
        target = cli_map["models"].get(model["label"])
        score = model.get("index")
        if (target is None or target["cli"] not in installed or model["unavailable"]
                or not _number(score) or not _number(model.get("cost_per_task"))):
            continue
        cost = model["cost_per_task"]
        if availability is not None and availability(target["cli"], target["model"], target["effort"]) is False:
            continue
        contexts = [target[key] for key in ("context_limit", "context_cap", "surcharge_above") if key in target]
        context = min(contexts) if contexts else None
        rows.append((model, target, score, cost, context))
    return sorted(rows, key=lambda row: (row[3], -row[2], row[0]["label"]))


def surplus_factor(remaining, expected):
    return max(SURPLUS_FACTOR_FLOOR, (expected / max(remaining, 1)) ** 2)


def cost_j(candidate, minimum, floor, factor=1):
    score, price = candidate["index"], candidate["cost_per_task"]
    if minimum is None or floor is not None and score <= floor:
        return None
    c, penalty = None, 1.0
    if score < minimum:
        if floor is None:
            return None
        c = (minimum - score) / minimum
        penalty = 1.4 * math.exp(SHORTFALL_PENALTY_RATE * c)
    divisor = candidate.get("cost_divisor", 1)
    return dict(value=price / divisor * factor * penalty, price=price, divisor=divisor,
                factor=factor, penalty=penalty, c=c)


def cost_j_reason(calculation):
    if calculation is None:
        return server_text(None, "bench_last_resort")
    text = f"J ${calculation['value']:.2f} = ${calculation['price']:.2f}"
    if calculation["divisor"] != 1:
        text += f" ÷ {calculation['divisor']}"
    text += f" × {calculation['factor']:.2f} × {calculation['penalty']:.2f}"
    if calculation["c"] is not None:
        text += server_text(None, "bench_shortfall", shortage=calculation["c"])
    return text


def rank_cost_candidates(candidates, minimum, floor, tolerance=DEFAULT_COST_TOLERANCE, factors=None,
                         *, usage=None):
    if minimum is None:
        return None, None
    scored = [(item, cost_j(item, minimum, floor, (factors or {}).get(usage_window_key(item, usage), 1)))
              for item in candidates]
    ranked = [row for row in scored if row[1] is not None]
    pool = ranked or scored

    def pick(rows):
        if not rows:
            return None
        if ranked:
            lowest = min(row[1]["value"] for row in rows)
            rows = [row for row in rows if row[1]["value"] <= lowest * (1 + tolerance)]
        return min(rows, key=lambda row: (-row[0]["index"], row[0]["label"]))

    first = pick(pool)
    second = pick([row for row in pool if usage_group_key(row[0], usage) != usage_group_key(first[0], usage)]) if first else None
    return first, second


def recommend_table(bench, cli_map, installed_clis, settings=None, availability=None) -> dict:
    settings = settings if settings is not None else {}
    if not settings.get("model_availability_check", True):
        availability = None
    min_scores = dict(bench.get("min_scores", {}))
    overrides = settings.get("bench_min_scores", {})
    _require(isinstance(overrides, dict) and not set(overrides) - set(DEFAULT_MIN_CONTEXT),
             "bench_min_scores", "bench_expect_difficulty_keys")
    min_scores.update(overrides)
    for difficulty in min_scores:
        _require(_number(min_scores[difficulty]), f"bench_min_scores.{difficulty}", "bench_expect_number")
    context_overrides = settings.get("bench_min_context", {})
    _require(isinstance(context_overrides, dict) and not set(context_overrides) - set(DEFAULT_MIN_CONTEXT),
             "bench_min_context", "bench_expect_difficulty_keys")
    min_context = dict(DEFAULT_MIN_CONTEXT, **context_overrides)
    for difficulty, context in min_context.items():
        _require(context is None or type(context) is int and context > 0,
                 f"bench_min_context.{difficulty}", "bench_expect_positive_integer_or_null")
    tolerance = settings.get("bench_cost_tolerance", DEFAULT_COST_TOLERANCE)
    _require(_number(tolerance) and 0 <= tolerance <= 1, "bench_cost_tolerance", "bench_expect_ratio")
    original_rows = _candidates(bench, cli_map, installed_clis)
    rows = _candidates(bench, cli_map, installed_clis, availability) if availability is not None else original_rows
    account_filtered = len(rows) < len(original_rows)
    divisors = cli_map.get("recommendation_cost_divisors", {})
    result = {}
    difficulties = tuple(DEFAULT_MIN_CONTEXT)
    for level, difficulty in enumerate(difficulties):
        minimum = min_scores.get(difficulty)
        context = min_context[difficulty]
        contextual = [row for row in rows if minimum is not None and (
            context is None or row[4] is None or row[4] >= context)]
        floor = min_scores.get(difficulties[level - 1]) if level else 0
        candidates = [dict(
            {key: row[1].get(key) for key in ("cli", "model", "effort", "context_cap")},
            cost_divisor=divisors.get(row[1]["model"], 1),
            index=row[2], cost_per_task=row[3], context=row[4], label=row[0]["label"])
            for row in contextual]
        first, second = rank_cost_candidates(candidates, minimum, floor, tolerance)
        target = first[0] if first else None
        basis = (server_text(None, "bench_basis", index=target["index"], cost=target["cost_per_task"], minimum=minimum)
                 if first else server_text(None, "bench_no_candidate", minimum=minimum) if minimum is not None else server_text(None, "bench_no_minimum"))
        if first:
            basis += " · " + cost_j_reason(first[1])
        if context is not None:
            basis += server_text(None, "bench_context", context=context)
        if first and target.get("context_cap") is not None:
            basis += server_text(None, "bench_cap", cap=target["context_cap"])
        if first and next(row[0]["estimated"] for row in contextual if row[0]["label"] == target["label"]):
            basis += server_text(None, "bench_estimated")
        if account_filtered:
            basis += server_text(None, "bench_account_checked")
        result[difficulty] = {
            "first": {key: first[0].get(key) for key in ("cli", "model", "effort", "context_cap")} if first else None,
            "second": {key: second[0].get(key) for key in ("cli", "model", "effort", "context_cap")} if second else None,
            "basis": basis,
            "minimum": minimum,
            "floor": floor,
            "cost_tolerance": tolerance,
            "candidates": candidates,
        }
    return result
