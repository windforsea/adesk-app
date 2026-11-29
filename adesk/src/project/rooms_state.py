from __future__ import annotations


def all_rooms(state):
    return state.get("rooms") or []


def rooms_list(state):
    return state.setdefault("rooms", [])


def set_rooms(state, rooms):
    state["rooms"] = rooms


def find_room(state, room_id):
    if room_id is None:
        return None
    return next((room for room in all_rooms(state) if room.get("id") == room_id), None)


def require_room(state, room_id):
    return next(room for room in all_rooms(state) if room.get("id") == room_id)


def active_room_id(state, default=None):
    return state.get("active_room_id", default)


def has_active_room_id(state):
    return "active_room_id" in state


def set_active_room_id(state, room_id):
    state["active_room_id"] = room_id
