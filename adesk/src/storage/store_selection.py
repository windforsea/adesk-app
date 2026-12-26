from ..texts import server_text
from copy import deepcopy

from . import room_state_files
from ..fileio import file_mutex
from ..project.rooms_state import all_rooms, find_room, set_active_room_id, set_rooms
from .store_settings import normalize_project_root, normalize_web_urls


def save_room_selection(store, project_root, *, room_id, web_urls, expected_revision, writer):
    from .store import StoreError, _read_object

    root = normalize_project_root(project_root)
    urls = normalize_web_urls(web_urls)
    if type(expected_revision) is not int or expected_revision < 0:
        raise ValueError(server_text(None, "storage_expected_revision"))
    path = store.state_path(root)
    try:
        with store._project_mutex(path), file_mutex(path.with_suffix(".lock")):
            persisted, current_format = store._read_for_save(path, expected_revision)
            if not current_format:
                store._baselines.pop(path, None)
                raise StoreError(server_text(None, "storage_selection_state_invalid"))
            baseline = store._baselines.get(path)
            if baseline is None or baseline["revision"] != expected_revision:
                baseline = store._load_state(path, root)
            cacheable = path in store._baselines
            room = find_room(baseline, room_id)
            if room is None or room.get("deleted_at") is not None:
                raise ValueError(server_text(None, "storage_selection_room_invalid"))
            persisted["revision"] = expected_revision + 1
            set_active_room_id(persisted, room_id)
            persisted["settings"]["web_urls"] = urls
            updated = dict(baseline, revision=persisted["revision"], active_room_id=room_id,
                           settings=dict(baseline["settings"], web_urls=deepcopy(urls)))
            store._baselines.pop(path, None)
            clear_unread = bool(room.get("unread", 0))
            clear_failure = bool(room.get("failure_unseen"))
            if clear_unread or clear_failure:
                setting = room_state_files.room_dir(path.parent, room_id) / "setting.json"
                saved = _read_object(setting)
                if saved is None or saved.get("id") != room_id or saved.get("_removed"):
                    raise ValueError(server_text(None, "storage_selection_setting_invalid"))
                room_patch = {}
                if clear_unread:
                    room_patch["unread"] = 0
                if clear_failure:
                    room_patch["failure_unseen"] = False
                set_rooms(updated, [dict(r, **room_patch) if r["id"] == room_id else r
                                    for r in all_rooms(baseline)])
                writer(setting, dict(saved, **room_patch))
                try:
                    writer(path, persisted)
                except BaseException:
                    writer(setting, saved)
                    raise
            else:
                writer(path, persisted)
            room_state_files.write_revision_marker(
                path.parent,
                revision=persisted["revision"],
                project_revision=persisted["revision"],
                project_commit=persisted.get("storage_commit"),
                room_id=None,
            )
            if cacheable:
                store._baselines[path] = updated
    except (OSError, TimeoutError, TypeError, ValueError) as exc:
        raise StoreError(server_text(None, "storage_selection_save_failed")) from exc
