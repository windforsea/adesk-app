from __future__ import annotations

from .ledger import _usage_call
from .pricing import DELEGATION_USAGE_ENGINE, estimate_cost


def task_cost(request_usage, agent_engine, model, effort, delegations, called_at) -> dict | None:
    rows = []

    def append(role, cli, engine, row_model, row_effort, usage, stamp):
        call = _usage_call(engine, row_model, usage, stamp, row_effort)
        tokens = call["tokens"]
        cost = estimate_cost(row_model or "", tokens, call["max_request_input"], stamp)
        rows.append(dict(role=role, cli=cli, model=row_model, effort=row_effort,
                         input=tokens["input"] + tokens["cache_write_5m"] + tokens["cache_write_1h"],
                         cache_read=tokens["cache_read"], output=tokens["output"],
                         usd=cost["usd"], flags=cost["flags"]))

    for record in delegations or []:
        if record.get("version") != 1:
            continue
        delegate = record["delegate"]
        cli = delegate["cli"]
        usage = record.get("usage") or {}
        append("delegate", cli, DELEGATION_USAGE_ENGINE[cli], delegate.get("model"), delegate.get("effort"),
               usage, record.get("started_at") or called_at)
    if request_usage:
        cli = {"Codex": "codex", "Claude": "claude", "Antigravity": "agy"}[agent_engine]
        direct_engine = ("Claude" if agent_engine == "Antigravity" and (
            "cache_read_input_tokens" in request_usage
            or "cache_creation_input_tokens" in request_usage) else agent_engine)
        append("direct", cli, direct_engine, model, effort, request_usage, called_at)
    if not rows:
        return None
    return dict(rows=rows, total=dict(usd=sum(row["usd"] for row in rows if row["usd"] is not None),
                                     unpriced=sum(row["usd"] is None for row in rows)))
