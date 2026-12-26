from copy import deepcopy

from ...storage.store_settings import state_revision, state_settings


def selection_candidate(state, room_id, web_urls):
    return dict(state, active_room_id=room_id,
                settings=dict(state_settings(state), web_urls=deepcopy(web_urls)),
                rooms=[dict(room) for room in state["rooms"]])


def selection_only(previous, candidate):
    if (candidate.keys() != previous.keys()
            or state_revision(candidate) != state_revision(previous) + 1
            or any(value != previous.get(key) for key, value in candidate.items()
                   if key not in ("active_room_id", "revision", "settings", "rooms"))
            or {k: v for k, v in state_settings(candidate).items() if k != "web_urls"}
            != {k: v for k, v in state_settings(previous).items() if k != "web_urls"}
            or len(candidate["rooms"]) != len(previous["rooms"])):
        return False
    target = candidate["active_room_id"]
    found = False
    for old, new in zip(previous["rooms"], candidate["rooms"]):
        if new["id"] == target:
            found = True
            if new.get("unread", 0) != 0 or new.get("failure_unseen", False) is not False:
                return False
            old = dict(old)
            if old.get("unread"):
                old["unread"] = 0
            if old.get("failure_unseen"):
                old["failure_unseen"] = False
        if old != new:
            return False
    return found
