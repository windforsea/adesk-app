from copy import deepcopy

from ...texts import server_text
from ...conversation.basics import find_message
from ...plan import lifecycle as plan_lifecycle
from ...identity import CLI_NAMES, canonical_ai
from ...project.room_recipient import validate_agent_profile
from ...project.rooms_state import active_room_id
from ...storage.store_settings import state_settings


def restore_executor(previous, proposal):
    fallback = ((previous.get("executor") if isinstance(previous, dict) else None)
                or proposal["executor"])
    try:
        main_cli = CLI_NAMES.get(canonical_ai(previous.get("agent_id"))) if isinstance(previous, dict) else None
    except ValueError:
        main_cli = None
    if (main_cli and isinstance(previous.get("model"), str) and previous["model"]
            and isinstance(previous.get("effort"), str) and previous["effort"]):
        return dict(cli=main_cli, model=previous["model"], effort=previous["effort"])
    return {k: fallback[k] for k in ("cli", "model", "effort")}


def selected_executor(boundary, choice, settings, *, validate=True):
    pick = boundary["pick"]
    if isinstance(choice, dict):
        selected, name, reason = deepcopy(choice), "custom", server_text(settings, "task_executor_custom")
    elif choice in ("first", "second"):
        selected, name, reason = pick.get(choice), choice, server_text(settings, "task_executor_first") if choice == "first" else server_text(settings, "task_executor_second")
    elif choice == "direct":
        selected, name, reason = boundary.get("direct"), choice, server_text(settings, "task_executor_direct")
    elif choice in ("recommended", "previous"):
        selected = boundary.get(choice)
        name = pick.get("chosen") if choice == "recommended" else "custom"
        name = name if name in ("first", "second", "direct") else "custom"
        reason = {"first": server_text(settings, "task_executor_first"), "second": server_text(settings, "task_executor_second"), "direct": server_text(settings, "task_executor_direct")}.get(name, server_text(settings, "task_executor_custom"))
    else:
        raise ValueError(server_text(settings, "task_executor_choice_invalid"))
    if not isinstance(selected, dict):
        raise ValueError(server_text(settings, "task_executor_rank_empty"))
    if isinstance(choice, dict) and set(selected) != {"cli", "model", "effort"}:
        raise ValueError(server_text(settings, "task_executor_custom_keys"))
    actual = {k: selected.get(k) for k in ("cli", "model", "effort")}
    if validate:
        agent = next((a for a in settings["agents"] if CLI_NAMES.get(a["name"]) == actual["cli"]
                      and a.get("installed") and a.get("task_enabled")), None)
        if agent is None:
            raise ValueError(server_text(settings, "task_executor_not_supported"))
        validate_agent_profile(agent, actual["model"], actual["effort"], settings=settings, allow_dedicated=True)
    return dict(actual, choice=name, reason=reason, source=pick.get("source"))


def _card_token(state, message_id):
    card = find_message(state, message_id) or {}
    return (card.get("step_boundary") or {}).get("token")


async def review_next_step(controller, message_id, version, values):
    proposal, report = plan_lifecycle.target(controller.core.state, message_id, version, card=True)
    if active_room_id(controller.core.state) != proposal["room_id"]:
        raise ValueError(server_text(None, "task_next_step_current_room"))
    boundary = proposal.get("step_boundary") or {}
    if (not isinstance(values, dict) or not boundary.get("token")
            or values.get("token") != boundary["token"] or boundary.get("state") != "waiting"
            or boundary.get("run_id") != report.get("run_id")):
        raise ValueError(server_text(None, "task_next_step_select_again"))
    if _card_token(controller.core.state, message_id) != boundary["token"]:
        raise ValueError(server_text(None, "task_next_step_review_changed"))
    if boundary.get("blocked_reason"):
        raise ValueError(boundary["blocked_reason"])
    choice = values.get("choice")
    shown_boundary = dict(boundary, direct=boundary.get("direct") or dict(
        cli=CLI_NAMES[canonical_ai(proposal["agent_id"])], model=proposal["model"], effort=proposal["effort"]))
    shown = selected_executor(shown_boundary, choice, state_settings(controller.core.state))
    busy = controller.parts.plan_records.plan_report_actions
    if proposal["id"] in busy:
        raise ValueError(server_text(None, "plan_result_busy"))
    busy.add(proposal["id"])
    try:
        fresh = await controller.step_boundary_decision(proposal)
        if fresh is None:
            controller.refresh_report_controls(proposal["id"])
            raise ValueError(server_text(None, "task_next_step_none"))
        current, report = plan_lifecycle.target(controller.core.state, message_id, fresh["approval_id"], card=True)
        if ((current.get("step_boundary") or {}).get("token") != boundary["token"]
                or _card_token(controller.core.state, message_id) != boundary["token"]):
            raise ValueError(server_text(None, "task_next_step_review_changed"))
        if (fresh.get("blocked_reason") or controller.core.storage_error
                or (report.get("evidence") or {}).get("commit_error")):
            raise ValueError(fresh.get("blocked_reason") or server_text(None, "task_next_step_report_commit_error"))
        actual = selected_executor(fresh, choice, state_settings(controller.core.state))
        controller.save_step_boundary(proposal["id"], fresh, message_id)
        ranks_changed = choice in ("first", "second") and any(
            (fresh["pick"].get(rank) or {}).get(k) != (boundary["pick"].get(rank) or {}).get(k)
            for rank in ("first", "second") for k in ("cli", "model", "effort"))
        if ranks_changed or any(actual[k] != shown[k] for k in ("cli", "model", "effort")):
            raise ValueError(server_text(None, "task_next_step_executor_changed"))
        return await controller.continue_step_boundary(proposal["id"], fresh, choice)
    finally:
        busy.discard(proposal["id"])
