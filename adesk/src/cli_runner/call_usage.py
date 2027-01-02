# -*- coding: utf-8 -*-
from __future__ import annotations

import json
from copy import deepcopy
from typing import List


def merge_call_usage(first: dict, second: dict) -> dict:
    merged = deepcopy(second)
    merged.update(deepcopy(first))
    for key in first.keys() & second.keys():
        if key in ("session_id", "max_request_input", "modelUsage"):
            continue
        if type(first[key]) in (int, float) and type(second[key]) in (int, float):
            merged[key] = first[key] + second[key]
    if "max_request_input" in merged:
        values = [value for value in (first.get("max_request_input"), second.get("max_request_input"))
                  if type(value) in (int, float)]
        merged["max_request_input"] = max(values) if values else None
    if isinstance(first.get("modelUsage"), dict) and isinstance(second.get("modelUsage"), dict):
        models = deepcopy(second["modelUsage"])
        for model, usage in first["modelUsage"].items():
            other = models.get(model)
            if isinstance(usage, dict) and isinstance(other, dict):
                combined = deepcopy(other)
                combined.update(deepcopy(usage))
                for key in usage.keys() & other.keys():
                    if type(usage[key]) in (int, float) and type(other[key]) in (int, float):
                        combined[key] = usage[key] + other[key]
                models[model] = combined
            else:
                models[model] = deepcopy(usage)
        merged["modelUsage"] = models
    return merged


def _token_sum(usage: dict, keys: tuple) -> int:
    return sum(usage[key] for key in keys if type(usage.get(key)) is int)


def split_context_usage(engine: str, raw) -> dict:
    fields = {
        "Codex": ("input_tokens", "cached_input_tokens", "cache_write_input_tokens", "output_tokens"),
        "Claude": ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens"),
        "Antigravity": ("inputTokens", "cachedReadTokens", "cachedWriteTokens", "outputTokens"),
    }[engine]
    raw = raw if isinstance(raw, dict) else {}
    usage = {target: raw[source] for target, source in zip(
        ("input_tokens", "cache_read_tokens", "cache_write_tokens", "output_tokens"), fields)
        if type(raw.get(source)) is int and raw[source] >= 0}
    total_keys = ("input_tokens", "output_tokens")
    if engine == "Claude":
        total_keys += ("cache_read_tokens", "cache_write_tokens")
    elif engine == "Antigravity":
        total_keys += ("cache_read_tokens",)
    result = {"context_tokens": (sum(usage[key] for key in total_keys if key in usage)
                                 if any(key in usage for key in total_keys) else None)}
    if engine == "Codex" and "input_tokens" in usage:
        if all(key in usage for key in ("cache_read_tokens", "cache_write_tokens")):
            value = usage["input_tokens"] - usage["cache_read_tokens"] - usage["cache_write_tokens"]
            if value >= 0:
                usage["input_tokens"] = value
            else:
                usage.pop("input_tokens")
        else:
            usage.pop("input_tokens")
    if result["context_tokens"] is not None:
        result["context_usage"] = usage
    return result


class CodexCallUsage:
    fields = dict(inputTokens="input_tokens", cachedInputTokens="cached_input_tokens",
                  cacheWriteInputTokens="cache_write_input_tokens", outputTokens="output_tokens",
                  reasoningOutputTokens="reasoning_output_tokens")

    def __init__(self, resumed=False):
        self.baseline = None if resumed else {}
        self.total = {}
        self.last = {}
        self.max_input = None
        self.tokens = {}

    def feed(self, usage):
        total, last = usage.get("total", {}), usage.get("last", {})
        self.last = {field: last[key] for key, field in self.fields.items() if type(last.get(key)) is int}
        self.total = {field: total[key] for key, field in self.fields.items() if type(total.get(key)) is int}
        if self.baseline is None:
            self.baseline = {key: value - self.last.get(key, 0) for key, value in self.total.items()}
        self.tokens = {key: max(0, value - self.baseline.get(key, 0)) for key, value in self.total.items()}
        value = self.last.get("input_tokens")
        if value is not None:
            self.max_input = value if self.max_input is None else max(value, self.max_input)

    def next_turn(self):
        self.baseline = dict(self.total) if self.total else self.baseline
        self.tokens, self.last, self.max_input = {}, {}, None

    def result(self, thread_id):
        if not self.tokens:
            return {}
        return dict(self.tokens, max_request_input=self.max_input, session_id=thread_id)

    def context_tokens(self):
        return self.context_result()["context_tokens"]

    def context_result(self):
        return split_context_usage("Codex", self.last)


def json_output_event(line: str):
    try:
        event = json.loads(line)
    except (ValueError, TypeError):
        return None
    return event if isinstance(event, dict) else None


def json_output_events(lines):
    for line in lines:
        event = json_output_event(line)
        if event is not None:
            yield event


def _collect_call_usage(engine_name: str, stdout_lines: List[str], usage_data: dict) -> dict:
    return call_usage_from_events(engine_name, json_output_events(stdout_lines), usage_data)


class ClaudeCallUsage:
    input_keys = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")

    def __init__(self, events=()):
        self.init_id = self.result_id = None
        self.usage_init_id = self.usage_id = None
        self.max_input = None
        self.has_tokens = False
        self.compacted = False
        self.measurement = {"context_tokens": None}
        for event in events:
            self.feed(event)

    @staticmethod
    def _assistant_usage(event):
        if event.get("type") == "assistant":
            message = event.get("message")
            usage = message.get("usage") if isinstance(message, dict) else None
            if isinstance(usage, dict):
                return usage
        return None

    def feed(self, event):
        root = event.get("output") if isinstance(event.get("output"), dict) else event
        kind = root.get("type")
        sid = root.get("session_id")
        if kind == "system" and root.get("subtype") == "init":
            self.init_id = sid or self.init_id
            if isinstance(sid, str):
                self.usage_init_id = sid
        elif kind == "system" and root.get("subtype") == "compact_boundary":
            self.compacted = True
        elif isinstance(sid, str):
            self.usage_id = sid
        raw = self._assistant_usage(event)
        if kind == "result":
            self.result_id = sid or self.result_id
            usage = root.get("usage")
            iterations = usage.get("iterations") if isinstance(usage, dict) else None
            if isinstance(iterations, list) and iterations and isinstance(iterations[-1], dict):
                final = split_context_usage("Claude", iterations[-1])
                if final["context_tokens"] is not None:
                    self.measurement = final
        elif kind == "assistant":
            usage = raw if root is event else self._assistant_usage(root)
            if usage is not None:
                self.measurement = split_context_usage("Claude", usage)
        if raw is not None:
            if any(type(raw.get(key)) is int for key in self.input_keys):
                value = _token_sum(raw, self.input_keys)
                self.max_input = value if self.max_input is None else max(self.max_input, value)
            self.has_tokens = self.has_tokens or self.max_input is not None or type(raw.get("output_tokens")) is int

    def result(self, usage):
        if self.has_tokens or any(type(usage.get(key)) is int for key in (*self.input_keys, "output_tokens")):
            usage.update(max_request_input=self.max_input, session_id=self.usage_id or self.usage_init_id)
        return usage

    def session(self, fallback):
        result = {"session_id": self.init_id or self.result_id or fallback, **self.measurement}
        if self.compacted:
            result["compacted"] = True
        return result


def _grok_usage(meta):
    if not isinstance(meta, dict):
        return None
    usage = meta.get("usage")
    if isinstance(usage, dict) and usage:
        return usage
    return {key: value for key, value in meta.items() if key != "totalTokens"}


def call_usage_from_events(engine_name: str, events, usage_data: dict) -> dict:
    if engine_name == "Claude":
        return ClaudeCallUsage(events).result(usage_data)
    session_id = None
    max_input = None
    tokens = {}
    acp_seen = set()
    grok_turns = 0
    acp_fields = dict(inputTokens="input_tokens", outputTokens="output_tokens", thoughtTokens="thinking_tokens",
                      cachedReadTokens="cache_read_tokens", cachedWriteTokens="cache_write_tokens", totalTokens="total_tokens")
    if engine_name == "Grok":
        acp_fields = dict(inputTokens="input_tokens", outputTokens="output_tokens", reasoningTokens="thinking_tokens",
                          cachedReadTokens="cache_read_tokens", cacheCreationTokens="cache_write_tokens",
                          totalTokens="total_tokens")
    for event in events:
        if event.get("jsonrpc") != "2.0" or "id" not in event or "method" in event:
            continue
        result = event.get("result")
        if not isinstance(result, dict):
            continue
        if isinstance(result.get("sessionId"), str):
            session_id = result["sessionId"]
        raw = _grok_usage(result.get("_meta")) if engine_name == "Grok" else result.get("usage")
        if event["id"] in acp_seen or not isinstance(raw, dict):
            continue
        acp_seen.add(event["id"])
        for key, target in acp_fields.items():
            if type(raw.get(key)) is int:
                tokens[target] = tokens.get(target, 0) + raw[key]
        if engine_name == "Grok":
            if type(raw.get("inputTokens")) is int:
                grok_turns += 1
                if type(raw.get("modelCalls")) is int and raw["modelCalls"] == 1:
                    max_input = _token_sum(raw, ("inputTokens", "cachedReadTokens", "cacheCreationTokens"))
        elif any(type(raw.get(key)) is int for key in ("inputTokens", "cachedReadTokens")):
            value = _token_sum(raw, ("inputTokens", "cachedReadTokens"))
            max_input = value if max_input is None else max(max_input, value)
    if tokens:
        usage_data = {key: value for key, value in usage_data.items() if key not in acp_fields.values()}
        usage_data.update(tokens)
        usage_data.update(max_request_input=None if grok_turns > 1 else max_input,
                          session_id=session_id or usage_data.get("session_id"))
    return usage_data
