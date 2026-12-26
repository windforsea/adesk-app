from ..texts import server_text
from bisect import bisect_right
from copy import deepcopy
import json
from pathlib import Path
import re
import uuid

from . import chat_legacy, chat_meta, chat_record
from .chat_record import deliveries
from ..conversation.basics import all_messages, all_requests, all_runs, append_message_item, find_request, messages_list
from .. import fileio
from ..fileio import atomic_json
from ..plan.proposals_state import all_proposals
from ..project.rooms_state import all_rooms, rooms_list
from .project_storage import located_state, portable_state
from .store_settings import PROJECT_SETTING_KEYS, PROJECT_STATE_KEYS
from .store_validation import LEGACY_SCHEMA_VERSION, SCHEMA_VERSION
from .room_state_files import (MESSAGE_STATES, RECORD_NAMES, collect,
                               json_object, merge, plan_summaries, record_revision, room_dir, room_ids, room_record)


MESSAGE_ID = chat_record.MESSAGE_ID
HEADER = chat_record.HEADER
COMMIT = re.compile(r"^<!-- adesk:commit:([0-9a-f]{32}) -->\r?$", re.MULTILINE)
TRAILING_COMMITS = re.compile(r"(?:^<!-- adesk:commit:[0-9a-f]{32} -->\r?\n)+\Z", re.MULTILINE)
PROJECT_FIELDS = PROJECT_STATE_KEYS
HIDDEN = "<!-- adesk:message "


def _record_marker(text, kind, record_id, start, stop=None):
    token = "\n<!-- adesk:" + kind + ":" + record_id + " -->"
    limit = len(text) if stop is None else stop
    while (position := text.find(token, start, limit)) >= 0:
        end = position + len(token)
        if text.startswith("\r\n", end, limit):
            end += 2
        elif text.startswith("\n", end, limit):
            end += 1
        else:
            start = end
            continue
        begin = position - 1 if position > start and text[position - 1] == "\r" else position
        return begin, end
    return -1, -1


def _trailing_commits(body):
    tail = TRAILING_COMMITS.search(body)
    return COMMIT.findall(tail[0]) if tail else []


def scan_records(text):
    records, committed = [], set()
    cursor = 0
    incomplete = None
    while match := HEADER.search(text, cursor):
        committed.update(COMMIT.findall(text[cursor:match.start()]))
        record_id = chat_record.record_id(match)
        start = match.end() + 1
        meta_end = text.find("\n", start)
        meta_line = text[start:meta_end].removesuffix("\r") if meta_end >= 0 else ""
        if meta_end < 0:
            incomplete = record_id
            cursor = len(text)
            break
        if not meta_line.startswith(HIDDEN) or not meta_line.endswith(" -->"):
            cursor = match.end()
            continue
        try:
            metadata = json.loads(meta_line[len(HIDDEN):-4])
            if not isinstance(metadata, dict) or not isinstance(metadata.get("message", {}), dict):
                raise ValueError(server_text(None, "storage_message_meta_invalid"))
        except (ValueError, TypeError):
            cursor = match.end()
            continue
        record = dict(id=record_id, match=match, header=(match.start(), match.end()),
                      hidden=(start, start + len(meta_line)), metadata=metadata, details=None, end=None, abort=None)
        end, end_after = _record_marker(text, "end", record_id, meta_end + 1)
        abort, abort_after = _record_marker(text, "abort", record_id, meta_end + 1,
                                           end_after if end >= 0 else None)
        if abort >= 0 and (end < 0 or abort < end):
            records.append(dict(record, body=(meta_end + 1, abort), abort=(abort, abort_after),
                                commits=(abort_after, abort_after)))
            committed.update(_trailing_commits(text[meta_end + 1:abort]))
            cursor = abort_after
            continue
        if end < 0:
            incomplete = record_id
            records.append(dict(record, body=(meta_end + 1, len(text)), commits=(len(text), len(text))))
            committed.update(_trailing_commits(text[meta_end + 1:]))
            cursor = len(text)
            break
        details, details_after = _record_marker(text, "details", record_id, meta_end + 1, end)
        cursor = end_after
        tail = COMMIT.match(text, cursor)
        while tail:
            committed.add(tail[1])
            cursor = tail.end() + 1
            tail = COMMIT.match(text, cursor)
        records.append(dict(record, body=(meta_end + 1, details if details >= 0 else end),
                            details=(details, details_after) if details >= 0 else None,
                            end=(end, end_after), commits=(end_after, min(cursor, len(text)))))
    remainder = ""
    if incomplete is None:
        committed.update(COMMIT.findall(text[cursor:]))
        remainder = COMMIT.sub("", text[cursor:]).strip()
    return dict(records=records, committed=committed, incomplete=incomplete, remainder=remainder)


def _bare(match, body, room_name):
    identifier = chat_record.record_id(match)
    sender = (chat_record.parse_header(match[5]) if match[4] else {"sender": match[2]}).get("sender", "ADesk")
    created = (chat_record.id_to_created_at(identifier) if chat_record.is_time_id(identifier)
               else match[1] or "1970-01-01T00:00:00Z")
    return dict(id=identifier, room_id=room_name, sender=sender, text=body, created_at=created, status="failed",
                processing_errors=[server_text(None, "storage_meta_missing")])


def log_version(path):
    try:
        stat = path.stat()
    except OSError:
        return None
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def read_chat(path, current_transaction=None, *, status=None, meta_path=None, lines=False, scan=None):
    path = Path(path)
    counts = status.get("log_counts") if status is not None else None
    version = log_version(path) if counts is not None else None
    try:
        with path.open(encoding="utf-8", errors="replace", newline="") as stream:
            text = stream.read()
    except FileNotFoundError:
        return [], (set(), None)
    if version is not None and version == log_version(path):
        normalized = text.replace("\r\n", "\n").replace("\r", "\n") if "\r" in text else text
        counts[path] = (version, len(COMMIT.findall(normalized)))
    found = scan_records(text)
    committed, incomplete = found["committed"], found["incomplete"]
    starts = [0, *(newline.end() for newline in re.finditer("\n", text))] if lines else None
    room_name = path.parent.name
    stored = None
    messages = {}
    pending = []
    for record in found["records"]:
        if record["abort"]:
            continue
        match, metadata = record["match"], record["metadata"]
        body = text[slice(*record["body"])]
        if "message" in metadata:
            if record["end"] and status is not None:
                status["inline_records"] = True
        else:
            if stored is None:
                stored = chat_meta.read(meta_path if meta_path is not None else chat_meta.meta_path(path.parent))
            entry = stored.get((record["id"], metadata.get("transaction")))
            if entry is None:
                entry = stored.get((record["id"], None))
            if entry is None:
                metadata = dict(metadata, message=_bare(match, body, room_name), plain=True)
            else:
                metadata = dict(metadata, **{k: v for k, v in entry.items() if k not in ("id", "transaction", "order")})
        if record["end"] is None:
            if metadata.get("transaction") == current_transaction or metadata.get("transaction") is None:
                message = _decode(match, metadata, body, "", room_name)
                message.update(text=body, storage_incomplete=True)
                pending.append((metadata, message))
            continue
        details = record["details"]
        message = _decode(match, metadata, body, text[details[1]:record["end"][0]] if details else "", room_name)
        if metadata.get("has_text", True):
            message["text"] = body
        if lines:
            message["_lines"] = (bisect_right(starts, record["header"][0]), bisect_right(starts, record["end"][1] - 1))
        pending.append((metadata, message))
    if incomplete is None and found["remainder"].startswith("###"):
        incomplete = uuid.uuid5(uuid.NAMESPACE_URL, str(path) + found["remainder"]).hex
    for metadata, message in pending:
        transaction = metadata.get("transaction")
        if transaction is not None and transaction not in committed and transaction != current_transaction:
            continue
        message["_order"] = metadata.get("order", len(messages))
        messages[message["id"]] = message
    if incomplete and not any(m.get("storage_incomplete") for m in messages.values()):
        recovered = messages.get(incomplete)
        if recovered is None:
            recovered = dict(id=incomplete, room_id=room_name, sender="ADesk",
                             text=server_text(None, "storage_last_record_cut"),
                             created_at=chat_record.id_to_created_at(incomplete) if chat_record.is_time_id(incomplete)
                             else "1970-01-01T00:00:00Z", status="failed", _order=len(messages))
            messages[incomplete] = recovered
        recovered["storage_incomplete"] = True
    for message in messages.values():
        if message.get("storage_incomplete"):
            warning = server_text(None, "storage_last_record_recovered")
            errors = message.setdefault("processing_errors", [])
            if isinstance(errors, list) and warning not in errors:
                errors.append(warning)
    if scan is not None:
        scan.update(records=found["records"], stored=stored)
    return list(messages.values()), (committed, incomplete)


def _decode(match, metadata, body, details_text, room_name):
    if match[4] is None:
        return chat_legacy.message(deepcopy(metadata["message"]))
    return chat_legacy.message(chat_record.decode(match[4], match[5], metadata, body, details_text, room_name))


def apply_states(messages, states):
    if not states:
        return messages
    if not isinstance(states, dict):
        raise ValueError(server_text(None, "storage_message_states_object"))
    for message in messages:
        if message["id"] in states:
            chat_legacy.message(chat_record.apply_patch(message, states[message["id"]]))
    return messages


def append_message(path, message, *, order=0, transaction=None, previous_message_id=None):
    record_id = chat_record.ensure_record_id(message.get("id", ""))
    text, entry = chat_record.encode(message, record_id, Path(path).parent.name, order=order,
                                     transaction=transaction, previous_message_id=previous_message_id)
    chat_meta.append(chat_meta.meta_path(Path(path).parent), entry)
    fileio.append_line(Path(path), text)


def _read_room_setting(folder):
    saved = json_object(folder / "setting.json", server_text(None, "storage_room_setting_label"))
    if saved is None:
        return None, None
    storage = saved.pop("_storage", {})
    if not isinstance(storage, dict):
        raise ValueError(server_text(None, "storage_room_marker_object"))
    return saved, storage


def _restore_room(saved, folder_name, root, legacy, index):
    if not saved or saved.get("_removed"):
        return None
    if saved.get("id") != folder_name:
        raise ValueError(server_text(None, "storage_room_setting_id_invalid"))
    if saved.get("project_root") == ".":
        saved["project_root"] = root
    if not legacy:
        saved["_order"] = index
    return chat_legacy.room(saved)


def _prepare_state(value, root, base):
    legacy = value.get("schema_version") == LEGACY_SCHEMA_VERSION
    rooms = room_ids(value, base)
    state = located_state(value, root)
    transaction = state.pop("storage_commit", None)
    state.pop("room_order", None)
    summaries = state.pop("plan_summaries", None)
    project = state["settings"]
    for key in PROJECT_FIELDS:
        if key in project:
            state[key] = project.pop(key)
    rooms_list(state)
    return legacy, rooms, state, transaction, summaries


def _has_trailing_commit(path, transaction):
    if not isinstance(transaction, str) or not transaction:
        return False
    try:
        with Path(path).open("rb") as stream:
            stream.seek(0, 2)
            size = stream.tell()
            stream.seek(max(0, size - 4096))
            tail = stream.read().decode("utf-8", errors="replace")
    except OSError:
        return False
    for line in reversed(tail.splitlines()):
        match = COMMIT.fullmatch(line)
        if not match:
            return False
        if match[1] == transaction:
            return True
    return False


def read_listing(value, root, base):
    legacy, rooms, state, transaction, _ = _prepare_state(value, root, base)
    collected = {name: [] for name in RECORD_NAMES}
    revision = seen = 0
    for index, rid in enumerate(rooms):
        folder = room_dir(base, rid)
        record, room_tx, pending = room_record(folder, transaction, legacy)
        if pending and not _has_trailing_commit(folder / "chat.md", room_tx):
            return None
        collect(collected, record, index)
        revision = max(revision, record_revision(record))
        seen = max(seen, record_revision(record, "project_seen"))
        saved, storage = _read_room_setting(folder)
        if saved is None:
            return None
        expected_tx = record.get("setting_commit", room_tx)
        if storage.get("transaction") != expected_tx:
            return None
        room = _restore_room(saved, folder.name, root, legacy, index)
        if room is None:
            continue
        rooms_list(state).append(room)
    rooms_list(state).sort(key=lambda room: room.get("_order", 0))
    for room in all_rooms(state):
        room.pop("_order", None)
    if not legacy:
        merge(state, collected, revision, seen, root)
    return state


def hydrate(value, root, base, *, status=None):
    legacy, rooms, state, transaction, summaries = _prepare_state(value, root, base)
    state["schema_version"] = SCHEMA_VERSION
    state.setdefault("ui_prefs", {"left_collapsed": False, "right_collapsed": False})
    messages_list(state)
    collected = {name: [] for name in RECORD_NAMES}
    revision = seen = 0
    clean = True
    for index, rid in enumerate(rooms):
        folder = room_dir(base, rid)
        record, room_tx, pending = room_record(folder, transaction, legacy)
        messages, info = read_chat(folder / "chat.md", None if pending else room_tx, status=status)
        commits, incomplete = info if info else (set(), None)
        committed = not pending or room_tx in commits
        if not legacy:
            if room_tx is not None and room_tx not in commits:
                clean = False
            effective = record if committed else record["previous"]
            collect(collected, effective, index)
            revision = max(revision, record_revision(effective))
            seen = max(seen, record_revision(effective, "project_seen"))
            apply_states(messages, effective.get(MESSAGE_STATES))
        saved, storage = _read_room_setting(folder)
        if saved is None:
            raise ValueError(server_text(None, "storage_room_setting_missing"))
        tx = storage.get("transaction")
        if incomplete is not None or (tx is not None and tx not in commits):
            clean = False
        if tx not in commits and tx != (room_tx if committed else None):
            saved = storage.get("previous")
        room = _restore_room(saved, folder.name, root, legacy, index)
        if room is None:
            continue
        rooms_list(state).append(room)
        messages_list(state).extend(messages)
    if not legacy:
        merge(state, collected, revision, seen, root)
        if summaries != plan_summaries(state) and status is not None:
            status["summary_stale"] = True
    rooms_list(state).sort(key=lambda r: r.get("_order", 0))
    if [r.get("_order", 0) for r in all_rooms(state)] != list(range(len(all_rooms(state)))):
        clean = False
    for room in all_rooms(state):
        room.pop("_order", None)
    messages_list(state).sort(key=lambda m: m.get("_order", 0))
    if [m.get("_order", 0) for m in all_messages(state)] != list(range(len(all_messages(state)))):
        clean = False
    if status is not None:
        status["clean"] = clean
    run_ids = {r["id"] for r in all_runs(state)}
    request_ids = {r["id"] for r in all_requests(state)}
    reports = {}
    for message in all_messages(state):
        message.pop("_order", None)
        for item in deliveries(message):
            if item.get("run_id") in run_ids:
                item.pop("call", None)
        if (message.get("run_id") in run_ids
                and (message.get("request_id") is None
                     or message["request_id"] in request_ids)):
            message.pop("call", None)
        if message.get("evidence"):
            reports[message.get("proposal_id")] = message
    for proposal in all_proposals(state):
        report = reports.get(proposal["id"])
        if report:
            proposal["evidence"] = deepcopy(report["evidence"])
    return state


def compact(state):
    value = portable_state({key: item for key, item in state.items() if key not in ("rooms", "messages", *RECORD_NAMES)})
    project = {key: deepcopy(item) for key, item in value["settings"].items() if key in PROJECT_SETTING_KEYS}
    project.update({key: deepcopy(value[key]) for key in PROJECT_FIELDS if key in value})
    result = {key: value[key] for key in ("schema_version", "revision", "path_format", "active_room_id", "locks")}
    result["plan_summaries"] = plan_summaries(state)
    result["settings"] = project
    result["room_order"] = [room["id"] for room in all_rooms(state)]
    return result


def rewrite_summaries(path, value, state, *, writer=atomic_json):
    writer(path, dict(value, schema_version=SCHEMA_VERSION, plan_summaries=plan_summaries(state)))


def unreported_proposals(state):
    reports, latest = set(), {}
    for message in all_messages(state):
        if message.get("evidence"):
            reports.add((message.get("proposal_id"), message.get("run_id")))
            latest[message.get("proposal_id")] = message["evidence"]
    return [proposal for proposal in all_proposals(state)
            if proposal.get("evidence") and proposal.get("status") in {"completed", "failed", "cancelled", "interrupted", "question"}
            and (proposal["id"], proposal.get("run_id")) not in reports
            and latest.get(proposal["id"]) != proposal["evidence"]]


def archive_calls(state, rooms=None):
    for proposal in unreported_proposals(state):
        if rooms is not None and proposal["room_id"] not in rooms:
            continue
        identifier = uuid.uuid5(uuid.NAMESPACE_URL, "completion:" + proposal["id"] + str(proposal.get("run_id")))
        result = dict(id=uuid.UUID(bytes=identifier.bytes, version=4).hex, room_id=proposal["room_id"],
                      proposal_id=proposal["id"], sender=proposal.get("agent_id") or "ADesk", text=server_text(None, "storage_task_end_result"),
                      evidence=deepcopy(proposal["evidence"]), created_at=proposal.get("updated_at") or "1970-01-01T00:00:00Z",
                      status="completed" if proposal["status"] == "completed" else "failed", proposal_status=proposal["status"])
        if proposal.get("run_id"):
            result.update(run_id=proposal["run_id"], call={"kind": "task", "approval_id": proposal.get("approval_id")})
        append_message_item(state, result)
    runs = {r["id"]: r for r in all_runs(state)}
    requests = {r["id"]: r for r in all_requests(state)}
    for message in all_messages(state):
        if rooms is not None and message.get("room_id") not in rooms:
            continue
        for item in deliveries(message):
            linked = runs.get(item.get("run_id"))
            item_request = requests.get(item.get("request_id")) or requests.get(item.get("reply_request_id"))
            if linked or item_request:
                call = deepcopy(item.get("call")) if isinstance(item.get("call"), dict) else {}
                if linked:
                    call.update({key: deepcopy(linked[key]) for key in ("kind", "status") if key in linked})
                if item_request:
                    call.update({key: deepcopy(item_request[key]) for key in ("model", "effort") if key in item_request})
                if call:
                    item["call"] = call
        run = runs.get(message.get("run_id"))
        request = requests.get(message.get("request_id"))
        if run:
            message["call"] = {key: deepcopy(run[key]) for key in ("kind", "stage_index") if key in run}
            if request:
                message["call"].update({key: deepcopy(request[key]) for key in ("stage", "model", "effort") if key in request})
                if run.get("kind") == "task":
                    message["call"].update({key: deepcopy(request[key]) for key in (
                        "approval_id", "executor", "session_id", "session_pc_id", "session_cwd", "target_step", "wave_steps",
                        "usage_blocks", "continue_applicant_session",
                        "git_baseline", "created_at", "session_continue", "retry_of",
                        "retry_mode", "retry_choice", "retry_step", "strict_resume", "error", "task_relay") if key in request})
                    owner = request.get("process_owner") or {}
                    if owner.get("work_dir"):
                        message["call"]["process_owner"] = {"work_dir": owner["work_dir"]}


def request_for_message(state, message):
    request = find_request(state, message.get("request_id"))
    if request is not None:
        return request
    call = message.get("call") or {}
    if call.get("kind") != "task":
        return None
    return dict(deepcopy(call), id=message.get("request_id"), run_id=message.get("run_id"),
                room_id=message.get("room_id"), proposal_id=message.get("proposal_id"),
                agent_id=message.get("sender"), applicant_agent_id=message.get("applicant_agent_id"), status=message.get("status"))


def last_task_request(state, proposal):
    request = next((r for r in reversed(all_requests(state)) if r.get("run_id") == proposal.get("run_id") and r.get("kind") == "task"), None)
    if request is not None:
        return request
    message = next((m for m in reversed(all_messages(state)) if m.get("proposal_id") == proposal["id"]
                    and m.get("run_id") == proposal.get("run_id") and not m.get("progress")), {})
    return request_for_message(state, message)
