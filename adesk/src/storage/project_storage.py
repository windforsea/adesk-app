from ..texts import server_text
from copy import deepcopy

from ..plan.proposals_state import all_proposals
from ..project.rooms_state import all_rooms
from ..task.locks_state import all_locks


def _root_objects(state):
    if not isinstance(state.get("settings"), dict):
        raise ValueError(server_text(None, "storage_project_settings_object"))
    for key in ("rooms", "locks", "proposals"):
        items = state.get(key, [])
        if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
            raise ValueError(server_text(None, "storage_project_array", key=key))
    yield state["settings"]
    yield from all_rooms(state)
    yield from all_locks(state)
    for proposal in all_proposals(state):
        yield proposal


def portable_state(state):
    value = deepcopy(state)
    value["path_format"] = 1
    for item in _root_objects(value):
        if "project_root" in item:
            item["project_root"] = "."
    for key in ("pc_id", "pc_name", "agent_ids"):
        value["settings"].pop(key, None)
    return value


def located_state(value, root):
    state = deepcopy(value)
    if "path_format" not in state:
        return state
    if type(state["path_format"]) is not int or state.pop("path_format") != 1:
        raise ValueError(server_text(None, "storage_path_format_unsupported"))
    for item in _root_objects(state):
        if "project_root" in item:
            if item["project_root"] != ".":
                raise ValueError(server_text(None, "storage_portable_absolute_path"))
            item["project_root"] = root
    return state
