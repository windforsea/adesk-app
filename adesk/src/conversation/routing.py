# -*- coding: utf-8 -*-
from . import request_states
from ..plan.proposals_state import find_proposal
from ..project.rooms_state import require_room
from ..storage.store_settings import setting_value
from .basics import new_uuid
from .session_resume import session_slot


def live_input_open(run, request_id=None):
    if not run.get("live_input_active"):
        return False
    owner = run.get("live_input_request_id")
    return request_id is None or owner is None or owner == request_id


def scheduled_agents(run):
    participants = run.get("participants", [])
    turn = run.get("turn", 0) - run.get("live_turns", 0)
    remaining = run.get("max_turns", len(participants)) - run.get("turn", 0)
    return list(dict.fromkeys(participants[turn:turn + remaining]))


def route_targets(state, room_id, mentioned, profiles=None):
    room = require_room(state, room_id)
    pending = {m["relay_pending"] for m in state.get("messages", []) if m.get("relay_pending")}
    relaying = {q.get("run_id") for q in state.get("requests", []) if q.get("id") in pending
                and q.get("kind") == "task_relay" and q.get("status") in request_states.ACTIVE}
    runs = [r for r in state.get("runs", []) if r.get("room_id") == room_id
            and r.get("kind") != "discussion" and not r.get("stopped_by_user") and not r.get("live_input_interrupting")
            and (r.get("status") in request_states.ACTIVE or r.get("id") in relaying)]
    by_run = {run["id"]: [] for run in runs}
    task_runs = {run["id"] for run in runs if run.get("kind") == "task"}
    tasks = []
    for request in state.get("requests", []):
        run_id = request.get("run_id")
        if run_id not in by_run:
            continue
        by_run[run_id].append(request)
        if (run_id in task_runs and request.get("kind") == "task"
                and request.get("status") == request_states.RUNNING and request.get("applicant_agent_id")):
            tasks.append(request)
    calls = {}
    scheduled = {}
    task_calls = {}
    defaults = {a["identity"]: a for a in setting_value(state, "agents", [])}

    def model_of(agent, profile):
        return (profile or {}).get("model") or defaults.get(agent, {}).get("model")

    def slot(agent, profile):
        return session_slot(agent, model_of(agent, profile))

    def call_key(agent, profile):
        return slot(agent, profile), model_of(agent, profile)

    applicants = {call_key(q["agent_id"], q): q["applicant_agent_id"] for q in tasks}
    task_ids = {call_key(q["applicant_agent_id"], find_proposal(state, q.get("proposal_id"))): q["id"]
                for q in tasks}
    if tasks:
        mentioned = list(dict.fromkeys(applicants.get(call_key(agent, (profiles or {}).get(agent)), agent)
                                       for agent in mentioned))

    for run in runs:
        for request in by_run[run["id"]]:
            if (request.get("kind") == "assertion_judge"
                    or slot(request["agent_id"], request) in room.get("chat_session_cleared", [])):
                continue
            active = request.get("status") in request_states.ACTIVE
            live = (live_input_open(run, request["id"]) and request.get("status") == request_states.COMPLETED
                    and not request.get("process_request_id"))
            if not (active or live):
                continue
            if request.get("kind") == "task":
                if request.get("continue_session_id"):
                    task_calls[call_key(request["agent_id"], request)] = (run, request, "task")
            elif request.get("kind") == "task_relay":
                task_calls.setdefault(call_key(request["agent_id"], request), (run, request, "live"))
            else:
                calls.setdefault(call_key(request["agent_id"], request), (run, request,
                    "scheduled" if (
                        request.get("status") == request_states.QUEUED or request.get("input_started") is False) else "live"))
        if run.get("kind") != "task":
            for agent in scheduled_agents(run):
                if slot(agent, (run.get("agent_profiles") or {}).get(agent)) in room.get("chat_session_cleared", []):
                    continue
                scheduled.setdefault(call_key(agent, (run.get("agent_profiles") or {}).get(agent)),
                                     (run, None, "scheduled"))
    routes, fresh = [], []
    for agent in mentioned:
        key = call_key(agent, (profiles or {}).get(agent))
        binding = task_calls.get(key) or calls.get(key) or scheduled.get(key)
        if binding and key in task_ids:
            run, request, _ = binding
            bound_task = run.get("task_review_request_id") or (request or {}).get("implementation_task_request_id")
            if bound_task != task_ids[key] and (request or {}).get("kind") != "task_relay":
                binding = None
        if binding is None:
            fresh.append(agent)
            continue
        run, request, kind = binding
        routes.append(dict(agent_id=agent, run_id=run["id"], request_id=request["id"] if request else None,
                           kind=kind, status="queued", reason="unsupported",
                           delivery_id=None))
    return routes, fresh


def new_run(room, text, agents, profiles, target, now, client_message_id):
    run = dict(id=new_uuid(), room_id=room["id"], mode="mention", kind="mention",
               agent_profiles=profiles,
               participants=agents, turn=0, max_turns=len(agents), stage_index=None, root_text=text,
               followup=None, created_at=now, updated_at=now, pending_request_id=None, target=target)
    request_states.transition_run(run, request_states.QUEUED)
    if client_message_id:
        run["client_message_id"] = client_message_id
    return run
