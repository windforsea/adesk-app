from __future__ import annotations

AS_OF = "2026-11-19"
GEMINI4_CACHE_WRITE_SURCHARGE_FROM = "2027-01-12"

PRICES = {
    "gpt-6-luna": dict(input=0.10, cache_write_5m=0.125, cache_write_1h=None, cache_read=0.01, output=0.50),
    "gpt-6-sol": dict(input=2.00, cache_write_5m=2.50, cache_write_1h=None, cache_read=0.20, output=10.00),
    "gpt-6.1-sol": dict(input=2.00, cache_write_5m=2.50, cache_write_1h=None, cache_read=0.10, output=10.00),
    "gpt-6.2-sol": dict(input=2.00, cache_write_5m=2.50, cache_write_1h=None, cache_read=0.10, output=10.00),
    "gpt-6.1-terra": dict(input=1.00, cache_write_5m=1.25, cache_write_1h=None, cache_read=0.05, output=5.00),
    "gpt-6-astra": dict(input=10.00, cache_write_5m=12.50, cache_write_1h=None, cache_read=1.00, output=50.00),
    "gpt-6.2-astra": dict(input=8.00, cache_write_5m=10.00, cache_write_1h=None, cache_read=0.40, output=40.00),
    "gpt-6.3-astra": dict(input=8.00, cache_write_5m=10.00, cache_write_1h=None, cache_read=0.40, output=40.00),
    "claude-haiku-5-5": dict(input=0.10, cache_write_5m=0.125, cache_write_1h=0.20, cache_read=0.01, output=0.50),
    "claude-sonnet-5-6": dict(input=2.00, cache_write_5m=2.50, cache_write_1h=4.00, cache_read=0.10, output=10.00),
    "claude-opus-5-6": dict(input=4.00, cache_write_5m=5.00, cache_write_1h=8.00, cache_read=0.20, output=20.00),
    "claude-sonnet-5-5": dict(input=2.00, cache_write_5m=2.50, cache_write_1h=4.00, cache_read=0.10, output=10.00),
    "claude-opus-5-5": dict(input=4.00, cache_write_5m=5.00, cache_write_1h=8.00, cache_read=0.20, output=20.00),
    "claude-fable-5-2": dict(input=8.00, cache_write_5m=10.00, cache_write_1h=16.00, cache_read=0.20, output=40.00),
    "claude-fable-5-1": dict(input=10.00, cache_write_5m=12.50, cache_write_1h=20.00, cache_read=0.25, output=50.00),
    "gemini-3.8-flash": dict(input=0.75, cache_write_5m=0.75, cache_write_1h=None, cache_read=0.075, output=3.75),
    "gemini-4-argon": dict(input=4.00, cache_write_5m=4.00, cache_write_1h=None, cache_read=0.20, output=20.00),
    "gemini-4-hydrogen": dict(input=1.50, cache_write_5m=1.50, cache_write_1h=None, cache_read=0.075, output=7.50),
    "gemini-helium": dict(input=1.50, cache_write_5m=1.50, cache_write_1h=None, cache_read=0.075, output=7.50),
    "gemini-4-carbon": dict(input=4.00, cache_write_5m=4.00, cache_write_1h=None, cache_read=0.20, output=20.00),
    "gemini-4-neon": dict(input=3.00, cache_write_5m=3.00, cache_write_1h=None, cache_read=0.15, output=15.00),
}
LONG_CONTEXT = {
    model: (272_000, {key: None if price is None else price * (1.5 if key == "output" else 2)
                     for key, price in prices.items()})
    for model, prices in PRICES.items() if model.startswith("gpt-6")
}
LONG_CONTEXT["claude-haiku-5-5"] = (
    100_000, dict(input=0.50, cache_write_5m=0.625, cache_write_1h=1.00, cache_read=0.05, output=2.50),
)
DELEGATION_USAGE_ENGINE = {"codex": "Codex", "claude": "Codex", "agy": "Antigravity", "grok": "Grok"}


def _integer(value) -> int:
    return value if type(value) is int else 0


def normalize_usage(engine: str, usage: dict) -> dict:
    tokens = dict(input=0, cache_write_5m=0, cache_write_1h=0, cache_read=0, output=0)
    tokens["input"] = _integer(usage.get("input_tokens"))
    tokens["output"] = _integer(usage.get("output_tokens"))
    if engine == "Codex":
        tokens["cache_read"] = _integer(usage.get("cached_input_tokens"))
        tokens["cache_write_5m"] = _integer(usage.get("cache_write_input_tokens"))
        tokens["input"] -= tokens["cache_read"] + tokens["cache_write_5m"]
    elif engine == "Claude":
        tokens["cache_read"] = _integer(usage.get("cache_read_input_tokens"))
        creation = usage.get("cache_creation")
        if isinstance(creation, dict) and any(type(creation.get(key)) is int for key in (
            "ephemeral_5m_input_tokens", "ephemeral_1h_input_tokens",
        )):
            tokens["cache_write_5m"] = _integer(creation.get("ephemeral_5m_input_tokens"))
            tokens["cache_write_1h"] = _integer(creation.get("ephemeral_1h_input_tokens"))
        else:
            tokens["cache_write_5m"] = _integer(usage.get("cache_creation_input_tokens"))
    elif engine == "Antigravity":
        tokens["cache_read"] = _integer(usage.get("cache_read_tokens"))
    elif engine == "Grok":
        tokens["cache_read"] = _integer(usage.get("cache_read_tokens"))
        tokens["cache_write_5m"] = _integer(usage.get("cache_write_tokens"))
    else:
        raise ValueError(f"지원하지 않는 engine: {engine}")
    return {key: max(0, value) for key, value in tokens.items()}


def company_of(model: str) -> str:
    if model.startswith(("gpt-", "codex-")):
        return "OpenAI"
    if model.startswith("claude-"):
        return "Anthropic"
    if model.startswith("gemini-"):
        return "Google"
    return "-"


def reasoning_tokens(engine: str, usage: dict) -> int:
    if engine == "Codex":
        return _integer(usage.get("reasoning_output_tokens"))
    if engine == "Claude":
        details = usage.get("output_tokens_details")
        return _integer(details.get("thinking_tokens")) if isinstance(details, dict) else 0
    if engine in ("Antigravity", "Grok"):
        return _integer(usage.get("thinking_tokens"))
    raise ValueError(f"지원하지 않는 engine: {engine}")


def _price_key(model: str) -> str:
    return model[:-len("[1m]")] if model.endswith("[1m]") else model


def estimate_cost(model: str, tokens: dict, max_request_input=None,
                  called_at: str | None = None) -> dict:
    key = _price_key(model)
    if key not in PRICES:
        return {"usd": None, "parts": {}, "flags": ["단가 없음"]}
    prices = PRICES[key]
    counts = {key: max(0, _integer(tokens.get(key))) for key in prices}
    flags = []
    if key in LONG_CONTEXT:
        threshold, long_prices = LONG_CONTEXT[key]
        if type(max_request_input) is int and max_request_input > threshold:
            prices = long_prices
            flags.append("long_context")
        elif max_request_input is None and sum(counts[key] for key in prices if key != "output") > threshold:
            flags.append("장문 판정 불가")
    if (key.startswith("gemini-4") or key == "gemini-helium") and called_at is not None and called_at[:10] >= GEMINI4_CACHE_WRITE_SURCHARGE_FROM:
        flags.append("Gemini 캐시 규칙 재확인")
    parts = {key: counts[key] * (price if price is not None else prices["cache_write_5m"]) / 1_000_000
             for key, price in prices.items()}
    return {"usd": sum(parts.values()), "parts": parts, "flags": flags}
