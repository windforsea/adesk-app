from __future__ import annotations

import asyncio
import json
from pathlib import Path
import uuid

from ...conversation.basics import append_message_item
from ...identity import canonical_ai
from ...plan import lifecycle
from ...storage import chat_record
from ...storage.store_settings import get_settings
from ...texts import server_text
from .. import state_edit
from ..core import now_iso


def _candidates(settings, proposal):
    source = Path(__file__).resolve().parents[3] / "static/js/common/model_catalog.js"
    script = source.read_text(encoding="utf-8", errors="replace")
    catalog = json.loads(script.split("const MODEL_CATALOG = JSON.parse(`", 1)[1].split("`);", 1)[0])
    current = (proposal["agent_id"], proposal["model"])
    candidates = []
    for agent in settings.get("agents", []):
        if not agent.get("installed"):
            continue
        agent_id = agent["identity"]
        models = [model for model in catalog.get(agent["name"], ()) if (agent_id, model["id"]) != current]
        if models:
            candidates.append(dict(agent_id=agent_id, name=agent["name"], models=models))
    return candidates


async def review_relay_switch(controller, candidate, proposal, report, action, values):
    settings = get_settings(candidate)
    if not lifecycle.relay_switch_available(proposal, report) or not lifecycle.ended(candidate, proposal):
        raise ValueError(server_text(settings, "task_relay_switch_unavailable"))
    core = controller.core
    root = core.root
    choices = await asyncio.to_thread(_candidates, settings, proposal)
    if action == "preview_relay_switch":
        return dict(candidates=choices)

    room_id, message_id = proposal["room_id"], report["id"]
    approval_id = proposal["approval_id"]
    values = values if isinstance(values, dict) else {}
    agent_id, model, effort = (values.get(key) for key in ("agent_id", "model", "effort"))
    if not any(agent["agent_id"] == agent_id and row["id"] == model and effort in row["efforts"]
               for agent in choices for row in agent["models"]):
        raise ValueError(server_text(settings, "task_relay_switch_invalid"))

    relay_id = uuid.uuid4().hex

    def begin(state):
        current, saved = lifecycle.target(state, message_id, approval_id)
        current_settings = get_settings(state)
        if (not lifecycle.relay_switch_available(current, saved) or not lifecycle.ended(state, current)
                or (current["agent_id"], current["model"]) != (proposal["agent_id"], proposal["model"])):
            raise ValueError(server_text(current_settings, "task_relay_switch_unavailable"))
        if not any(a.get("identity") == agent_id and a.get("installed") for a in current_settings.get("agents", [])):
            raise ValueError(server_text(current_settings, "task_relay_switch_invalid"))
        old = f"{canonical_ai(current['agent_id'])} · {current['model']}"
        current.update(agent_id=agent_id, model=model, effort=effort, updated_at=now_iso())
        saved["relay_pending"] = relay_id
        lifecycle.set_relay_exhaustion(current, saved)
        notice_id, created_at = chat_record.new_stamp()
        append_message_item(state, dict(id=notice_id, room_id=room_id, sender="ADesk",
            status="completed", created_at=created_at, purpose="relay_switch", system_notice=True,
            text=server_text(current_settings, "task_relay_switched", old=old,
                             new=f"{canonical_ai(agent_id)} · {model}")))

    if core.root != root:
        raise ValueError(server_text(settings, "task_relay_switch_unavailable"))
    state_edit.edit(core, begin, project=True, rooms=[room_id])
    with core.project_context(root):
        current, saved = lifecycle.target(core.state, message_id, approval_id)
        await controller.parts.task_execution.rerun_report_relay(current, saved, relay_id)
    return {"ok": True}
