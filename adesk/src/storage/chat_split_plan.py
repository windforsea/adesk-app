from collections import defaultdict
from copy import deepcopy

from ..conversation import request_states
from ..conversation.basics import all_messages, all_requests, all_runs, set_messages, set_requests, set_runs
from ..plan import lifecycle as plan_lifecycle
from ..plan.proposals_state import all_proposals, set_proposals
from ..project.rooms_state import all_rooms
from ..task.locks_state import all_locks
from . import chat_meta, chat_record, chat_storage, room_state_files, state_quarantine
from .store_validation import validate_state


SPLIT_MESSAGE_LIMIT = 480
KEEP_MESSAGE_COUNT = 240
SPLIT_FILE_BYTES = 2 * 1024 * 1024


def _proposal_closed(proposal):
    question = proposal.get("task_question") or {}
    stopped = (question.get("kind") == "stopped" and question.get("approval_id") == proposal.get("approval_id")
               and (proposal.get("plan_lifecycle") or {}).get("state") == "question")
    lifecycle_state = (proposal.get("plan_lifecycle") or {}).get("state")
    status = proposal.get("status")
    return (lifecycle_state in plan_lifecycle.CLOSED
            or status in ("rejected", "superseded")
            or (status == "cancelled" and not stopped))


def _request_message_ids(request, msg_by_id):
    ids = set()
    for key in ("user_message_id", "task_report_id"):
        if request.get(key) in msg_by_id:
            ids.add(request[key])
    for mid in request.get("user_message_ids") or ():
        if mid in msg_by_id:
            ids.add(mid)
    answer_id = (request.get("task_answer") or {}).get("message_id")
    if answer_id in msg_by_id:
        ids.add(answer_id)
    return ids


def _message_proposal_ids(message):
    return [pid for pid in (
        message.get("proposal_id"),
        (message.get("plan_result") or {}).get("proposal_id"),
        (message.get("implementation_control") or {}).get("proposal_id"),
    ) if isinstance(pid, str) and pid]


def _expand_bundle(messages, runs, requests, links):
    members = {"message": messages, "run": runs, "request": requests}
    pending = [(kind, key) for kind, keys in members.items() for key in keys]
    while pending:
        for kind, key in links.get(pending.pop(), ()):
            if key not in members[kind]:
                members[kind].add(key)
                pending.append((kind, key))


def _by_room(items):
    grouped = defaultdict(list)
    for item in items:
        grouped[item.get("room_id")].append(item)
    return grouped


def _split_index(state):
    locks = all_locks(state)
    return (_by_room(all_proposals(state)), _by_room(all_runs(state)), _by_room(all_requests(state)),
            {lk["proposal_id"] for lk in locks if lk.get("proposal_id")},
            {lk["run_id"] for lk in locks if lk.get("run_id")})


def plan_room_split(state, room, folder, *, room_messages=None, index=None):
    if room.get("split_damaged") is True:
        return None
    room_id = room["id"]
    if room_messages is None:
        room_messages = [(idx, m) for idx, m in enumerate(all_messages(state)) if m.get("room_id") == room_id]
    if not room_messages:
        return None
    archived_room = bool(room.get("archived"))
    if not archived_room:
        paths = (folder / "chat.md", chat_meta.meta_path(folder))
        if len(room_messages) < SPLIT_MESSAGE_LIMIT and not any(
            path.is_file() and path.stat().st_size >= SPLIT_FILE_BYTES for path in paths
        ):
            return None
        keep_window = {m["id"] for _, m in room_messages[-KEEP_MESSAGE_COUNT:]}
    else:
        keep_window = set()

    proposals, runs, requests, locked_proposals, locked_runs = index or _split_index(state)
    room_proposals = proposals[room_id]
    room_runs = runs[room_id]
    room_requests = requests[room_id]
    msg_by_id = {m["id"]: m for _, m in room_messages}
    prop_by_id = {p["id"]: p for p in room_proposals}
    run_by_id = {r["id"]: r for r in room_runs}
    req_by_id = {r["id"]: r for r in room_requests}

    bundle_msgs = {pid: set() for pid in prop_by_id}
    bundle_runs = {pid: set() for pid in prop_by_id}
    bundle_reqs = {pid: set() for pid in prop_by_id}

    for pid, prop in prop_by_id.items():
        for mid in (prop.get("source_message_id"),
                    (prop.get("task_question") or {}).get("message_id"),
                    (prop.get("plan_lifecycle") or {}).get("accepted_message_id")):
            if mid in msg_by_id:
                bundle_msgs[pid].add(mid)
        for step in (prop.get("plan_progress") or {}).get("steps", {}).values():
            if isinstance(step, dict) and step.get("review_message_id") in msg_by_id:
                bundle_msgs[pid].add(step["review_message_id"])
        if prop.get("run_id") in run_by_id:
            bundle_runs[pid].add(prop["run_id"])
    links = defaultdict(set)
    replies = defaultdict(set)
    for mid, msg in msg_by_id.items():
        for pid in _message_proposal_ids(msg):
            if pid in prop_by_id:
                bundle_msgs[pid].add(mid)
        if msg.get("task_report_id") in msg_by_id:
            replies[msg["task_report_id"]].add(mid)
            links["message", msg["task_report_id"]].add(("message", mid))
        for source in (msg, *chat_record.deliveries(msg)):
            if source.get("run_id") in run_by_id:
                links["run", source["run_id"]].add(("message", mid))
            if source.get("request_id") in req_by_id:
                links["request", source["request_id"]].add(("message", mid))
            if source is not msg and source.get("reply_request_id") in req_by_id:
                links["request", source["reply_request_id"]].add(("message", mid))
    for run in room_runs:
        if run.get("proposal_id") in prop_by_id:
            bundle_runs[run["proposal_id"]].add(run["id"])
    for req in room_requests:
        if req.get("run_id") in run_by_id:
            links["run", req["run_id"]].add(("request", req["id"]))
        if req.get("task_report_id") in msg_by_id:
            report = links["message", req["task_report_id"]]
            report.add(("request", req["id"]))
            if req.get("run_id") in run_by_id:
                report.add(("run", req["run_id"]))
        if req.get("proposal_id") in prop_by_id:
            pid = req["proposal_id"]
            bundle_reqs[pid].add(req["id"])
            if req.get("run_id") in run_by_id:
                bundle_runs[pid].add(req["run_id"])

    for req_id, req in req_by_id.items():
        for mid in _request_message_ids(req, msg_by_id):
            links["request", req_id].add(("message", mid))
    for pid in prop_by_id:
        _expand_bundle(bundle_msgs[pid], bundle_runs[pid], bundle_reqs[pid], links)

    kept_proposals = set()
    for pid, prop in prop_by_id.items():
        is_open = (not _proposal_closed(prop)
                   or pid in locked_proposals
                   or bool(bundle_runs[pid] & locked_runs)
                   or any(run_by_id[rid].get("status") in request_states.ACTIVE for rid in bundle_runs[pid])
                   or any(req_by_id[rid].get("status") in request_states.ACTIVE for rid in bundle_reqs[pid]))
        if is_open or bool(bundle_msgs[pid] & keep_window):
            kept_proposals.add(pid)

    kept_runs = {
        run["id"] for run in room_runs
        if run.get("status") in request_states.ACTIVE
        or run["id"] in locked_runs
        or (run.get("kind") != "task" and run.get("status") in request_states.ROOM_RESUMABLE
            and run.get("turn", 0) < run.get("max_turns", 0))
    }
    kept_reqs = {
        req["id"] for req in room_requests
        if req.get("status") in request_states.ACTIVE
        or (req.get("process_owner")
            and (req["process_owner"].get("cleanup_status") not in ("exited", "reaped")
                 or req.get("kind") == "task"
                 and (req["process_owner"].get("scope_evidence") or {}).get("active_processes") != 0))
    }
    kept_msgs = set(keep_window)

    kept = {"proposal": kept_proposals, "run": kept_runs, "request": kept_reqs, "message": kept_msgs}
    pending = [(kind, key) for kind, keys in kept.items() for key in keys]

    def keep(kind, key):
        if key not in kept[kind]:
            kept[kind].add(key)
            pending.append((kind, key))

    while pending:
        kind, key = pending.pop()
        if kind == "proposal":
            for mid in bundle_msgs[key]:
                keep("message", mid)
            for rid in bundle_runs[key]:
                keep("run", rid)
            for req_id in bundle_reqs[key]:
                keep("request", req_id)
            for step in (prop_by_id[key].get("plan_progress") or {}).get("steps", {}).values():
                parent = (step.get("inherited_from") or {}).get("proposal_id") if isinstance(step, dict) else None
                if parent in prop_by_id:
                    keep("proposal", parent)
        elif kind == "request":
            req = req_by_id[key]
            if req.get("run_id") in run_by_id:
                keep("run", req["run_id"])
            if req.get("proposal_id") in prop_by_id:
                keep("proposal", req["proposal_id"])
            for mid in _request_message_ids(req, msg_by_id):
                keep("message", mid)
        elif kind == "run":
            run = run_by_id[key]
            if run.get("proposal_id") in prop_by_id:
                keep("proposal", run["proposal_id"])
            for target, target_id in links.get(("run", key), ()):
                keep(target, target_id)
        else:
            msg = msg_by_id[key]
            for pid in _message_proposal_ids(msg):
                if pid in prop_by_id:
                    keep("proposal", pid)
            for source in (msg, *chat_record.deliveries(msg)):
                if source.get("run_id") in run_by_id:
                    keep("run", source["run_id"])
                if source.get("request_id") in req_by_id:
                    keep("request", source["request_id"])
                if source is not msg and source.get("reply_request_id") in req_by_id:
                    keep("request", source["reply_request_id"])
            if msg.get("task_report_id") in msg_by_id:
                keep("message", msg["task_report_id"])
            for mid in replies.get(key, ()):
                keep("message", mid)

    archived_msgs = [m for _, m in room_messages if m["id"] not in kept_msgs]
    if not archived_msgs:
        return None
    kept_pairs = [(idx, m) for idx, m in room_messages if m["id"] in kept_msgs]
    archived_proposals = [p for p in room_proposals if p["id"] not in kept_proposals]
    archived_runs = [r for r in room_runs if r["id"] not in kept_runs]
    archived_reqs = [r for r in room_requests if r["id"] not in kept_reqs]
    return dict(
        room_id=room_id,
        archived_msgs=archived_msgs,
        kept_pairs=kept_pairs,
        archived_proposals=archived_proposals,
        archived_runs=archived_runs,
        archived_reqs=archived_reqs,
        archived_msg_ids={m["id"] for m in archived_msgs},
        archived_proposal_ids={p["id"] for p in archived_proposals},
        archived_run_ids={r["id"] for r in archived_runs},
        archived_req_ids={r["id"] for r in archived_reqs},
    )


def split_targets(base, state):
    grouped = defaultdict(list)
    for index, message in enumerate(all_messages(state)):
        grouped[message.get("room_id")].append((index, message))
    split_index = _split_index(state)
    targets = {}
    for room in all_rooms(state):
        rid = room["id"]
        try:
            folder = room_state_files.room_dir(base, rid)
        except ValueError:
            continue
        items = grouped[rid]
        targets[rid] = (len(items), plan_room_split(state, room, folder, room_messages=items, index=split_index))
    return targets


def split_version(path, targets):
    files = [path, room_state_files.revision_path(path.parent)]
    for rid in targets:
        folder = room_state_files.room_dir(path.parent, rid)
        files.extend((folder / "state.json", folder / "setting.json", folder / "chat.md",
                      chat_meta.meta_path(folder)))
    return tuple(chat_storage.log_version(file) for file in files)


def encode_records(pairs, room_name):
    records, entries = [], []
    previous_message_id = None
    for order, message in pairs:
        record_id = chat_record.ensure_record_id(message.get("id", ""))
        record, entry = chat_record.encode(message, record_id, room_name, order=order,
                                           previous_message_id=previous_message_id)
        previous_message_id = message["id"]
        records.append(record)
        entries.append(chat_meta.entry_line(entry))
    return records, entries


def _prepare(state, root, plan):
    room_id = plan["room_id"]
    single_room = len(all_rooms(state)) == 1
    kept_msgs = [deepcopy(m) for _, m in plan["kept_pairs"]]
    candidate = dict(state)
    set_messages(candidate, [m for m in all_messages(state) if m.get("room_id") != room_id] + kept_msgs)
    set_proposals(candidate, [p for p in all_proposals(state)
                              if p.get("room_id") != room_id or p["id"] not in plan["archived_proposal_ids"]])
    set_runs(candidate, [r for r in all_runs(state)
                         if r.get("room_id") != room_id or r["id"] not in plan["archived_run_ids"]])
    set_requests(candidate, [r for r in all_requests(state)
                             if r.get("room_id") != room_id or r["id"] not in plan["archived_req_ids"]])
    chat_storage.archive_calls(candidate, {room_id})
    validate_state(candidate, root)
    plan_lifecycle.validate_saved(candidate)
    archived_work = dict(
        messages=deepcopy(plan["archived_msgs"]),
        runs=plan["archived_runs"],
        requests=plan["archived_reqs"],
        proposals=[],
    )
    chat_storage.archive_calls(archived_work, {room_id})
    kept_by_id = {m["id"]: m for m in kept_msgs}
    rewritten_pairs = [
        (new_idx if single_room else orig_idx, kept_by_id[m["id"]])
        for new_idx, (orig_idx, m) in enumerate(plan["kept_pairs"])
    ]
    archived = enumerate(archived_work["messages"])
    return encode_records(archived, room_id), encode_records(rewritten_pairs, room_id)


def prepare_splits(state, root, targets, records):
    prepared = {}
    for rid, (_, plan) in targets.items():
        if plan is None:
            continue
        try:
            prepared[rid] = _prepare(state, root, plan)
        except state_quarantine.VALIDATION_ERRORS as exc:
            if records is not None:
                records.error("chat_archive_split", f"room={rid} {exc}")
    return prepared
