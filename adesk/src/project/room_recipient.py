from __future__ import annotations

from ..texts import server_text
from ..identity import is_valid_agent_id
from ..storage.store_settings import get_settings
from ..usage.parse_helpers import model_limit_groups_for


def dedicated_card_models(provider):
    return {model for group in model_limit_groups_for(provider) for model in group["models"]}


def card_group(provider, card):
    return next((group for group in model_limit_groups_for(provider)
                 if group["group_key"] == card), None)


def validate_card_profile(agent, card, model, effort, *, settings=None):
    group = card_group(agent.get("name"), card)
    if group is None or model not in group["models"]:
        raise ValueError(server_text(settings, "project_card_model_unsupported"))
    validate_agent_profile(dict(agent, model=model), model, effort, settings=settings, allow_dedicated=True)


def card_profile(agent, card):
    group = card_group(agent.get("name"), card)
    if group is None:
        return None
    saved = agent.get("card_profiles", {}).get(card)
    if saved is not None:
        validate_card_profile(agent, card, saved["model"], saved["effort"])
        return dict(saved)
    model = group["models"][0]
    for effort in dict.fromkeys([agent.get("effort"), "low", "medium", "high", "xhigh", "max", "ultra"]):
        try:
            validate_card_profile(agent, card, model, effort)
        except ValueError:
            continue
        return dict(model=model, effort=effort)


def _with_card(target, card):
    result = {"target": target}
    if card_group(target.split("(", 1)[0], card):
        result["card"] = card
    return result


MODELS = {
    "Codex": {"gpt-6.2-sol", "gpt-6.1-terra", "gpt-6.3-astra", "gpt-6-luna"},
    "Claude": {"claude-opus-5-5", "claude-sonnet-5-5", "claude-fable-5-2", "claude-haiku-5-5"},
    "Antigravity": {"gemini-4-hydrogen", "gemini-helium", "gemini-4-carbon", "gemini-4-neon"},
}
EFFORTS = {"none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"}


def usable_agents(agents):
    return [
        agent for agent in (agents or [])
        if isinstance(agent, dict)
        and is_valid_agent_id(agent.get("identity"))
        and agent.get("installed")
        and agent.get("chat_enabled")
    ]


def _configured_agents(agents):
    return [
        agent for agent in (agents or [])
        if isinstance(agent, dict)
        and is_valid_agent_id(agent.get("identity"))
    ]


def default_recipient_target(settings=None):
    agents = (settings or {}).get("agents") or []
    usable = usable_agents(agents)
    if not usable:
        return ""
    last = (settings or {}).get("last_recipient_target", "")
    if isinstance(last, str) and any(agent["identity"] == last for agent in usable):
        return last
    return usable[0]["identity"]


def default_recipient(settings=None):
    target = default_recipient_target(settings)
    card = (settings or {}).get("last_recipient_card", "") if target == (settings or {}).get("last_recipient_target") else ""
    return _with_card(target, card) if target else None


def validate_agent_profile(agent, model, effort, *, settings=None, allow_dedicated=False):
    if not isinstance(agent, dict):
        raise ValueError(server_text(settings, "project_agent_unavailable"))
    if not isinstance(model, str) or not model.strip() or model == "default":
        raise ValueError(server_text(settings, "project_model_unsupported"))
    if not isinstance(effort, str) or effort not in EFFORTS:
        raise ValueError(server_text(settings, "project_effort_unsupported"))
    if not allow_dedicated and model in dedicated_card_models(agent.get("name")):
        raise ValueError(server_text(settings, "project_model_unsupported"))
    if model not in MODELS.get(agent.get("name"), set()) | {agent.get("model")}:
        raise ValueError(server_text(settings, "project_model_unsupported"))
    allowed = {"low", "medium", "high", "xhigh", "max"}
    if agent.get("name") == "Codex":
        allowed = allowed | {"ultra"}
    if agent.get("name") == "Antigravity":
        allowed = {"low", "medium", "high"}
        if model in ("gemini-4-hydrogen", "gemini-helium", "gemini-4-neon"):
            allowed.add("xhigh")
    elif model == "gpt-6-luna":
        allowed = allowed - {"ultra"}
    if effort not in allowed:
        raise ValueError(server_text(settings, "project_effort_unsupported"))


def validate_recipient(value, agents=None, *, settings=None):
    if (not isinstance(value, dict) or set(value) not in ({"target"}, {"target", "card"})
            or any(not isinstance(v, str) for v in value.values())):
        raise ValueError(server_text(settings, "project_recipient_target_required"))
    target = value["target"]
    if not is_valid_agent_id(target):
        raise ValueError(server_text(settings, "project_recipient_target_invalid"))
    if "card" in value and not card_group(target.split("(", 1)[0], value["card"]):
        raise ValueError(server_text(settings, "project_recipient_card_unsupported"))
    if agents is None:
        return
    if not any(a["identity"] == target for a in usable_agents(agents)):
        raise ValueError(server_text(settings, "project_recipient_unavailable"))


def normalize_recipient(value, settings=None):
    if not isinstance(value, dict) or any(not isinstance(v, str) for v in value.values()):
        raise ValueError(server_text(settings, "project_recipient_target_required"))
    keys = set(value)
    if keys in ({"target"}, {"target", "card"}):
        target = value["target"]
        if target == "ALL":
            return default_recipient(settings)
        validate_recipient({"target": target}, settings=settings)
    elif keys == {"target", "model", "effort"}:
        target, model, effort = (value[k] for k in ("target", "model", "effort"))
        if target == "ALL":
            if model != "default" or effort != "":
                raise ValueError(server_text(settings, "project_recipient_none_defaults"))
            return default_recipient(settings)
        if not is_valid_agent_id(target) or not model.strip() or model == "default" or effort not in EFFORTS:
            raise ValueError(server_text(settings, "project_recipient_profile_invalid"))
    else:
        raise ValueError(server_text(settings, "project_recipient_target_required"))
    known = _configured_agents((settings or {}).get("agents"))
    if known:
        if any(agent["identity"] == target for agent in known):
            return _with_card(target, value.get("card"))
        return default_recipient(settings)
    return _with_card(target, value.get("card"))


def normalize_state_recipients(state):
    settings = get_settings(state)
    for room in state.get("rooms", []):
        if "recipient" not in room:
            continue
        normalized = normalize_recipient(room["recipient"], settings)
        if normalized is None:
            room.pop("recipient", None)
        else:
            room["recipient"] = normalized


def room_toggle(room, settings, key):
    if key not in ("executor_auto", "task_session_auto_reset"):
        raise ValueError(server_text(settings, "project_room_toggle_key_invalid"))
    return room.get(key) is True
