from __future__ import annotations


def all_proposals(state):
    return state.get("proposals") or []


def find_proposal(state, proposal_id):
    if proposal_id is None:
        return None
    return next((proposal for proposal in all_proposals(state)
                 if isinstance(proposal, dict) and proposal.get("id") == proposal_id), None)


def require_proposal(state, proposal_id):
    return next(proposal for proposal in all_proposals(state) if proposal.get("id") == proposal_id)


def append_proposal(state, proposal):
    state.setdefault("proposals", []).append(proposal)
    return proposal


def set_proposals(state, proposals):
    state["proposals"] = proposals


def plan_file_retention_map(state):
    return state.get("plan_file_retention", {})


def set_plan_file_retention(state, plan_path, retain):
    state.setdefault("plan_file_retention", {})[plan_path] = retain
