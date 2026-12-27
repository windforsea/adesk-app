# -*- coding: utf-8 -*-
from __future__ import annotations

import uuid
from datetime import datetime, timezone, timedelta
from typing import Optional

from . import request_states


KST = timezone(timedelta(hours=9))


def format_created_at(iso_str: Optional[str]) -> str:
    if not iso_str or not isinstance(iso_str, str):
        return "시간 미상"
    try:
        dt = datetime.fromisoformat(iso_str)
    except (ValueError, TypeError):
        return "시간 미상"
    if dt.tzinfo is None or dt.tzinfo.utcoffset(dt) is None:
        return "시간 미상"
    utc_dt = dt.astimezone(timezone.utc)
    kst_dt = dt.astimezone(KST)
    return f"{utc_dt.isoformat()} (Asia/Seoul {kst_dt.isoformat()})"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_uuid() -> str:
    return uuid.uuid4().hex


def all_messages(state):
    return state.get("messages") or []


def messages_list(state):
    return state.setdefault("messages", [])


def find_message(state, message_id):
    if message_id is None:
        return None
    return next((message for message in all_messages(state) if message.get("id") == message_id), None)


def require_message(state, message_id):
    return next(message for message in all_messages(state) if message.get("id") == message_id)


def append_message_item(state, message):
    messages_list(state).append(message)
    return message


def close_question(state, question):
    question["state"] = "closed"
    for message in all_messages(state):
        if message.get("id") == question.get("message_id") and isinstance(message.get("task_question"), dict):
            message["task_question"]["state"] = "closed"


def set_messages(state, messages):
    state["messages"] = messages


def all_requests(state):
    return state.get("requests") or []


def requests_list(state):
    return state.setdefault("requests", [])


def has_requests(state):
    return "requests" in state


def find_request(state, request_id):
    if request_id is None:
        return None
    return next((request for request in all_requests(state) if request.get("id") == request_id), None)


def require_request(state, request_id):
    return next(request for request in all_requests(state) if request.get("id") == request_id)


def append_request(state, request):
    requests_list(state).append(request)
    return request


def set_requests(state, requests):
    state["requests"] = requests


def all_runs(state):
    return state.get("runs") or []


def runs_list(state):
    return state.setdefault("runs", [])


def find_run(state, run_id):
    if run_id is None:
        return None
    return next((run for run in all_runs(state) if run.get("id") == run_id), None)


def require_run(state, run_id):
    return next(run for run in all_runs(state) if run.get("id") == run_id)


def append_run(state, run):
    runs_list(state).append(run)
    return run


def set_runs(state, runs):
    state["runs"] = runs


def is_active(item):
    return item.get("status") in request_states.ACTIVE


def is_completed_reply(message):
    return not message.get("progress") and message.get("status") == request_states.COMPLETED


def is_settled_reply(message):
    return (not message.get("deleted_at") and not message.get("progress")
            and message.get("status") in (request_states.COMPLETED, request_states.FAILED))
