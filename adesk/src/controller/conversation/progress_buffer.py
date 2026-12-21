# -*- coding: utf-8 -*-
from __future__ import annotations

from ...conversation import request_states
from copy import deepcopy

from ...conversation.basics import all_messages, all_requests, all_runs, messages_list
from ...identity import canonical_ai
from ...storage import chat_record


def _progress_sender(request, event):
    if event["type"] == "TASK_NO_OUTPUT":
        return "ADesk"
    if not event.get("cli"):
        return request["agent_id"]
    _, mark, worker = request["agent_id"].partition("(")
    return canonical_ai(event["cli"]) + mark + worker


class ProgressBufferMixin:
    def append_progress(self, request, saved, event):
        no_output = event["type"] == "TASK_NO_OUTPUT"
        model = event.get("model") or saved.get("model") or request.get("model")
        effort = event.get("effort") or saved.get("effort") or request.get("effort")
        item_id, created_at = chat_record.new_stamp()
        item = dict(
            id=item_id,
            room_id=request["room_id"],
            run_id=request["run_id"],
            request_id=request["id"],
            sender=_progress_sender(request, event),
            text=event["text"],
            status="progress",
            **(dict(purpose="task_no_output", system_notice=True) if no_output
               else dict(model=model, effort=effort)),
            **(dict(delegation_item=event["item"]) if event.get("cli") and event.get("item") else {}),
            progress=True,
            created_at=created_at,
        )
        self.core.progress_buffer.setdefault(request["id"], []).append(deepcopy(item))
        return item

    def _merge_progress_items(self, items):
        groups = {}
        for item in items:
            key = item.get("sender") or "", item.get("delegation_item") or ""
            groups.setdefault(key, []).append(item)
        merged = []
        for group in groups.values():
            entry = deepcopy(group[0])
            entry["text"] = "\n".join(part["text"] for part in group)
            entry.update(id=group[-1]["id"], created_at=group[-1]["created_at"])
            entry["progress"] = True
            merged.append(entry)
        return merged

    def prepare_progress_commit(self, previous_state, candidate):
        prev_requests = {r["id"]: r.get("status") for r in all_requests(previous_state)}
        prev_runs = {r["id"]: r.get("status") for r in all_runs(previous_state)}
        cand_runs = {r["id"]: r.get("status") for r in all_runs(candidate)}
        existing_ids = candidate_ids = None
        settled = []
        for req in all_requests(candidate):
            req_id = req["id"]
            prev_status = prev_requests.get(req_id)
            new_status = req.get("status")
            run_id = req.get("run_id")
            run_ended = (prev_runs.get(run_id) == request_states.RUNNING
                         and cand_runs.get(run_id) != request_states.RUNNING)
            if prev_status == request_states.RUNNING and new_status != request_states.RUNNING:
                effective_status = new_status
            elif run_ended and new_status != request_states.RUNNING and req_id in self.core.progress_buffer:
                effective_status = (
                    new_status if new_status in request_states.CHAT_RESUMABLE
                    else cand_runs.get(run_id)
                )
            else:
                continue
            target_ids = [req_id]
            proc_req_id = req.get("process_request_id")
            if proc_req_id and proc_req_id not in target_ids:
                target_ids.append(proc_req_id)
            for tid in target_ids:
                if tid not in settled:
                    settled.append(tid)
            if effective_status not in ("failed", "cancelled", "interrupted"):
                continue
            items = [item for tid in target_ids for item in self.core.progress_buffer.get(tid, [])]
            if not items:
                continue
            if candidate_ids is None:
                existing_ids = {m["id"] for m in all_messages(previous_state)}
                candidate_ids = {m["id"] for m in all_messages(candidate)}
            merged = [m for m in self._merge_progress_items(items) if m["id"] not in candidate_ids]
            if not merged:
                continue
            messages = messages_list(candidate)
            idx = next(
                (i for i, m in enumerate(messages)
                 if m["id"] not in existing_ids and m.get("request_id") in target_ids and not m.get("progress")),
                None,
            )
            if idx is not None:
                messages[idx:idx] = merged
            else:
                messages.extend(merged)
            candidate_ids.update(m["id"] for m in merged)
        return settled

    def clear_progress_buffer(self):
        self.core.progress_buffer.clear()

    def clear_settled_progress(self, request_ids):
        for req_id in request_ids:
            self.core.progress_buffer.pop(req_id, None)

    def prune_progress_buffer(self, state):
        running_ids = {r["id"] for r in all_requests(state) if r.get("status") == request_states.RUNNING}
        for req_id in list(self.core.progress_buffer):
            if req_id not in running_ids:
                self.core.progress_buffer.pop(req_id, None)

    def room_live_progress(self, room_id):
        if not room_id:
            return []
        return [
            deepcopy(item)
            for items in self.core.progress_buffer.values()
            for item in items
            if item.get("room_id") == room_id
        ]
