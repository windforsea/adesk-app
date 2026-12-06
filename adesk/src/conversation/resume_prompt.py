from ..storage.store_settings import get_settings
from ..project.rooms_state import find_room
from .basics import find_request, find_run
from .delivery import omitted_history_line, select_agent_messages
from .prompting import (_current_block, _run_user_messages, history_line, hub_history_lines, pending_messages,
                        pending_blocks, quoted_lines, session_size_line, new_session_header, session_handoff_line)


def build_resume_prompt(state, request_id, plan, *, desk_memory="", structure_block=None):
    req = find_request(state, request_id)
    if not req:
        raise ValueError(f"Request '{request_id}'를 찾을 수 없습니다.")
    run = find_run(state, req.get("run_id"))
    if not run or run.get("kind") != "mention":
        raise ValueError("이어가는 세션은 일반 대화 실행에만 씁니다.")
    users, root, followup = _run_user_messages(state, run, req)
    pending = pending_messages(users, req)
    run = dict(run, followup=followup["text"] if followup else None)
    current = followup if run.get("followup") else root
    quoted_sources = pending + ([current] if current else [])
    quoted_ids = list(dict.fromkeys(mid for m in quoted_sources
                                    for mid in m.get("input_payload", {}).get("quoted_message_ids", [])))
    quoted_id_set = set(quoted_ids)
    quoted_copies = [item for m in quoted_sources
                     for item in m.get("input_payload", {}).get("quoted_messages", [])
                     if isinstance(item, dict)]
    current_id = current.get("id") if current else None
    pending_ids = {m["id"] for m in pending}
    diff = [m for m in plan.get("diff", []) if m.get("id") != current_id
            and m.get("id") not in quoted_id_set and m.get("id") not in pending_ids]
    model = req.get("model") or (plan.get("record") or {}).get("model")
    room = find_room(state, run["room_id"]) or {}
    if room.get("hub"):
        history = hub_history_lines(state, room, {m["id"] for m in users} | quoted_id_set
                                    | {item.get("id") for item in quoted_copies})
        omitted = 0
    else:
        diff, omitted = select_agent_messages(state, diff, req["agent_id"], model)
        history = [history_line(m, state) for m in diff]
    lines = []
    size = session_size_line(plan.get("record"), get_settings(state))
    if plan.get("mode") == "resume" and size:
        lines.append(size)
    lines.insert(0, new_session_header(state, req, record=plan.get("record"),
                                      desk_memory=desk_memory, structure_block=structure_block))
    handoff = session_handoff_line(state, req, current, plan)
    if handoff:
        lines.insert(1, handoff)
    lines.extend(history)
    if omitted:
        lines.append(omitted_history_line(omitted))
    lines.extend(quoted_lines(state, quoted_ids, run["room_id"], quoted_messages=quoted_copies))
    lines.extend(pending_blocks(state, pending))
    lines.append(_current_block(run, req, root, followup))
    return "\n".join(lines)
