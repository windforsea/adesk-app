from ..texts import server_text
from copy import deepcopy

from . import room_state_files
from ..fileio import file_mutex
from ..project.rooms_state import all_rooms, find_room, set_active_room_id, set_rooms
from .store_settings import normalize_project_root, normalize_web_urls
from .store_validation import SCHEMA_VERSION


def save_room_selection_work(store, project_root, *, room_id, web_urls, expected_revision, writer,
                             update_baseline=True):
    from .store import StoreError, RevisionConflict, _read_object

    root = normalize_project_root(project_root)
    urls = normalize_web_urls(web_urls)
    if type(expected_revision) is not int or expected_revision < 0:
        raise ValueError(server_text(None, "storage_expected_revision"))
    path = store.state_path(root)
    try:
        with store._mutex, file_mutex(path.with_suffix(".lock")):
            store._restore_pending_split(path)
            persisted = _read_object(path)
            if (not persisted or persisted.get("schema_version") != SCHEMA_VERSION
                    or type(persisted.get("revision")) is not int):
                store._baselines.pop(path, None)
                raise StoreError(server_text(None, "storage_selection_state_invalid"))
            disk = room_state_files.disk_revision(persisted, path.parent)
            if disk != expected_revision:
                store._baselines.pop(path, None)
                raise RevisionConflict(server_text(None, "storage_revision_changed"),
                                       disk_revision=disk)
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
            if room.get("unread", 0):
                setting = room_state_files.room_dir(path.parent, room_id) / "setting.json"
                saved = _read_object(setting)
                if saved is None or saved.get("id") != room_id or saved.get("_removed"):
                    raise ValueError(server_text(None, "storage_selection_setting_invalid"))
                set_rooms(updated, [dict(r, unread=0) if r["id"] == room_id else r
                                    for r in all_rooms(baseline)])
                writer(setting, dict(saved, unread=0))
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
            if cacheable and update_baseline:
                store._baselines[path] = updated
            return cacheable, updated
    except (OSError, TimeoutError, TypeError, ValueError) as exc:
        raise StoreError(server_text(None, "storage_selection_save_failed")) from exc


def save_room_selection(store, project_root, *, room_id, web_urls, expected_revision, writer):
    save_room_selection_work(store, project_root, room_id=room_id, web_urls=web_urls,
                             expected_revision=expected_revision, writer=writer, update_baseline=True)
