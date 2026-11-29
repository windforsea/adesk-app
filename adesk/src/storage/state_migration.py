from ..texts import server_text
from datetime import datetime, timezone
import shutil
import uuid

from . import chat_storage, room_state_files
from ..fileio import atomic_json, is_link
from ..project.rooms_state import all_rooms
from .runtime_retention import backup_dir
from .store_validation import LEGACY_SCHEMA_VERSION, SCHEMA_VERSION


def backup_folder(path, version):
    folder = backup_dir(path.parent)
    if any(is_link(part) for part in (folder.parent, folder)):
        raise ValueError(server_text(None, "storage_backup_link"))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    target = folder / f"v{version}-{stamp}-{uuid.uuid4().hex[:8]}"
    target.mkdir(parents=True)
    shutil.copyfile(path, target / "state.json")
    return target


def backup(path):
    target = backup_folder(path, LEGACY_SCHEMA_VERSION)
    for setting in sorted(path.parent.glob("*/setting.json")):
        room = room_state_files.room_dir(path.parent, setting.parent.name)
        (target / room.name).mkdir()
        for name in ("setting.json", "chat.md"):
            if (room / name).is_file():
                shutil.copyfile(room / name, target / room.name / name)
    return target


def migrate(path, value, state, *, writer=atomic_json):
    backup(path)
    base = path.parent
    transaction = value.get("storage_commit")
    records = {room["id"]: {key: [] for key in room_state_files.RECORD_KEYS} for room in all_rooms(state)}
    for name in room_state_files.RECORD_NAMES:
        for order, item in enumerate(value.get(name, [])):
            if name == "proposals":
                item = room_state_files.stored_proposal(item)
            records[item["room_id"]][name].append(item)
            records[item["room_id"]][name[:-1] + "_order"].append(order)
    for room in all_rooms(state):
        folder = room_state_files.room_dir(base, room["id"])
        if transaction and (folder / "chat.md").is_file():
            _, (commits, incomplete) = chat_storage.read_chat(folder / "chat.md", transaction)
            if transaction not in commits and incomplete is None:
                chat_storage.append_text(folder / "chat.md", f"<!-- adesk:commit:{transaction} -->\n")
        writer(folder / "state.json", dict(schema_version=SCHEMA_VERSION, revision=value["revision"],
                                           storage_commit=transaction, **records[room["id"]]))
    project = chat_storage.compact(state)
    project["storage_commit"] = transaction
    writer(path, project)
