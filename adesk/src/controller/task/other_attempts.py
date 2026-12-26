# -*- coding: utf-8 -*-
from __future__ import annotations

from copy import deepcopy
from pathlib import Path

from ...texts import server_text
from ...storage.store_settings import get_settings
from ...conversation.basics import all_requests
from ...conversation.prompt_files import render_prompt
from ...git import host_commit
from ...plan import document as plan_document
from ...plan.lifecycle import plan_closed
from ...plan.proposals_state import all_proposals, require_proposal
from ...plan.sources import validate_plan_path
from ...storage.room_state_files import plan_summaries
from .. import state_edit
from .report import attempt_changes


def _title(proposal):
    try:
        return plan_document.load(proposal)["title"] or proposal["plan_path"]
    except (OSError, ValueError):
        return proposal["plan_path"]


def pending(controller, state, proposal):
    root = controller.core.root
    if not proposal.get("plan_path"):
        return None
    path = validate_plan_path(root, proposal["plan_path"])
    requests = {r["id"]: r for r in all_requests(state)}
    proposals = {p["id"]: p for p in all_proposals(state)}
    items = []
    for summary in plan_summaries(state):
        question = summary.get("question") or {}
        if (summary["id"] == proposal.get("id") or not summary.get("plan_path")
                or question.get("state") not in ("waiting", "paused")
                or Path(summary["plan_path"]) == path.relative_to(root)):
            continue
        other = proposals[summary["id"]]
        request = requests.get(question.get("request_id"))
        if request is None or plan_closed(other):
            continue
        scope = controller.task_scope(other)
        files = [p for p in attempt_changes(root, state, request)[0]
                 if not host_commit.managed_path(root, p, other["plan_path"], scope)]
        if files:
            items.append(dict(proposal_id=other["id"], title=_title(other), files=files))
    return dict(items=items) if items else None


async def checked_items(controller, proposal, found):
    items = (found or {}).get("items", [])
    if items != (proposal.get("other_attempts") or {}).get("items", []):
        def refresh(latest):
            target = require_proposal(latest, proposal["id"])
            target.pop("other_attempts", None)
            if found:
                target["other_attempts"] = deepcopy(found)

        await state_edit.edit_async(controller, refresh, rooms=[proposal["room_id"]])
        raise ValueError(server_text(get_settings(controller.state), "task_other_changes_changed"))
    return deepcopy(items)


def prompt(request):
    return "".join(render_prompt("4_step.md", "other_changes", value_0=item["title"], value_1=", ".join(item["files"])) + "\n"
                   for item in request.get("other_attempts") or [])
