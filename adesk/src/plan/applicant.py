from __future__ import annotations

from ..conversation.ai_messages import incoming_round
from ..conversation.basics import all_messages, all_requests, find_run
from ..message_rules import is_human_message
from ..storage.chat_record import deliveries
from ..storage.store_settings import setting_value
from .proposals_state import find_proposal


def is_applicant_call(state, proposal_or_task, request):
    if proposal_or_task and proposal_or_task.get("kind") == "task":
        proposal_or_task = find_proposal(state, proposal_or_task.get("proposal_id"))
    agent_id = (request or {}).get("agent_id")
    if not agent_id or not proposal_or_task or proposal_or_task.get("agent_id") != agent_id:
        return False
    model = request.get("model")
    if not model:
        model = next((agent.get("model") for agent in setting_value(state, "agents", [])
                      if agent["identity"] == agent_id), None)
    return bool(model) and model == proposal_or_task.get("model")


def _is_ai_reply(state, request):
    run_id = request.get("run_id")
    if incoming_round(state, find_run(state, run_id)) < 1:
        return False
    return not any(message.get("room_id") == request.get("room_id") and is_human_message(message)
                   and (message.get("run_id") == run_id or deliveries(message, run_id=run_id))
                   for message in all_messages(state))


def relay_effort(state, proposal):
    room_id = proposal.get("room_id")
    chat = next((request for request in reversed(all_requests(state))
                 if request.get("kind") in ("chat", "mention", "discussion") and request.get("effort")
                 and request.get("room_id") == room_id and not request.get("work_root")
                 and is_applicant_call(state, proposal, request) and not _is_ai_reply(state, request)), None)
    if chat is None:
        return proposal.get("effort")
    chosen_at = max([proposal.get("created_at") or "", *(
        message["created_at"] for message in all_messages(state)
        if message.get("purpose") == "relay_switch" and message.get("room_id") == room_id)])
    return chat["effort"] if chat["created_at"] > chosen_at else proposal.get("effort")
