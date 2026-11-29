# -*- coding: utf-8 -*-
from __future__ import annotations

import asyncio
from copy import deepcopy
from pathlib import Path

from ...texts import server_text
from ...storage.store_settings import get_settings
from ...conversation.basics import all_requests
from ...git import host_commit
from ...plan import document as plan_document
from ...plan.proposals_state import all_proposals, find_proposal, require_proposal
from ...plan.sources import validate_plan_path
from ...storage.room_state_files import plan_summaries
from .. import state_edit
from . import wait_guard
from .report import attempt_changes

KEEP = "keep"
RESTORE = "restore"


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
        request = requests.get(question.get("request_id"))
        if request is None:
            continue
        other = proposals[summary["id"]]
        scope = controller.task_scope(other)
        files = [p for p in attempt_changes(root, state, request)[0]
                 if not host_commit.managed_path(root, p, other["plan_path"], scope)]
        if files:
            items.append(dict(proposal_id=other["id"], title=_title(other), files=files))
    return dict(git=host_commit.is_repo_root(root), items=items) if items else None


def choose(controller, proposal, found, choice):
    if found != proposal.get("other_attempts"):
        refreshed = deepcopy(controller.state)
        target = require_proposal(refreshed, proposal["id"])
        target.pop("other_attempts", None)
        target.update({"other_attempts": found} if found else {})
        state_edit.put(controller, refreshed, rooms=[proposal["room_id"]])
        raise ValueError(server_text(get_settings(controller.state), "task_other_changes_changed"))
    if not found:
        return None
    if choice not in (KEEP, RESTORE):
        raise ValueError(server_text(get_settings(controller.state), "task_other_changes_choice_required"))
    if choice == RESTORE and not found["git"]:
        raise ValueError(server_text(get_settings(controller.state), "task_other_changes_git_required"))
    return dict(deepcopy(found), choice=choice)


async def apply(controller, candidate, chosen):
    if not chosen:
        return False, None
    if chosen["choice"] == KEEP:
        return False, deepcopy(chosen["items"])
    root = controller.core.root
    for item in chosen["items"]:
        other = require_proposal(candidate, item["proposal_id"])
        restored = await asyncio.to_thread(host_commit.restore_head, root, item["files"], other["plan_path"],
                                           controller.task_scope(other))
        if controller.core.root != root:
            raise ValueError(server_text(get_settings(controller.core.state), wait_guard.ROOT_CHANGED))
        refreshed = deepcopy(controller.core.state)
        for state in (candidate, refreshed):
            question = (find_proposal(state, item["proposal_id"]) or {}).get("task_question")
            if isinstance(question, dict):
                question["discarded"] = list(dict.fromkeys((question.get("discarded") or []) + restored))
        if refreshed != controller.core.state:
            state_edit.put(controller.core, refreshed, rooms=[other["room_id"]])
    return True, None


def prompt(request):
    return "".join(f"다른 계획 '{item['title']}'의 미완료 변경이니 건드리지 마세요: " + ", ".join(item["files"]) + "\n"
                   for item in request.get("other_attempts") or [])
