from ..texts import server_text
import os
import json
import sys
from datetime import datetime, timezone

_KEY_NAME = "ADESK_ANTHROPIC_API_KEY"
_CACHE_1H_NAME = "ENABLE_PROMPT_CACHING_1H"


def registry_key():
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as registry:
            value, kind = winreg.QueryValueEx(registry, _KEY_NAME)
            return value if kind in (winreg.REG_SZ, winreg.REG_EXPAND_SZ) else None
    except OSError:
        return None


def _read_key():
    value = os.environ.get(_KEY_NAME)
    if value is None and sys.platform == "win32":
        value = registry_key()
    return value.strip() if isinstance(value, str) else ""


def key_present():
    return bool(_read_key())


def enabled(settings):
    return settings.get("claude_api_fallback") is True and key_present()


def _exhausted(remaining, name, now):
    from ..executor.executor_pick import window_percent
    from ..usage.common import parse_timestamp

    window = remaining.get(name + "_window") or {}
    reset = parse_timestamp(window.get("resets_at"))
    if reset is not None and reset <= now:
        return False
    return (window.get("status") in ("exhausted", "rejected")
            or window_percent(remaining, name) == 0)


def decide_billing(settings, usage):
    if not enabled(settings):
        return None
    from ..executor.executor_pick import candidate_usage

    remaining = candidate_usage(usage or {}, {"cli": "claude"})
    now = datetime.now(timezone.utc)
    if any(_exhausted(remaining, name, now) for name in ("weekly", "five_hour")):
        return "api"
    return "subscription"


def apply_env(env, billing):
    if billing not in ("subscription", "api"):
        return env
    key = _read_key()
    if not key:
        return env
    result = dict(env)
    result.pop(_KEY_NAME, None)
    if billing == "api":
        result["ANTHROPIC_API_KEY"] = key
        result[_CACHE_1H_NAME] = "1"
    else:
        result.pop("ANTHROPIC_API_KEY", None)
    return result


def reader_env(env):
    result = dict(env)
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", _KEY_NAME):
        result.pop(name, None)
    return result


def error_texts(stdout_lines):
    texts = []
    for line in stdout_lines:
        try:
            event = json.loads(line)
        except (ValueError, TypeError):
            continue
        if not isinstance(event, dict):
            continue
        if isinstance(event.get("output"), dict):
            event = event["output"]
        kind = event.get("type")
        if kind == "result" and (event.get("is_error") or event.get("errors") or event.get("error")):
            texts.append(str([event.get(key) for key in ("result", "error", "errors")]))
        elif kind == "assistant" and event.get("error"):
            texts.append(str([event.get("error"), event.get("message")]))
    return texts


def credit_exhausted(stdout_lines):
    return any("credit balance is too low" in text.casefold() for text in error_texts(stdout_lines))


def ignores_subscription(settings, candidate):
    return isinstance(candidate, dict) and candidate.get("cli") == "claude" and enabled(settings or {})


def should_retry(settings, request, result, attempted):
    return (not attempted and ignores_subscription(settings, {"cli": request.get("executor", {}).get("cli")})
            and request.get("billing") != "api" and bool(result.get("exhaustion"))
            and result["exhaustion"].get("kind") != "api_credit")


def exhaustion_text(settings, request, exhausted, number, reset_text, window=None):
    if exhausted.get("kind") == "api_credit":
        return server_text(settings, "cli_billing_credit_stop", number=number)
    limit = server_text(settings, "executor_window_" + window) + " " if window in ("five_hour", "weekly") else ""
    text = server_text(settings, "cli_billing_usage_stop", number=number, limit=limit, reset=reset_text)
    if (request.get("executor", {}).get("cli") == "claude"
            and settings.get("claude_api_fallback") is True and not key_present()):
        text += server_text(settings, "cli_billing_no_key")
    return text
