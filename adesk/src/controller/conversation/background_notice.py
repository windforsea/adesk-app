# -*- coding: utf-8 -*-
from __future__ import annotations


from ...texts import server_text
from ...project.rooms_state import find_room
from ...storage import chat_record
from .. import state_edit


def _summarize_process_command(command):
    text = " ".join(str(command or "").split())
    return text[:79] + "…" if len(text) > 80 else text


def _format_background_terminated_text(processes, settings=None):
    count = len(processes)
    shown = []
    for proc in processes[:5]:
        name = " ".join(str((proc or {}).get("name") or "").split()) or "unknown"
        cmd = _summarize_process_command((proc or {}).get("command") or name)
        shown.append(f"{name} ({cmd})")
    summary = ", ".join(shown)
    if count > 5:
        summary += server_text(settings, "background_more", remaining=count - 5)
    return server_text(settings, "background_terminated", count=count, summary=summary)


def _format_background_terminated_followup_prompt(processes):
    summary = _format_background_terminated_text(processes, {"ui_language": "ko"})
    return f"{summary}\n\n결과 확인에 필요한 명령이면 다시 실행해 확인하고, 필요 없으면 한 줄로 답하세요."


def _has_background_followup_skip_marker(candidate, request_id):
    if not request_id:
        return False
    for message in reversed(candidate.get("messages", [])):
        if (message.get("request_id") == request_id
                and not message.get("progress")
                and not message.get("system_notice")
                and message.get("status") == "completed"):
            if message.get("delegation_requests"):
                return True
            markers = message.get("markers") or []
            return any(isinstance(m, dict) and m.get("name") == "위임" for m in markers)
    return False


class RunsBackgroundMixin:
    def record_background_terminated(self, request, processes):
        self._record_background_terminated(request, processes)

    def _record_background_terminated(self, request, processes):
        if not processes:
            return
        found = {}

        def record(candidate):
            room = find_room(candidate, request["room_id"])
            if room is None or room.get("deleted_at") is not None:
                return state_edit.SKIP
            matched_req = found["request"] = next((r for r in candidate["requests"] if r.get("id") == request["id"]),
                                                  None)
            if any(m.get("request_id") == request["id"] and m.get("purpose") == "background_terminated"
                   for m in candidate["messages"]):
                return state_edit.SKIP
            message_id, created_at = chat_record.new_stamp()
            candidate["messages"].append(dict(
                id=message_id,
                room_id=request["room_id"],
                run_id=matched_req["run_id"] if matched_req else request.get("run_id"),
                request_id=matched_req["id"] if matched_req else None,
                sender="ADesk",
                text=_format_background_terminated_text(processes),
                status="completed",
                created_at=created_at,
                purpose="background_terminated",
                system_notice=True,
            ))
            found["saved"] = True

        state_edit.edit(self.core, record, rooms=[request["room_id"]])
        if not found.get("saved"):
            return
        candidate = self.core.state
        matched_req = found["request"]
        run_id = matched_req["run_id"] if matched_req else request.get("run_id")
        run = next((r for r in candidate.get("runs", []) if r.get("id") == run_id), None)
        if (run is None or run.get("kind") != "mention"
                or run.get("background_terminated_followup")):
            return
        if _has_background_followup_skip_marker(candidate, request.get("id")):
            return
        agent_id = str(request.get("agent_id") or (matched_req or {}).get("agent_id") or "").strip()
        if not agent_id:
            return
        slot = self.core.slot(self.core.root, create=False) if hasattr(self.core, 'slot') else None
        enqueue_followup = getattr(self, "enqueue_chat_followup", None)
        if slot is None or not callable(enqueue_followup):
            return
        enqueue_followup(
            slot,
            room_id=request["room_id"],
            agent_id=agent_id,
            model=request.get("model") or (matched_req or {}).get("model"),
            effort=request.get("effort") or (matched_req or {}).get("effort"),
            text=_format_background_terminated_followup_prompt(processes),
            run_extra={"background_terminated_followup": True},
        )
