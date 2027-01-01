from __future__ import annotations

from collections import Counter
from hashlib import sha256
from pathlib import Path

from ...conversation import request_states
from ...conversation.basics import all_runs
from ...identity import is_valid_agent_id
from ...plan.progress import run_steps
from ...plan.proposals_state import all_proposals
from ...project.room_recipient import default_recipient, usable_agents
from ...storage.store import normalize_project_root
from ...storage.store_settings import get_settings, setting_value
from ...texts import server_text


def running_room_ids(state, active_tasks=()):
    return {
        run.get("room_id")
        for run in all_runs(state)
        if run.get("status") in request_states.ACTIVE or run.get("id") in active_tasks
    }


def _rooms(state, tasks, name, settings):
    if setting_value(state, "deleted_at"):
        return {}
    running = running_room_ids(state, tasks)
    plans = {}
    for proposal in all_proposals(state):
        progress = proposal.get("plan_progress") or {}
        if progress.get("execution") == "running":
            plans[proposal["room_id"]] = dict(plan=Path(proposal["plan_path"]).name, steps=run_steps(progress))
    agents = [agent["identity"].split("(", 1)[0] for agent in usable_agents(settings.get("agents"))]
    fallback = default_recipient(settings) or {}
    result = {}
    for room in state.get("rooms", []):
        if room.get("deleted_at") is not None or room.get("archived") or room.get("hub"):
            continue
        rid = room["id"]
        target = (room.get("recipient") or fallback).get("target")
        result[rid] = dict(project=name, room=room.get("title", ""),
                           recipient=target.split("(", 1)[0] if is_valid_agent_id(target) else None,
                           usable_agents=agents, last_activity=room.get("last_message_at") or room.get("created_at"),
                           running=rid in running, **plans.get(rid, {}))
    return result


def _assign_ids(rows):
    hashes = {key: sha256("\0".join(key).encode()).hexdigest() for key in rows}
    size = 10
    pending = hashes
    targets = {}
    while pending:
        counts = Counter(value[:size] for value in pending.values())
        collisions = {}
        for key, value in pending.items():
            short = value[:size]
            if counts[short] > 1 and size < len(value):
                collisions[key] = value
            elif counts[short] == 1:
                rows[key]["target_id"] = short
                targets[short] = key
        pending = collisions
        size += 2
    return targets


def project_name(root, computer, settings):
    return server_text(settings, "project_this_computer") if root == computer else Path(root).name


async def catalog(projects):
    core = projects.core
    if setting_value(core.state, "ai_messages", True) is False:
        raise ValueError(server_text(get_settings(core.state), "ai_messages_disabled"))
    computer, roots, loaded = await projects._listing_sources()
    settings = get_settings(core.state)
    rows = {}
    errors = []
    for root in dict.fromkeys(map(normalize_project_root, roots)):
        name = project_name(root, computer, settings)
        exists = True
        try:
            if projects._listing_open(root):
                exists = Path(root).is_dir()
                if not exists:
                    raise FileNotFoundError
                with core.project_context(root):
                    rooms = _rooms(core.state, core.tasks, name, get_settings(core.state))
            elif root in loaded:
                state, error, exists = loaded[root]
                if error is not None:
                    raise ValueError from error
                rooms = _rooms(state, (), name, settings)
            else:
                continue
            rows.update({(root, rid): room for rid, room in rooms.items()})
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            reason = "project_listing_unreadable" if exists else "project_path_missing"
            errors.append(dict(project=name, reason=server_text(settings, reason)))
    targets = _assign_ids(rows)
    return dict(rooms=[row for row in rows.values() if "target_id" in row], errors=errors), targets
