# -*- coding: utf-8 -*-
from __future__ import annotations

import inspect

from ...conversation.basics import find_request, find_run
from ...message_rules import is_final_reply
from ...texts import server_text
from ...conversation.prompt_files import read_section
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
    return f"{summary}\n\n{read_section('2_chat.md', 'background_terminated')}"


def _has_background_followup_skip_marker(candidate, run_id):
    if not run_id:
        return False
    for message in reversed(candidate.get("messages", [])):
        if (message.get("run_id") == run_id and is_final_reply(message)
                and not message.get("system_notice")):
            if message.get("delegation_requests"):
                return True
            markers = message.get("markers") or []
            return any(isinstance(m, dict) and m.get("name") == "위임" for m in markers)
    return False


class RunsBackgroundMixin:
    async def record_background_terminated(self, request, processes):
        await self._record_background_terminated(request, processes)

    async def _record_background_terminated(self, request, processes):
        if not processes:
            return
        found = {}

        def record(candidate):
            room = find_room(candidate, request["room_id"])
            if room is None or room.get("deleted_at") is not None:
                return state_edit.SKIP
            matched_req = found["request"] = find_request(candidate, request["id"])
            if any(m.get("request_id") == request["id"] and m.get("purpose") == "background_terminated"
                   for m in candidate["messages"]):
                return state_edit.SKIP
            candidate["messages"].append(chat_record.notice_message(
                request["room_id"], _format_background_terminated_text(processes), "background_terminated",
                run_id=matched_req["run_id"] if matched_req else request.get("run_id"),
                request_id=matched_req["id"] if matched_req else None,
            ))
            found["saved"] = True

        await state_edit.edit_async(self.core, record, rooms=[request["room_id"]])
        if not found.get("saved"):
            return
        candidate = self.core.state
        matched_req = found["request"]
        run_id = matched_req["run_id"] if matched_req else request.get("run_id")
        run = find_run(candidate, run_id)
        if (run is None or run.get("kind") != "mention"
                or run.get("stopped_by_user") or run.get("background_terminated_followup")):
            return
        if _has_background_followup_skip_marker(candidate, run_id):
            return
        agent_id = str(request.get("agent_id") or (matched_req or {}).get("agent_id") or "").strip()
        if not agent_id:
            return
        slot = self.core.slot(self.core.root, create=False) if hasattr(self.core, 'slot') else None
        enqueue_followup = getattr(self, "enqueue_chat_followup", None)
        if slot is None or not callable(enqueue_followup):
            return
        queued = enqueue_followup(
            slot,
            room_id=request["room_id"],
            agent_id=agent_id,
            model=request.get("model") or (matched_req or {}).get("model"),
            effort=request.get("effort") or (matched_req or {}).get("effort"),
            text=_format_background_terminated_followup_prompt(processes),
            run_extra={"background_terminated_followup": True},
            source_run_id=run_id,
        )
        if inspect.isawaitable(queued):
            await queued
