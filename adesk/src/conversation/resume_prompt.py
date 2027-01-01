from ..storage.chat_record import deliveries
from ..storage.store_settings import get_settings
from ..project.rooms_state import find_room
from .delivery import omitted_history_line, select_agent_messages
from .prompting import (call_inputs, call_request_run, chat_header_lines, history_line, hub_history_lines,
                        request_lines, session_size_line)
from .session_resume import session_slot


def build_resume_prompt(state, request_id, plan, *, desk_memory="", structure_block=None, shared_blocks=None):
    req, run = call_request_run(state, request_id)
    if run.get("kind") != "mention":
        raise ValueError("이어가는 세션은 일반 대화 실행에만 씁니다.")
    inputs = call_inputs(state, req, run)
    room = find_room(state, run["room_id"]) or {}
    if room.get("hub"):
        history = hub_history_lines(state, room, inputs["excluded"] | inputs["user_ids"])
        omitted = 0
    else:
        record = plan.get("record") or {}
        last_request_id = record.get("last_request_id")
        model = req.get("model") or record.get("model")
        own_slot = session_slot(req["agent_id"], model)
        excluded = inputs["excluded"] | inputs["user_ids"]

        def skip_diff(message):
            if message.get("id") in excluded:
                return True
            ai_record = message.get("ai_message")
            if not ai_record:
                return False
            if ai_record["direction"] == "out":
                msg_model = message.get("model")
                return (message.get("sender") == req["agent_id"]
                        and (model is None or msg_model is None
                             or (session_slot(req["agent_id"], msg_model), msg_model) == (own_slot, model)))
            return any(d.get("status") in ("same_turn", "next_turn")
                       and (last_request_id and d.get("request_id") == last_request_id
                            or d.get("request_id") == req["id"])
                       for d in deliveries(message, agent_id=req["agent_id"]))

        diff = [m for m in plan.get("diff", []) if not skip_diff(m)]
        diff, omitted = select_agent_messages(state, diff, req["agent_id"], model)
        history = [history_line(m, state) for m in diff]
    lines = chat_header_lines(state, req, inputs, plan, structure_block=structure_block, desk_memory=desk_memory,
                              record=plan.get("record"), shared_blocks=shared_blocks)
    size = session_size_line(plan.get("record"), get_settings(state))
    if plan.get("mode") == "resume" and size:
        lines.append(size)
    lines.extend(history)
    if omitted:
        lines.append(omitted_history_line(omitted))
    lines.extend(inputs["quotes"])
    lines.extend(request_lines(state, req, inputs))
    return "\n".join(lines)
