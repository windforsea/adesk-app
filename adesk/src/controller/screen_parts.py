from __future__ import annotations

import secrets

from ..project.rooms_state import active_room_id
from ..storage.store_settings import setting_value

PART_VERSIONS = "part_versions"
ROOM_PARTS = frozenset((
    "messages",
    "message_room_revision",
    "feed_window",
    "blackboard",
    "live_progress",
    "requests",
    "runs",
    "request_views",
    "proposals",
))


def _room_scope(state):
    root = setting_value(state, "project_root", "")
    return (root or "", active_room_id(state))


class PartVersions:
    def __init__(self):
        self._run = secrets.token_hex(8)
        self._last = 0
        self._previous = {}
        self._versions = {}
        self._room_scope = None

    def stamp(self, state):
        state["app_run"] = self._run
        scope = _room_scope(state)
        room_changed = self._room_scope is not None and scope != self._room_scope
        versions = {}
        bumped = None
        for key, value in state.items():
            if key == PART_VERSIONS:
                continue
            if (not (room_changed and key in ROOM_PARTS)
                    and key in self._previous and self._previous[key] == value):
                versions[key] = self._versions[key]
                continue
            if bumped is None:
                self._last += 1
                bumped = self._last
            versions[key] = bumped
        self._previous = state.copy()
        self._previous.pop(PART_VERSIONS, None)
        self._versions = versions
        self._room_scope = scope
        state[PART_VERSIONS] = versions.copy()
        return state
