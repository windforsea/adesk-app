from __future__ import annotations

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
