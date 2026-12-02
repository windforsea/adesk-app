# -*- coding: utf-8 -*-

from ..storage.chat_record import deliveries
from ..message_rules import is_human_message
from .session_resume import session_slot


def message_recipients(message):
    target = message.get("target")
    if target and target != "ALL":
        return [target]
    return [item["agent_id"] for item in deliveries(message) if item.get("agent_id")] or None


def select_agent_messages(state, messages, agent_id, model):
    requests = {r["id"]: r for r in state.get("requests", [])}
    runs = {r["id"]: r for r in state.get("runs", [])}
    target = session_slot(agent_id, model), model

    def profile_model(run_id, agent):
        return ((runs.get(run_id) or {}).get("agent_profiles") or {}).get(agent, {}).get("model")

    def same_call(agent, found):
        return model is None or found is None or (session_slot(agent, found), found) == target

    def delivery_model(message, item):
        request = requests.get(item.get("request_id")) or requests.get(item.get("reply_request_id")) or {}
        return (request.get("model") or (item.get("call") or {}).get("model")
                or profile_model(item.get("run_id", message.get("run_id")), agent_id))

    selected, omitted = [], 0
    for message in messages:
        if is_human_message(message):
            recipients = message_recipients(message)
            items = deliveries(message, agent_id=agent_id)
            include = recipients is None or agent_id in recipients and (
                not items or any(same_call(agent_id, delivery_model(message, item)) for item in items))
        else:
            sender = message.get("sender")
            found = (message.get("model") or (message.get("call") or {}).get("model")
                     or (requests.get(message.get("request_id")) or {}).get("model")
                     or profile_model(message.get("run_id"), sender))
            include = sender == agent_id and same_call(sender, found)
        if include:
            selected.append(message)
        else:
            omitted += 1
    return selected, omitted


def omitted_history_line(count):
    return f"다른 AI와의 대화 {count}건은 생략했습니다. 필요하면 같은 폴더의 chat*.md에서 검색하세요."


def refresh_followup(state, run):
    pending = [m for m in state["messages"] if not m.get("deleted_at")
               and any(d.get("status") == "queued" and d.get("kind") != "new"
                       for d in deliveries(m, run_id=run["id"]))]
    run["followup"] = pending[-1]["text"] if pending else None


def bind_request(state, request):
    linked = []
    for message in state["messages"]:
        if message.get("deleted_at"):
            continue
        for item in deliveries(message, run_id=request["run_id"], agent_id=request["agent_id"]):
            if item.get("kind") in ("new", "scheduled") and item.get("request_id") in (None, request["id"]):
                item.update(request_id=request["id"], status="running", reason="")
                linked.append(message["id"])
    if linked:
        request["user_message_ids"] = linked
        request["user_message_id"] = linked[-1]


def link_reply(state, request, reply):
    for message in state["messages"]:
        for item in deliveries(message, run_id=request["run_id"], agent_id=request["agent_id"]):
            if (item.get("request_id") == request["id"] and item.get("status") in ("running", "same_turn")
                    or item.get("reply_request_id") == request["id"]):
                item.update(reply_request_id=request["id"])
                if item.get("kind") in ("new", "scheduled"):
                    item["status"] = reply["status"]
                    if reply["status"] == "failed":
                        item["reason"] = reply["text"]


def _live_items(state, request):
    for message in state["messages"]:
        for item in deliveries(message, run_id=request["run_id"], agent_id=request["agent_id"]):
            if (item.get("request_id") == request["id"] and item.get("status") in ("same_turn", "next_turn")
                    and not item.get("reply_request_id")):
                yield item


def link_live_reply(state, request, delivery_id=None):
    linked = [item for item in _live_items(state, request) if item["status"] == "same_turn"
              or delivery_id is not None and item.get("delivery_id") == delivery_id]
    for item in linked:
        item["reply_request_id"] = request["id"]
    return bool(linked)


def requeue_unanswered(state, request):
    pending = list(_live_items(state, request))
    for item in pending:
        item.update(status="queued", reason="", delivery_id=None)
    if pending:
        refresh_followup(state, next(r for r in state["runs"] if r["id"] == request["run_id"]))
    return bool(pending)


def validate_deliveries(message, runs, requests):
    if "deliveries" not in message:
        return
    items = message["deliveries"]
    if not isinstance(items, list) or any(not isinstance(d, dict) for d in items):
        raise ValueError("메시지의 deliveries는 객체 배열이어야 합니다.")
    agents = [d.get("agent_id") for d in items]
    if any(not isinstance(a, str) or not a for a in agents) or len(set(agents)) != len(agents):
        raise ValueError("메시지 전달 대상이 누락되었거나 중복되었습니다.")
    for item in items:
        if (not isinstance(item.get("run_id"), str) or not item["run_id"]
                or item.get("kind") not in ("new", "scheduled", "live", "task")
                or item.get("status") not in ("queued", "running", "completed", "failed", "cancelled", "same_turn", "next_turn")
                or not isinstance(item.get("reason"), str)):
            raise ValueError("메시지의 대상별 전달 형식이 유효하지 않습니다.")
        run = runs.get(item["run_id"])
        if (run is None and not isinstance(item.get("call"), dict)
                or run is not None and run["room_id"] != message["room_id"]):
            raise ValueError("대상별 전달의 실행·대화방 연결이 유효하지 않습니다.")
        if run and item["kind"] in ("new", "scheduled") and item["agent_id"] not in run.get("participants", []):
            raise ValueError("대상별 전달의 AI가 실행 참여자에 없습니다.")
        for key in ("request_id", "reply_request_id"):
            identifier = item.get(key)
            if identifier is not None:
                if not isinstance(identifier, str) or not identifier:
                    raise ValueError("대상별 전달의 요청 ID가 유효하지 않습니다.")
                request = requests.get(identifier)
                if (request is None and not isinstance(item.get("call"), dict)
                        or request is not None and (request["run_id"] != item["run_id"]
                            or request["room_id"] != message["room_id"] or request["agent_id"] != item["agent_id"])):
                    raise ValueError("대상별 전달의 요청·실행·대화방 연결이 유효하지 않습니다.")
        if item["status"] in ("same_turn", "next_turn") and (
                not isinstance(item.get("delivery_id"), str) or not item["delivery_id"] or not item.get("request_id")):
            raise ValueError("수락한 전달의 요청·delivery_id가 없습니다.")
