# -*- coding: utf-8 -*-
from __future__ import annotations

import inspect

from ..message_rules import marker_values, parse_markers
from ..project.rooms_state import hub_room
from ..texts import server_text

SKIP = object()


def scopes(*, app=False, project=False, rooms=()):
    rooms = tuple(dict.fromkeys(rooms))
    if any(not isinstance(room, str) or not room for room in rooms):
        raise ValueError(server_text(None, "state_edit_room_id"))
    if not (app or project or rooms):
        raise ValueError(server_text(None, "state_edit_scope"))
    return dict(app=bool(app), project=bool(project), rooms=rooms)


def _prepare_edit(change, *, app=False, project=False, rooms=()):
    marked = scopes(app=app, project=project, rooms=rooms)
    if inspect.iscoroutinefunction(change):
        raise TypeError(server_text(None, "state_edit_awaited"))
    return marked


def _apply_change(controller, change):
    controller.finish_pending_save()
    latest = controller.snapshot()
    slot = controller.current_slot()
    slot.editing = True
    try:
        result = change(latest)
    finally:
        slot.editing = False
    if inspect.isawaitable(result):
        if inspect.iscoroutine(result):
            result.close()
        raise TypeError(server_text(None, "state_edit_awaited"))
    if result is SKIP:
        return None
    return latest


def _begin_save(controller, marked):
    project, rooms = pending_scopes(controller)
    touched = scopes(app=marked["app"], project=marked["project"] or project, rooms=(*marked["rooms"], *rooms))
    return touched


def finish_save(controller, touched):
    controller.edit_scopes = touched
    _bump(controller, touched["project"], touched["rooms"])


def edit(controller, change, *, app=False, project=False, rooms=(), **commit_options):
    marked = _prepare_edit(change, app=app, project=project, rooms=rooms)
    latest = _apply_change(controller, change)
    if latest is None:
        return None
    return _save(controller, latest, marked, commit_options)


def _save(controller, state, marked, commit_options):
    controller.finish_pending_save()
    return controller.commit(state, touched=_begin_save(controller, marked), **commit_options)


async def edit_async(controller, change, *, app=False, project=False, rooms=(), needed=None, **commit_options):
    marked = _prepare_edit(change, app=app, project=project, rooms=rooms)
    async with controller.project_save_lock():
        controller.finish_pending_save()
        if needed is not None and not controller.pending_results and not needed(controller.state):
            return None
        latest = _apply_change(controller, change)
        if latest is None:
            return None
        return await controller.commit_async(latest, touched=_begin_save(controller, marked), **commit_options)


def reply_rooms(state, room_id, text):
    if "허브전송" in marker_values(parse_markers(text)) and (shared := hub_room(state)):
        return room_id, shared["id"]
    return (room_id,)


def pending_scopes(controller):
    owners, results = controller.pending_owners, controller.pending_results
    if not owners and not results:
        return False, ()
    state = controller.state
    requests = {r["id"]: r for r in state.get("requests", ())}
    plan_rooms = {p["id"]: p["room_id"] for p in state.get("proposals", ())}
    project, rooms = False, []
    for request_id in dict.fromkeys((*owners, *results)):
        request = requests.get(request_id)
        if request is None:
            continue
        result = results.get(request_id) or {}
        rooms.extend(reply_rooms(state, request["room_id"], result.get("text")))
        if result.get("kind") == "task":
            project = True
            rooms.append(plan_rooms.get(request.get("proposal_id")) or request["room_id"])
    return project, tuple(rooms)


def _bump(controller, project, rooms):
    if project:
        controller.project_revision += 1
    numbers = controller.room_revisions
    for room in rooms:
        numbers[room] = numbers.get(room, 0) + 1


def reloaded(controller):
    _bump(controller, True, [room["id"] for room in controller.state.get("rooms", ())])


def revision(controller, room_id=None):
    if room_id is None:
        return controller.project_revision
    return controller.room_revisions.get(room_id, 0)


def replace(latest, candidate):
    revision = latest["revision"]
    latest.clear()
    latest.update(candidate, revision=revision)


async def put_async(controller, candidate, *, app=False, project=False, rooms=(), **commit_options):
    marked = scopes(app=app, project=project, rooms=rooms)
    async with controller.project_save_lock():
        controller.finish_pending_save()
        return await controller.commit_async(candidate, touched=_begin_save(controller, marked), **commit_options)


def plan_room(controller, proposal_id):
    return next(p["room_id"] for p in controller.state["proposals"] if p["id"] == proposal_id)
