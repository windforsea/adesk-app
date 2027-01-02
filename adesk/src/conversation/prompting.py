# -*- coding: utf-8 -*-
from __future__ import annotations

import json
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional

from ..storage.attachment_prompt import prompt_section
from ..storage.store_settings import get_settings, normalize_project_root
from ..project.rooms_state import all_rooms, find_room, require_room
from .basics import find_request, find_run, format_created_at, is_completed_reply, is_settled_reply
from .desk_guide import (desk_usage_block, chat_state_line, chat_find_text, identity_line,
                         hub_display_name, hub_ids, hub_paths_line, wrap_session_rules)
from .history import _proposal_line
from ..storage.chat_record import deliveries
from ..message_rules import is_human_message
from ..identity import CLI_NAMES
from .ai_messages import is_incoming_ai_message, source_label
from .discussion_text import (
    discussion_stage_guide,
    extract_disputed_lines,
    extract_revision,
    split_target_sections,
)
from .prompt_items import CHAT_TITLE_RULE
from .prompt_files import read_section, render_prompt
from .starting import assigned_title


def new_session_header(state, request, *, structure_block=None, desk_memory="", record=None,
                       shared_blocks=None, guide_rules=None) -> str:
    if guide_rules is None:
        from .completion import reply_marker_options
        from .guide_ledger import select_call
        options = reply_marker_options(state, request)
        if desk_memory:
            request = dict(request, desk_memory_dir=desk_memory)
        guide_rules = select_call(state, request, *options, structure=structure_block,
                                  shared_blocks=shared_blocks, record=record).chat_header(state, request)
    lines = [guide_rules, chat_state_line(state, request)]
    if assigned_title(state, request):
        lines.append(CHAT_TITLE_RULE)
    return "\n".join(filter(None, lines))


def session_size_line(record, settings) -> str:
    tokens = (record or {}).get("context_tokens", 0)
    threshold = settings.get("context_warn_tokens", 270000)
    if not tokens or not threshold:
        return ""
    return f"현재 세션 크기: 약 {tokens / 1000:g}K 토큰 · 세션 권고 기준: {threshold / 1000:g}K (넘어도 작업은 계속된다)"


def history_line(m: Dict[str, Any], state: Dict[str, Any], *, ids=None) -> str:
    proposal = _proposal_line(m)
    display_text = m.get("text") if isinstance(m.get("text"), str) else m.get("summary") or m.get("raw_text") or ""
    attached = m.get("attachments", []) if not m.get("deleted_at") else []
    if attached:
        display_text += f"\n(첨부 {len(attached)}개: " + ", ".join(a["name"] for a in attached) + ")"
    plan_reference = (m.get("input_payload") or {}).get("plan_reference")
    if plan_reference and not m.get("deleted_at"):
        display_text += f"\n(계획 참조: {PurePosixPath(plan_reference['path']).name})"
    remote = m.get("remote")
    ai_msg = m.get("ai_message")
    if remote:
        sender = " · ".join(filter(None, (remote.get("ai"), hub_display_name(state, m.get("room_id"), remote, ids=ids))))
    elif ai_msg and ai_msg.get("direction") == "in":
        sender = source_label(ai_msg)
    else:
        sender = m.get("sender", "알 수 없음")
    return (f"[{sender}]: {display_text}\n(id={m['id']}; time={format_created_at(m.get('created_at'))})"
            + ("\n" + proposal if proposal else "")
            + "".join("\n" + key + ": " + json.dumps(m[key], ensure_ascii=False)
                      for key in ("summary", "evidence", "processing_errors", "execution_error", "verification", "process_ended", "proposal_status")
                      if key in m and m[key] is not None))


def _norm_project_key(root) -> str:
    if not isinstance(root, str) or not root.strip():
        return ""
    return normalize_project_root(root)


def _hub_order(message):
    seq = message.get("hub_seq")
    unsent = message.get("hub_unsent") or seq is None
    return unsent, 0 if unsent else seq


def hub_history_lines(state, room, exclude_ids, *, ids=None):
    if not room.get("hub"):
        return []
    messages = [m for m in state.get("messages", []) if m.get("room_id") == room["id"]
                and m["id"] not in exclude_ids and _handoff_target(m)]
    if not messages:
        return []
    if ids is None:
        ids = hub_ids(state, room["id"])
    return ["공용 방 이력(참고 자료):", *(history_line(m, state, ids=ids) for m in sorted(messages, key=_hub_order))]


def quote_copies(quoted_messages):
    return {
        item["id"]: item for item in (quoted_messages or ())
        if isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"]
    }


def prompt_quotes(state, room_id, pending, current):
    inputs = pending + ([current] if current else [])
    payloads = [m.get("input_payload") or {} for m in inputs]
    ids = list(dict.fromkeys(mid for p in payloads for mid in p.get("quoted_message_ids", [])))
    copies = [item for p in payloads for item in p.get("quoted_messages", []) if isinstance(item, dict)]
    excluded = {m.get("id") for m in inputs} | set(ids) | {item.get("id") for item in copies}
    return quoted_lines(state, ids, room_id, copies), excluded


def quoted_lines(state: Dict[str, Any], quoted_ids, room_id: str, quoted_messages=()) -> List[str]:
    copies = quote_copies(quoted_messages)
    if not quoted_ids and not copies:
        return []
    titles = {r.get("id"): r.get("title") for r in all_rooms(state)}
    current_root = _norm_project_key(get_settings(state).get("project_root"))

    ordered_ids = list(dict.fromkeys([*(quoted_ids or ()), *copies]))

    state_by_id = {}
    if any(mid not in copies for mid in ordered_ids):
        state_by_id = {m.get("id"): m for m in state.get("messages", []) if not m.get("deleted_at")}

    def format_copy(copy: Dict[str, Any]) -> str:
        copy_root_raw = copy.get("project_root") or ""
        copy_root = _norm_project_key(copy_root_raw)
        same_project = (not copy_root) or (not current_root) or (copy_root == current_root)
        copy_room_id = copy.get("room_id")
        copy_room_title = copy.get("room_title") or (titles.get(copy_room_id) if same_project else "") or "삭제된 방"
        body = copy.get("line") or ""
        if not same_project:
            project_name = copy.get("project_name") or (Path(copy_root_raw).name if copy_root_raw else "") or copy_root_raw
            return f"(프로젝트: {project_name} · 방: {copy_room_title}) {body}"
        if copy_room_id != room_id:
            return f"(방: {copy_room_title}) {body}"
        return body

    room_hub_ids = {}
    result = []
    for mid in ordered_ids:
        if mid in copies:
            result.append(format_copy(copies[mid]))
            continue
        message = state_by_id.get(mid)
        if message is None:
            continue
        msg_room_id = message.get("room_id")
        ids = None
        if message.get("remote"):
            if msg_room_id not in room_hub_ids:
                room_hub_ids[msg_room_id] = hub_ids(state, msg_room_id)
            ids = room_hub_ids[msg_room_id]
        line = history_line(message, state, ids=ids)
        if msg_room_id == room_id:
            result.append(line)
        else:
            result.append(f"(방: {titles.get(msg_room_id) or '삭제된 방'}) " + line)
    if not result:
        return []
    return ["체크 인용:", *result]


HANDOFF_REASONS = dict(model="모델 변경", pc="다른 PC", prompt_policy="안내 형식 변경", cwd="작업 경로 변경",
                       cursor="세션 기록 위치 없음", none="이 칸의 첫 세션", boundary="맥락 초기화",
                       queue_check_switch="점검 AI 교체")
HANDOFF_POSITIONS = dict(current="호출 메시지 id={}", own="이 AI의 마지막 메시지 id={}", previous="직전 메시지 id={}")


def _handoff_target(message) -> bool:
    return (is_settled_reply(message)
            and message.get("purpose") not in ("context_clear", "task_report", "task_board")
            and "process_ended" not in message
            and isinstance(message.get("text"), str) and bool(message["text"].strip()))


def session_handoff(state, room, reason, before_id=None, own_ids=()) -> str:
    messages = [m for m in state.get("messages", []) if m.get("room_id") == room["id"]]
    if before_id is not None:
        messages = messages[:next((i for i, m in enumerate(messages) if m.get("id") == before_id), 0)]
    targets = [m for m in messages if _handoff_target(m)]
    if room.get("hub"):
        targets.sort(key=_hub_order)
    if not targets:
        return ""
    own = next((m for m in reversed(targets) if not m.get("remote") and m["id"] in own_ids), None)
    positions = [HANDOFF_POSITIONS["current"].format(before_id)] if before_id is not None else []
    positions.append(HANDOFF_POSITIONS["own"].format(own["id"]) if own else
                     HANDOFF_POSITIONS["previous"].format(targets[-1]["id"]))
    root = get_settings(state).get("project_root", "")
    return render_prompt("2_chat.md", "session_handoff", value_0=room.get("title", ""),
                         value_1=" · ".join(positions), value_2=HANDOFF_REASONS.get(reason, reason or ""),
                         chat_find=chat_find_text(root, room["id"]))


def session_handoff_line(state, req, current, plan):
    if plan.get("mode") != "new" or plan.get("reason") == "discussion" or not current:
        return ""
    room = require_room(state, req["room_id"])
    return session_handoff(state, room, plan.get("reason"), current["id"], plan.get("handoff_message_ids") or ())


def _select_run_user_messages(state: Dict[str, Any], run: Dict[str, Any], request=None) -> tuple:
    agent_id = request["agent_id"] if request else None

    def matching_deliveries(message):
        return [
            d for d in deliveries(message, run_id=run["id"], agent_id=agent_id)
            if d.get("status") not in ("same_turn", "next_turn")
            and (d.get("kind") == "new" or request is None
                 or d.get("request_id") in (None, request["id"]))
        ]

    def belongs(message):
        if message.get("remote"):
            return False
        if "deliveries" not in message:
            return message.get("run_id") == run["id"] and is_human_message(message)
        return (is_human_message(message) or is_incoming_ai_message(message)) and bool(matching_deliveries(message))

    def queued_live_only(message):
        return "deliveries" in message and all(
            d.get("kind") == "live" and d.get("status") == "queued"
            for d in matching_deliveries(message)
        )

    all_run_user_messages = [
        m for m in state.get("messages", [])
        if m.get("room_id") == run.get("room_id") and belongs(m)
    ]
    alive = [m for m in all_run_user_messages if not m.get("deleted_at")]
    if alive:
        all_run_user_messages = alive
    without_queued_live = [m for m in all_run_user_messages if not queued_live_only(m)]
    dropped_live_ids = set()
    if without_queued_live:
        dropped_live_ids = {m["id"] for m in all_run_user_messages if queued_live_only(m) and m.get("id")}
        all_run_user_messages = without_queued_live
    if all_run_user_messages:
        root_user_msg = all_run_user_messages[0]
        latest_followup_msg = all_run_user_messages[-1] if len(all_run_user_messages) > 1 else None
    else:
        has_deleted_msg = any(m.get("run_id") == run["id"] and m.get("deleted_at") is not None for m in state.get("messages", []))
        if has_deleted_msg:
            raise ValueError("실행에 대응하는 삭제된 메시지가 존재합니다.")
        root_user_msg = None
        latest_followup_msg = None
    return all_run_user_messages, root_user_msg, latest_followup_msg, dropped_live_ids


def run_user_messages(state: Dict[str, Any], run: Dict[str, Any], request=None) -> tuple:
    return _select_run_user_messages(state, run, request)[:3]


def format_incoming_ai_message(message, *, task_reference=False):
    record = message["ai_message"]
    reply_arg = f"send {record['target_id']} --ai {CLI_NAMES[record['agent']]}"
    header_parts = [f"출처: {source_label(record)}", reply_arg, f"id={message['id']}",
                    format_created_at(message.get("created_at"))]
    header = f"[다른 방의 AI가 보낸 글] {' · '.join(header_parts)}"
    guide = read_section("2_chat.md", "ai_message_received")
    guide += "\n" + read_section("2_chat.md", "ai_message_task_note" if task_reference else "ai_message_report")
    return "\n\n".join([header, message.get("text", ""), guide])


def _current_block(run: Dict[str, Any], req: Dict[str, Any], root_user_msg: Optional[Dict[str, Any]],
                   latest_followup_msg: Optional[Dict[str, Any]]) -> str:
    current_message = latest_followup_msg if run.get("followup") else root_user_msg
    if run.get("followup"):
        curr_id = latest_followup_msg.get("id") if latest_followup_msg else run.get("id")
        curr_time = format_created_at(latest_followup_msg.get("created_at") if latest_followup_msg else run.get("updated_at"))
        curr_text = run["followup"]
    else:
        curr_id = root_user_msg.get("id") if root_user_msg else run.get("id")
        curr_time = format_created_at(root_user_msg.get("created_at") if root_user_msg else run.get("created_at"))
        if root_user_msg and not root_user_msg.get("deleted_at") and isinstance(root_user_msg.get("text"), str):
            curr_text = root_user_msg["text"]
        else:
            curr_text = run.get("root_text", "")
    if current_message and is_incoming_ai_message(current_message):
        block = format_incoming_ai_message(current_message)
    else:
        block = f"[현재 인간 요청] {curr_id} · {curr_time}\n{curr_text}"
    section = prompt_section(req.get("attachments", []), req["agent_id"], req.get("quoted_attachment_missing", ()),
                             req.get("quoted_attachment_overflow", ()))
    from ..plan.references import prompt_block
    return "\n\n".join(filter(None, [prompt_block(current_message), block, section]))


def pending_messages(users, request, *, after_stop=False):
    if len(users) < 2:
        return []
    linked = set(request.get("user_message_ids") or [])
    if users[-1]["id"] not in linked:
        return []
    pending = []
    for message in users[:-1]:
        if message.get("deleted_at") or message["id"] not in linked:
            continue
        routes = deliveries(message, run_id=request["run_id"], agent_id=request["agent_id"])
        if not any(item.get("request_id") == request["id"] and item.get("status") == "running"
                   and item.get("kind") in ("new", "scheduled") for item in routes):
            continue
        if not after_stop and any(item.get("kind") == "new" and item.get("status") == "completed"
                                  for item in deliveries(message)):
            continue
        pending.append(message)
    return pending


def pending_blocks(state, messages):
    from ..plan.references import prompt_block
    return [
        format_incoming_ai_message(m) if is_incoming_ai_message(m)
        else "\n".join(filter(None, [prompt_block(m), history_line(m, state)]))
        for m in messages
    ]


def call_request_run(state, request_id):
    req = find_request(state, request_id)
    if not req:
        raise ValueError(f"Request '{request_id}'를 찾을 수 없습니다.")
    run = find_run(state, req.get("run_id"))
    if not run:
        raise ValueError(f"Run '{req.get('run_id')}'를 찾을 수 없습니다.")
    return req, run


def call_inputs(state, req, run):
    users, root, followup, dropped_live_ids = _select_run_user_messages(state, run, req)
    pending = pending_messages(users, req, after_stop=run.get("after_user_stop"))
    run = dict(run, followup=followup["text"] if followup else None)
    current = followup if run.get("followup") else root
    quotes, excluded = prompt_quotes(state, run["room_id"], pending, current)
    return dict(run=run, users=users, root=root, followup=followup, pending=pending,
                quotes=quotes, excluded=excluded | dropped_live_ids, user_ids={m["id"] for m in users})


def chat_header_lines(state, req, inputs, session_plan, *, structure_block=None, desk_memory="", record=None,
                      shared_blocks=None):
    handoff = session_handoff_line(state, req, inputs["followup"] or inputs["root"], session_plan or {})
    return [new_session_header(state, req, structure_block=structure_block, desk_memory=desk_memory, record=record,
                               shared_blocks=shared_blocks, guide_rules=(session_plan or {}).get("guide_rules")),
            *([handoff] if handoff else [])]


def request_lines(state, req, inputs):
    notice = [read_section("2_chat.md", "after_user_stop")] if inputs["run"].get("after_user_stop") else []
    return [*notice, *pending_blocks(state, inputs["pending"]),
            _current_block(inputs["run"], req, inputs["root"], inputs["followup"])]


class PromptingMixin:
    @staticmethod
    def _stage_answers(state: Dict[str, Any], run: Dict[str, Any], stage: int) -> Dict[str, Dict[str, Any]]:
        stage_requests = {
            r["id"]: r for r in state.get("requests", [])
            if r.get("run_id") == run["id"] and r.get("stage") == stage
        }
        answers: Dict[str, Dict[str, Any]] = {}
        for m in state.get("messages", []):
            if (m.get("run_id") != run["id"] or not is_completed_reply(m)
                    or m.get("deleted_at") is not None or m.get("remote")):
                continue
            stage_req = stage_requests.get(m.get("request_id"))
            if stage_req and m.get("sender") == stage_req.get("agent_id"):
                answers[stage_req["agent_id"]] = m
        return answers

    def _discussion_stage_inputs(self, state: Dict[str, Any], run: Dict[str, Any], stage: int, agent_id: str,
                                 own_draft: bool = True) -> List[str]:
        participants = run.get("participants", [])

        def require(answers: Dict[str, Dict[str, Any]], source_stage: int, participant: str) -> Dict[str, Any]:
            if participant not in answers:
                raise ValueError(f"토의 {source_stage}단계 {participant} 답변이 없어 다음 단계 입력을 만들 수 없습니다.")
            return answers[participant]

        def block(msg: Dict[str, Any], body: str, note: str = "") -> str:
            return (f"--- {msg.get('sender', 'AI')}{note} (시간: {format_created_at(msg.get('created_at'))}) ---\n{body}")

        lines: List[str] = []
        others = [p for p in participants if p != agent_id]
        if stage == 2:
            drafts = self._stage_answers(state, run, 1)
            lines.append("\n다른 참여자의 1단계 초안:")
            for p in others:
                msg = require(drafts, 1, p)
                lines.append(block(msg, msg.get("text", "")))
        elif stage == 3:
            if own_draft:
                own = require(self._stage_answers(state, run, 1), 1, agent_id)
                lines.append("\n당신의 1단계 초안:")
                lines.append(block(own, own.get("text", "")))
            critiques = self._stage_answers(state, run, 2)
            lines.append("\n당신의 초안에 대한 다른 참여자의 2단계 지적:")
            for critic in others:
                msg = require(critiques, 2, critic)
                sections, unclassified, found = split_target_sections(msg.get("text", ""), participants)
                if not found:
                    lines.append(block(msg, msg.get("text", ""), " · 미분류(섹션 구분 실패), 원문 전체"))
                    continue
                if agent_id in sections:
                    lines.append(block(msg, sections[agent_id]))
                else:
                    lines.append(block(msg, f"{critic}은 이 안에 대한 섹션을 작성하지 않았다(누락).", " · 누락"))
                if unclassified:
                    lines.append(block(msg, unclassified, " · 미분류"))
        elif stage == 4:
            revisions = self._stage_answers(state, run, 3)
            lines.append("\n모든 참여자의 3단계 보강안(본인 포함):")
            for p in participants:
                msg = require(revisions, 3, p)
                revision = extract_revision(msg.get("text", ""))
                if revision is None:
                    lines.append(block(msg, msg.get("text", ""), " · 보강안 구분 실패, 원문 전체"))
                else:
                    lines.append(block(msg, revision))
            lines.append("\n보류·반박된 지적(3단계 지적 처리에서 발췌):")
            for p in participants:
                msg = revisions[p]
                disputed = extract_disputed_lines(msg.get("text", ""))
                if disputed is None:
                    body = "지적 처리 섹션을 찾지 못했다(구분 실패). 위 원문을 확인한다."
                else:
                    body = "\n".join(disputed) or "보류·반박 없음"
                lines.append(block(msg, body))
        return lines

    def build_prompt(self, state: Dict[str, Any], request_id: str,
                     structure_block: Optional[str] = None,
                     desk_memory: str = "", session_plan=None, shared_blocks=None) -> str:
        req, run = call_request_run(state, request_id)
        room = find_room(state, run.get("room_id"))
        if not room or room.get("deleted_at") is not None:
            raise ValueError("삭제된 대화방의 프롬프트는 생성할 수 없습니다.")
        inputs = call_inputs(state, req, run)
        run, root, followup = inputs["run"], inputs["root"], inputs["followup"]
        staged = run["kind"] == "discussion"
        stage = (req.get("stage") or run.get("stage_index", 1)) if staged else None
        agent_id = req["agent_id"]
        settings = get_settings(state)
        if staged and stage == 3 and (session_plan or {}).get("mode") == "resume":
            guide = discussion_stage_guide(stage, settings, resume=True)
            ids = hub_ids(state, room["id"]) if room.get("hub") else None
            usage = [hub_paths_line(state, "1_discussion.md", room["id"], ids=ids)] if ids is not None else []
            return "\n".join([*usage, render_prompt("1_discussion.md", "stage", guide=guide),
                              *hub_history_lines(state, room, inputs["user_ids"], ids=ids),
                              *self._discussion_stage_inputs(state, run, stage, agent_id, own_draft=False)])
        if staged:
            guides = dict(usage=desk_usage_block(state, "토의", desk_memory=desk_memory, room_id=room["id"],
                                                 stage=stage, work_root=req.get("work_root")),
                          identity=identity_line(settings, "1_discussion.md", agent_id))
            if rules := (shared_blocks or {}).get("common_rules"):
                guides["common_rules"] = rules
            wrap_session_rules(guides, tuple(guides))
            lines = list(guides.values())
            if assigned_title(state, req):
                lines.append(CHAT_TITLE_RULE)
        else:
            lines = chat_header_lines(state, req, inputs, session_plan, structure_block=structure_block,
                                      desk_memory=desk_memory, shared_blocks=shared_blocks)
        lines.extend(hub_history_lines(state, room, inputs["excluded"] | inputs["user_ids"]))
        lines.extend(inputs["quotes"])
        if staged:
            guide = discussion_stage_guide(stage, settings)
            lines.append(render_prompt("1_discussion.md", "stage", guide=guide))
            lines.extend(self._discussion_stage_inputs(state, run, stage, agent_id))
        if followup and root and root.get("attachments"):
            names = ", ".join(item["name"] for item in root["attachments"])
            lines.append(f"최초 지시의 첨부 {len(root['attachments'])}개: {names}")
        lines.extend(request_lines(state, req, inputs))
        return "\n".join(lines)
