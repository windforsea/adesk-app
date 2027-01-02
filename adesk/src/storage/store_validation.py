from __future__ import annotations

from ..conversation import request_states
from ..conversation.schedule_rules import valid_scheduled_calls
from ..texts import server_text
import re
import os
import math
import unicodedata
from pathlib import Path

from . import chat_record
from ..conversation.basics import all_messages, all_requests, all_runs
from ..hub.invite import normalize_code
from ..plan.proposals_state import plan_file_retention_map
from ..project.rooms_state import active_room_id, all_rooms, has_active_room_id
from ..task.locks_state import all_locks
from .store_settings import (
    PROJECT_DEFAULTS,
    _validate_deleted_at,
    validate_settings,
    _validate_ui_prefs,
    normalize_project_root,
)


COLLECTIONS = ("rooms", "messages", "runs", "requests", "proposals", "locks")




PROPOSAL_STATUSES = {
    "superseded", "pending", "approved", "running", "completed", "rejected", "failed", "cancelled", "interrupted", "question",
}


SCHEMA_VERSION = 8


LEGACY_SCHEMA_VERSION = 5


ROOM_FILE_VERSIONS = (6, 7, SCHEMA_VERSION)


RUN_KINDS = {"mention", "discussion", "task"}


def _validate_hub_room(hub):
    if not isinstance(hub, dict):
        raise ValueError(server_text(None, "storage_hub_room"))
    role = hub.get("role")
    code = hub.get("code")
    seq = hub.get("last_seq")
    if (role not in ("host", "client")
            or not isinstance(code, str) or len(code) != 8 or normalize_code(code) != code
            or any(not isinstance(hub.get(key), str) for key in ("base", "remote", "worktree"))
            or not Path(hub["worktree"]).is_absolute() or "\x00" in hub["worktree"]
            or type(seq) is not int or seq < 0
            or type(hub.get("auto_connect")) is not bool):
        raise ValueError(server_text(None, "storage_hub_room"))
    if role == "host":
        if "invite" in hub or any(key in hub and not isinstance(hub[key], str)
                                  for key in ("address", "base_commit")):
            raise ValueError(server_text(None, "storage_hub_room"))
    else:
        invite = hub.get("invite")
        if ("address" in hub or "base_commit" in hub or not isinstance(invite, dict)
                or not isinstance(invite.get("address"), str)
                or type(invite.get("port")) is not int or not 1 <= invite["port"] <= 65535):
            raise ValueError(server_text(None, "storage_hub_room"))


def _validate_hub_message(message):
    if "remote" in message:
        remote = message["remote"]
        if not isinstance(remote, dict):
            raise ValueError(server_text(None, "storage_hub_message"))
        name = remote.get("name")
        kind = remote.get("kind")
        ai = remote.get("ai")
        if (not isinstance(remote.get("pc_id"), str)
                or not isinstance(name, str) or not 1 <= len(name) <= 40
                or any(unicodedata.category(char) == "Cc" for char in name)
                or kind not in ("human", "ai")
                or (kind == "ai" and not isinstance(ai, str))
                or (kind == "human" and ai is not None)):
            raise ValueError(server_text(None, "storage_hub_message"))
    if "hub_seq" in message and (type(message["hub_seq"]) is not int or message["hub_seq"] < 1):
        raise ValueError(server_text(None, "storage_hub_message"))
    if "hub_unsent" in message and (message["hub_unsent"] is not True or "remote" in message):
        raise ValueError(server_text(None, "storage_hub_message"))


def _validate_message_time(message):
    identifier = message.get("id")
    if not chat_record.is_time_id(identifier):
        return
    try:
        same = chat_record.created_at_to_id(message.get("created_at")) == identifier
    except (AttributeError, TypeError, ValueError):
        same = False
    if not same:
        raise ValueError(server_text(None, "storage_message_time_mismatch", message=identifier))


def _plan_relative_path(value):
    return (isinstance(value, str) and value.startswith("adk/plans/")
            and "/" not in value[len("adk/plans/"):] and "\\" not in value
            and value.lower().endswith(".md"))


def _validate_title_assignment(message, replies, runs, requests):
    assignment = message["title_assignment"]
    keys = {"agent_id", "model", "effort", "index", "run_id", "request_id"}
    if (not isinstance(assignment, dict) or set(assignment) != keys
            or any(not isinstance(assignment.get(key), str) or not assignment[key].strip()
                   for key in ("agent_id", "model", "effort", "run_id"))
            or assignment["model"] == "default"
            or assignment["effort"] not in {"none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"}
            or (assignment["request_id"] is not None and (
                not isinstance(assignment["request_id"], str) or not assignment["request_id"].strip()))
            or (assignment["index"] is not None and (
                type(assignment["index"]) not in (int, float) or not math.isfinite(assignment["index"])))):
        raise ValueError(server_text(None, "storage_title_format"))
    if message.get("request_id") is not None or message.get("progress"):
        raise ValueError(server_text(None, "storage_title_user_only"))
    from .chat_record import deliveries
    linked = [d for d in deliveries(message) if d["run_id"] == assignment["run_id"]
              and d["agent_id"] == assignment["agent_id"]]
    run = runs.get(assignment["run_id"])
    archived = (message.get("call") or {}) if message.get("run_id") == assignment["run_id"] else {}
    archived = archived or next((d.get("call", {}) for d in linked), {})
    if run:
        profile = (run.get("agent_profiles") or {}).get(assignment["agent_id"], {})
        if (run["room_id"] != message["room_id"] or run["kind"] not in ("mention", "discussion")
                or assignment["agent_id"] not in run.get("participants", [])
                or any(profile.get(key) != assignment[key] for key in ("model", "effort"))):
            raise ValueError(server_text(None, "storage_title_run_link"))
    elif archived.get("kind") not in ("mention", "discussion"):
        raise ValueError(server_text(None, "storage_title_archived_run"))
    if message.get("run_id") != assignment["run_id"] and not linked:
        raise ValueError(server_text(None, "storage_title_message_link"))
    request = requests.get(assignment["request_id"])
    if request and (request["room_id"] != message["room_id"]
                    or any(request.get(key) != assignment[key] for key in ("run_id", "agent_id", "model", "effort"))
                    or (request.get("stage") != 1 if request.get("kind") == "discussion" else request.get("turn") != 1)):
        raise ValueError(server_text(None, "storage_title_first_request"))
    if assignment["request_id"] is not None and request is None and run:
        raise ValueError(server_text(None, "storage_title_request_missing"))
    if assignment["request_id"] is not None and linked and any(
            d.get("request_id") != assignment["request_id"] for d in linked):
        raise ValueError(server_text(None, "storage_title_delivery_request"))
    if request or assignment["request_id"] is None:
        return
    for answer in replies.get(assignment["request_id"], ()):
        if answer.get("progress") or answer.get("system_notice"):
            continue
        call = answer.get("call") or {}
        if (answer["room_id"] != message["room_id"] or answer.get("run_id") != assignment["run_id"]
                or answer.get("sender") != assignment["agent_id"]
                or any(answer.get(key, call.get(key)) != assignment[key] for key in ("model", "effort"))):
            raise ValueError(server_text(None, "storage_title_archived_reply"))


def validate_file_version(version, *, listing=False):
    if (not listing and type(version) is not int) or version not in (LEGACY_SCHEMA_VERSION, *ROOM_FILE_VERSIONS):
        raise ValueError(server_text(None, "storage_state_schema"))


def _validate_revision(state):
    if type(state.get("revision")) is not int or state["revision"] < 0:
        raise ValueError(server_text(None, "storage_revision_integer"))


def _validate_project_flags(state):
    for key in PROJECT_DEFAULTS:
        if key in state and type(state[key]) is not bool:
            raise ValueError(server_text(None, "storage_project_bool", key=key))


def _validate_root(state, root):
    if normalize_project_root(state["settings"]["project_root"]) != root:
        raise ValueError(server_text(None, "storage_snapshot_root_mismatch"))


def _same_root(value, root):
    return value == root or normalize_project_root(value) == root


def _validate_collections(state, names):
    for name in names:
        items = state.get(name)
        if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
            raise ValueError(server_text(None, "storage_items_array", name=name))
        if name != "locks":
            ids = [item.get("id") for item in items]
            if any(not isinstance(key, str) or not key for key in ids) or len(set(ids)) != len(ids):
                raise ValueError(server_text(None, "storage_items_id", name=name))


def _validate_room_fields(room, root, *, listing):
    if "scheduled_calls" in room and not valid_scheduled_calls(room["scheduled_calls"]):
        raise ValueError(server_text(None, "storage_items_status", name="scheduled_calls"))
    if not _same_root(room.get("project_root"), root):
        raise ValueError(server_text(None, "storage_room_other_project"))
    if not isinstance(room.get("title"), str):
        raise ValueError(server_text(None, "storage_room_title_text"))
    if listing:
        _validate_deleted_at(room.get("deleted_at"), "storage_deleted_at_room")
    elif room.get("mode") != "mention":
        raise ValueError(server_text(None, "storage_room_mode"))
    for key in ("executor_auto", "task_session_auto_reset", "archived", "split_damaged", "failure_unseen"):
        if key in room and type(room[key]) is not bool:
            raise ValueError(server_text(None, "storage_room_bool", key=key))
    if "unread" in room and (type(room["unread"]) is not int or room["unread"] < 0):
        raise ValueError(server_text(None, "storage_room_unread"))


def validate_listing(state, root):
    validate_settings(state["settings"])
    _validate_root(state, root)
    _validate_revision(state)
    _validate_project_flags(state)
    _validate_collections(state, ("rooms", "runs"))
    for room in all_rooms(state):
        _validate_room_fields(room, root, listing=True)


def validate_state(state: dict, root: str, rooms=None) -> None:
    from ..conversation.session_resume import validate_room_sessions, validate_message_session
    from ..conversation.delivery import validate_deliveries

    if not isinstance(state, dict) or type(state.get("schema_version")) is not int or state["schema_version"] != SCHEMA_VERSION:
        raise ValueError(server_text(None, "storage_state_schema"))
    _validate_revision(state)
    validate_settings(state.get("settings"))
    _validate_project_flags(state)
    policies = plan_file_retention_map(state)
    if not isinstance(policies, dict) or any(
            not _plan_relative_path(path) or type(retain) is not bool for path, retain in policies.items()):
        raise ValueError(server_text(None, "storage_plan_retention_invalid"))
    _validate_root(state, root)
    if "ui_prefs" not in state:
        raise ValueError(server_text(None, "storage_ui_prefs_missing"))
    _validate_ui_prefs(state["ui_prefs"])
    _validate_collections(state, COLLECTIONS)
    room_ids = {room["id"] for room in all_rooms(state)}
    message_by_id = {}
    replies = {}
    for message in all_messages(state):
        message_by_id[message["id"]] = message
        request_id = message.get("request_id")
        if isinstance(request_id, str):
            replies.setdefault(request_id, []).append(message)
    deleted_room_ids = {room["id"] for room in all_rooms(state) if room.get("deleted_at") is not None}
    active_id = active_room_id(state)
    if active_id is not None and active_id not in room_ids:
        raise ValueError(server_text(None, "storage_active_room_missing"))
    if active_id is not None and active_id in deleted_room_ids:
        raise ValueError(server_text(None, "storage_active_room_deleted"))
    if not has_active_room_id(state):
        raise ValueError(server_text(None, "storage_active_room_absent"))
    for room in all_rooms(state):
        if rooms is not None and room["id"] not in rooms:
            continue
        _validate_deleted_at(room.get("deleted_at"), "storage_deleted_at_room_id", room=room.get("id"))
        _validate_room_fields(room, root, listing=False)
        if "recipient" in room:
            from ..project.room_recipient import normalize_recipient
            normalized = normalize_recipient(room["recipient"], state.get("settings"))
            if normalized is None:
                room.pop("recipient", None)
            else:
                room["recipient"] = normalized
        creation_action_id = room.get("creation_action_id")
        if creation_action_id is not None:
            if not isinstance(creation_action_id, str) or not re.fullmatch(r"[0-9a-fA-F]{32}", creation_action_id):
                raise ValueError(server_text(None, "storage_room_action_id"))
        if "hub" in room:
            _validate_hub_room(room["hub"])
        validate_room_sessions(room)
    action_ids = [room["creation_action_id"] for room in all_rooms(state)
                  if room.get("creation_action_id") is not None and room.get("deleted_at") is None]
    if len(action_ids) != len(set(action_ids)):
        raise ValueError(server_text(None, "storage_room_action_id_duplicate"))
    run_by_id = {run["id"]: run for run in all_runs(state)}
    request_by_id = {request["id"]: request for request in all_requests(state)}
    for name in ("messages", "runs", "requests", "proposals"):
        for item in state[name]:
            if item.get("room_id") not in room_ids:
                raise ValueError(server_text(None, "storage_room_link_invalid", name=name))
            if rooms is not None and item["room_id"] not in rooms:
                continue
            if name in ("runs", "requests") and item.get("status") not in request_states.STATUSES:
                raise ValueError(server_text(None, "storage_items_status", name=name))
            if name == "runs":
                kind = item.get("kind")
                if kind not in RUN_KINDS:
                    raise ValueError(server_text(None, "storage_run_kind", kind=kind))
                if kind == "discussion" and (not isinstance(item.get("stage_index"), int)
                        or item.get("synthesizer") not in (item.get("participants") or [])):
                    raise ValueError(server_text(None, "storage_discussion_run"))
                profiles = item.get("agent_profiles")
                if profiles is not None and (not isinstance(profiles, dict) or any(
                    not isinstance(p, dict) or any(not isinstance(p.get(k), str) or not p[k].strip()
                        for k in ("model", "effort")) for p in profiles.values())):
                    raise ValueError(server_text(None, "storage_run_profiles"))
            if name == "requests":
                run = run_by_id.get(item.get("run_id"))
                if not run or run["room_id"] != item["room_id"]:
                    raise ValueError(server_text(None, "storage_request_link"))
            if name == "messages":
                _validate_message_time(item)
                _validate_hub_message(item)
                validate_deliveries(item, run_by_id, request_by_id)
                if "title_assignment" in item:
                    _validate_title_assignment(item, replies, run_by_id, request_by_id)
                if isinstance(item.get("evidence"), dict):
                    from ..task.validation import validate_assertion_evidence
                    validate_assertion_evidence(item["evidence"])
                if "chat_session" in item:
                    validate_message_session(item["chat_session"])
                if "attachments" in item:
                    from .attachments import MAX_ATTACHMENTS, validate_metadata
                    attached = item["attachments"]
                    if not isinstance(attached, list) or len(attached) > MAX_ATTACHMENTS:
                        raise ValueError(server_text(None, "storage_message_attachments"))
                    for attachment in attached:
                        validate_metadata(attachment)
                    if len({a["id"] for a in attached}) != len(attached):
                        raise ValueError(server_text(None, "storage_message_attachment_duplicate"))
                _validate_deleted_at(item.get("deleted_at"), "storage_deleted_at_message", message=item.get("id"))
                run = run_by_id.get(item.get("run_id"))
                request = request_by_id.get(item.get("request_id"))
                archived = isinstance(item.get("call"), dict)
                if item.get("run_id") is not None and ((not run and not archived) or run and run["room_id"] != item["room_id"]):
                    raise ValueError(server_text(None, "storage_message_run_link"))
                if item.get("request_id") is not None and (
                    (not request and not archived) or request and (request["room_id"] != item["room_id"] or request["run_id"] != item.get("run_id"))
                ):
                    raise ValueError(server_text(None, "storage_message_request_link"))
                if "input_payload" in item and not isinstance(item["input_payload"], dict):
                    raise ValueError(server_text(None, "storage_message_input_payload"))
                if "raw_text" in item and not isinstance(item["raw_text"], str):
                    raise ValueError(server_text(None, "storage_message_raw_text"))
                if "processing_errors" in item and (not isinstance(item["processing_errors"], list)
                        or any(not isinstance(e, str) for e in item["processing_errors"])):
                    raise ValueError(server_text(None, "storage_message_processing_errors"))
                if "submitted_plan" in item and not _plan_relative_path(item["submitted_plan"]):
                    raise ValueError(server_text(None, "storage_message_plan_path"))
                if "summary" in item and item["summary"] is not None and not isinstance(item["summary"], str):
                    raise ValueError(server_text(None, "storage_message_summary"))
                if "execution_error" in item and item["execution_error"] is not None and not isinstance(item["execution_error"], str):
                    raise ValueError(server_text(None, "storage_message_execution_error"))
                if "evidence" in item and item["evidence"] is not None and not isinstance(item["evidence"], dict):
                    raise ValueError(server_text(None, "storage_message_evidence"))
            if name == "proposals":
                if "retain_plan_file" in item and type(item["retain_plan_file"]) is not bool:
                    raise ValueError(server_text(None, "storage_plan_retention_bool"))
                if not _plan_relative_path(item.get("plan_path")):
                    raise ValueError(server_text(None, "storage_proposal_path"))
                if any(key in item for key in ("plan_version", "revision_of", "base_plan_version")):
                    raise ValueError(server_text(None, "storage_proposal_copy"))
                from ..plan.progress import validate_saved
                validate_saved(item)
                if "queue" in item:
                    from ..plan.plan_queue import validate_queue
                    validate_queue(item["queue"])
                if item.get("status") not in PROPOSAL_STATUSES:
                    raise ValueError(server_text(None, "storage_proposal_status"))
                if not _same_root(item.get("project_root"), root):
                    raise ValueError(server_text(None, "storage_proposal_other_project"))
                if any(k in item for k in ("model", "effort")) and any(
                    not isinstance(item.get(k), str) or not item[k].strip() or item[k] == "default"
                    for k in ("model", "effort")):
                    raise ValueError(server_text(None, "storage_proposal_profile"))
                source_id = item.get("source_message_id")
                source = message_by_id.get(source_id) if isinstance(source_id, str) else None
                if "source_message_id" in item and (not source or source.get("room_id") != item["room_id"]):
                    raise ValueError(server_text(None, "storage_proposal_source"))
    from .room_state_files import plan_summaries
    summaries = plan_summaries(state)
    pending = [os.path.normcase(item["plan_path"]) for item in summaries if item.get("status") == "pending"]
    if len(pending) != len(set(pending)):
        raise ValueError(server_text(None, "storage_proposal_duplicate"))
    attachment_ids = [a["id"] for message in all_messages(state) for a in message.get("attachments", [])]
    if len(attachment_ids) != len(set(attachment_ids)):
        raise ValueError(server_text(None, "storage_attachment_single_message"))
    from ..plan.lifecycle import validate_saved as validate_plan_results
    validate_plan_results(state)
    locks = all_locks(state)
    if len(locks) > 1:
        raise ValueError(server_text(None, "storage_lock_single"))
    summary_by_id = {item["id"]: item for item in summaries}
    for lock in locks:
        proposal = summary_by_id.get(lock.get("proposal_id"))
        if not _same_root(lock.get("project_root"), root) or not proposal:
            raise ValueError(server_text(None, "storage_lock_link"))
        if not lock.get("approval_id") or any(
            lock.get(key) != proposal.get(key) for key in ("run_id", "agent_id", "approval_id")
        ):
            raise ValueError(server_text(None, "storage_lock_owner"))
