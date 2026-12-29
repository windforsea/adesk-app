from ..storage.store_settings import get_settings
from ..project.rooms_state import find_room
from .delivery import omitted_history_line, select_agent_messages
from .prompting import (call_inputs, call_request_run, chat_header_lines, history_line, hub_history_lines,
                        request_lines, session_size_line)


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
        diff = [m for m in plan.get("diff", []) if m.get("id") not in inputs["excluded"]]
        model = req.get("model") or (plan.get("record") or {}).get("model")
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
