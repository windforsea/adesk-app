# -*- coding: utf-8 -*-
from __future__ import annotations

import inspect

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
    latest = controller.snapshot()
    result = change(latest)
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
    controller.unread_rooms = touched["rooms"]
    return touched


def _finish_save(controller, touched, snapshot):
    controller.edit_scopes = touched
    _bump(controller, touched["project"], touched["rooms"])
    return snapshot


def edit(controller, change, *, app=False, project=False, rooms=(), **commit_options):
    marked = _prepare_edit(change, app=app, project=project, rooms=rooms)
    latest = _apply_change(controller, change)
    if latest is None:
        return None
    return _save(controller, latest, marked, commit_options)


def _save(controller, state, marked, commit_options):
    touched = _begin_save(controller, marked)
    try:
        snapshot = controller.commit(state, **commit_options)
    finally:
        controller.unread_rooms = None
    return _finish_save(controller, touched, snapshot)


async def edit_async(controller, change, *, app=False, project=False, rooms=(), **commit_options):
    marked = _prepare_edit(change, app=app, project=project, rooms=rooms)
    async with controller.project_save_lock():
        latest = _apply_change(controller, change)
        if latest is None:
            return None
        return await _save_async(controller, latest, marked, commit_options)


async def _save_async(controller, state, marked, commit_options):
    touched = _begin_save(controller, marked)
    try:
        snapshot = await controller.commit_async(state, **commit_options)
    finally:
        controller.unread_rooms = None
    return _finish_save(controller, touched, snapshot)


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
        rooms.append(request["room_id"])
        if (results.get(request_id) or {}).get("kind") == "task":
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
    latest.clear()
    latest.update(candidate)


def put(controller, candidate, *, app=False, project=False, rooms=(), **commit_options):
    return _save(controller, candidate, scopes(app=app, project=project, rooms=rooms), commit_options)


def plan_room(controller, proposal_id):
    return next(p["room_id"] for p in controller.state["proposals"] if p["id"] == proposal_id)
