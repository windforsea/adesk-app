from __future__ import annotations

from copy import deepcopy

from ...texts import server_text
from ...storage.store_settings import get_settings, ui_language
from ...conversation.basics import all_messages, append_message_item
from ...storage import chat_record
from ...plan import document as plan_document, progress as plan_progress
from ...plan.sources import validate_plan_path
from .. import state_edit

def read(proposal, settings=None):
    try:
        data = validate_plan_path(proposal["project_root"], proposal["plan_path"], settings=settings).read_bytes()
    except (OSError, ValueError) as error:
        return None, None, dict(reason="plan_unreadable", detail=str(error) or type(error).__name__)
    try:
        document = plan_document.parse(data.decode("utf-8"))
    except (ValueError, UnicodeError) as error:
        return None, None, dict(reason="plan_format", detail=str(error) or type(error).__name__)
    missing = [d["id"] for d in document["decisions"]
               if d["required"] and d["selected"] is None and not d.get("user")]
    if missing:
        return None, None, dict(reason="decision_missing", detail=", ".join(missing))
    return data, document, None


def reported(state, proposal):
    return [key for m in all_messages(state) if (m.get("plan_result") or {}).get("proposal_id") == proposal["id"]
            for key in m["plan_result"].get("steps", [])]


def summary(changes, settings=None):
    lines = [server_text(settings, "plan_sync_step_added", step=n) for n in changes["added"]] + [server_text(settings, "plan_sync_step_removed", step=n) for n in changes["removed"]]
    return lines or [server_text(settings, "plan_sync_body_changed")]


def _notice(state, proposal, changes):
    steps = sorted(changes["added"] + changes["removed"], key=lambda n: (len(n), n))
    settings = get_settings(state)
    lines = summary(changes, settings)
    detail = server_text(settings, "plan_sync_step_list_details", details=", ".join(lines)) if steps else ""
    message_id, created_at = chat_record.new_stamp()
    append_message_item(state, dict(id=message_id, room_id=proposal["room_id"], request_id=None, sender="ADesk",
        text=server_text(settings, "plan_sync_step_list_updated") + detail,
        status="completed", created_at=created_at, purpose="plan_revision", system_notice=True,
        plan_revision=dict(proposal_id=proposal["id"], steps=steps, summary=lines)))


def _synced(state, proposal, document, keep):
    progress = proposal.get("plan_progress")
    if not progress:
        return None, dict(added=[], removed=[])
    if keep is None:
        keep = [progress.get("target_step"), *reported(state, proposal)]
    synced = deepcopy(progress)
    changes = plan_progress.sync_steps(synced, document, keep)
    return (None if synced == progress else synced), changes


def changed(state, proposal):
    _, document, failure = read(proposal, get_settings(state))
    if failure:
        return True
    return _synced(state, proposal, document, None)[0] is not None


def apply(state, proposal, keep=None):
    _, document, failure = read(proposal, get_settings(state))
    if failure:
        return failure
    synced, changes = _synced(state, proposal, document, keep)
    if synced is None:
        return dict(reason=None, changed=False, changes=dict(added=[], removed=[]), document=document)
    progress = proposal["plan_progress"]
    progress.clear()
    progress.update(synced)
    _notice(state, proposal, changes)
    return dict(reason=None, changed=True, changes=changes, document=document)


def text(failure, settings=None):
    reason = failure["reason"]
    detail = failure["detail"]
    if reason == "plan_format" and ui_language(settings) == "en":
        detail = server_text(settings, "plan_read_format_hint")
    return server_text(settings, "plan_read_stopped", reason=server_text(settings, "plan_read_" + reason), detail=detail)


def fail(controller, proposal_id, failure):
    message = text(failure)

    def notice(state):
        proposal = next(p for p in state["proposals"] if p["id"] == proposal_id)
        last = next((m for m in reversed(all_messages(state)) if m.get("room_id") == proposal["room_id"]), {})
        reason = dict(proposal_id=proposal_id, reason=failure["reason"])
        same_failure = (last.get("plan_sync") == reason and last["plan_sync_detail"] == failure["detail"]
                        if "plan_sync_detail" in last else last.get("text") == message)
        if last.get("purpose") == "plan_sync_failed" and same_failure:
            return state_edit.SKIP
        message_id, created_at = chat_record.new_stamp()
        append_message_item(state, dict(id=message_id, room_id=proposal["room_id"], request_id=None,
            sender="ADesk", text=message, status="completed", created_at=created_at, purpose="plan_sync_failed",
            system_notice=True, plan_sync=reason, plan_sync_detail=failure["detail"]))

    state_edit.edit(controller.core, notice, rooms=[state_edit.plan_room(controller.core, proposal_id)])
    return message


async def sync(controller, proposal_id):
    outcome = {}

    def match(state):
        proposal = next(p for p in state["proposals"] if p["id"] == proposal_id)
        outcome.update(apply(state, proposal))
        if outcome["reason"] or not outcome["changed"]:
            return state_edit.SKIP

    state_edit.edit(controller.core, match, rooms=[state_edit.plan_room(controller.core, proposal_id)])
    if outcome["reason"]:
        return fail(controller, proposal_id, outcome)
    return ""
