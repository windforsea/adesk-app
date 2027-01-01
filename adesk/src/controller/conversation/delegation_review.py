from __future__ import annotations

from dataclasses import dataclass
import inspect
from pathlib import Path
import time

from ...conversation import request_states
from ...conversation.ai_messages import incoming_round
from ...conversation.basics import all_runs, find_run
from ...conversation.prompt_files import render_prompt
from ...storage.store_settings import setting_value
from ...task import delegation_states
from ...texts import server_text
from .. import state_edit
from .delegation_batch import _read_json_dict


@dataclass
class _ReviewItem:
    id: str
    executor: dict
    started_at: float
    last_event_at: float
    activity: tuple


def _review_prompt(items, now, last_review_at):
    rows, activity = [], []
    for item in sorted(items, key=lambda item: item.last_event_at):
        worker = " · ".join(str(item.executor[key]) for key in ("cli", "model") if item.executor.get(key))
        worker = worker.replace("|", r"\|")
        rows.append(f"| `{item.id}` | {worker} | {now - item.started_at:.1f}초 | {now - item.last_event_at:.1f}초 |")
        lines = [f"> {line}" for at, line in item.activity if at > last_review_at]
        activity.append(f"- `{item.id}`\n" + "\n".join(lines or ["> 활동 없음"]))
    return render_prompt("2_chat.md", "delegation_review", value_0="\n".join(rows), value_1="\n\n".join(activity))


class ChatDelegationReviewMixin:
    def has_stoppable_chat_delegations(self, room_id):
        slot = self.core.slot(self.core.root, create=False)
        return slot is not None and any(
            entry.get("room_id") == room_id and (
                delegation_states.is_entry_pending(entry) or delegation_states.is_entry_running(entry)
            ) for entry in slot.chat_delegations.values()
        )

    async def apply_chat_delegation_stops(self, request, message):
        targets = dict.fromkeys(m["value"] for m in message.get("markers", ()) if m["name"] == "위임중지")
        if not targets:
            return
        root, room_id = self.core.root, request["room_id"]
        slot = self.core.slot(root, create=False)
        applied = set()
        for target in targets:
            entry_id, _, item_id = target.partition("#")
            entry = slot.chat_delegations.get(entry_id) if slot is not None else None
            result = None
            if item_id and entry and entry.get("room_id") == room_id:
                result = await self._stop_chat_delegation_target(slot, entry, item_id, target)
            if result and result.get("ok"):
                applied.add(target)
                continue
            if result:
                notice = server_text(None, "chat_delegation_item_stop_failed",
                                     item=target, detail=str(result.get("error") or ""))
            else:
                notice = server_text(None, "chat_delegation_stop_missing", item=target)
            await self._record_chat_delegation_notice(
                dict(root=root, room_id=room_id, request_id=request["id"]), notice,
            )
        if applied:
            def record(candidate):
                reply = next((m for m in candidate["messages"] if m["id"] == message["id"]), None)
                if reply is None:
                    return state_edit.SKIP
                for marker in reply.get("markers", ()):
                    if marker["name"] == "위임중지" and marker["value"] in applied:
                        marker["applied"] = True

            await state_edit.edit_async(self.core, record, rooms=[room_id])

    async def _stop_chat_delegation_target(self, slot, entry, item_id, target):
        if delegation_states.is_entry_pending(entry):
            result = await self.stop_chat_delegations_for_request(
                entry["request_id"], target, root=slot.root, ai_stop=True,
            )
            if result and entry.get("status") == delegation_states.ENTRY_CANCELLED:
                await self._finalize_chat_delegation_entry(slot, entry, stopped=True)
            return result
        if not delegation_states.is_entry_running(entry):
            return None
        path = Path(entry["batch_path"])
        batch = _read_json_dict(path)
        item_ids = entry.get("item_ids", {})
        local_id = next((local for local, original in item_ids.items() if original == item_id), None) if item_ids else item_id
        if delegation_states.is_batch_running(batch) and any(
            item.get("id") == local_id for item in batch.get("items", ()) if delegation_states.is_item_running(item)
        ):
            entry.setdefault("ai_stop_items", set()).add(item_id)
            return await self.stop_batch_item(path, local_id)
        return None

    def start_chat_delegation_review(self, slot, entry):
        now = time.monotonic()
        rooms = slot.__dict__.setdefault("chat_delegation_reviews", {})
        rooms.setdefault(entry["room_id"], {"interval_at": now, "last_sent_at": float("-inf")})

    def finish_chat_delegation_review(self, slot, room_id):
        if not any(entry["room_id"] == room_id and delegation_states.is_entry_running(entry)
                   for entry in slot.chat_delegations.values()):
            slot.__dict__.get("chat_delegation_reviews", {}).pop(room_id, None)

    def _chat_delegation_review_pending(self, slot, room_id):
        return any(
            item.get("room_id") == room_id and (item.get("run_extra") or {}).get("delegation_review")
            for item in slot.chat_followups
        ) or any(
            run.get("room_id") == room_id and run.get("delegation_review") and run.get("status") in request_states.ACTIVE
            for run in all_runs(slot.state)
        )

    async def poll_chat_delegation_review(self, slot, entry, batch, watcher):
        if batch is None:
            return
        now = time.monotonic()
        previous = entry.get("review_items", {})
        items = {}
        for item in batch.get("items") or ():
            if not delegation_states.is_item_running(item) or item["class"] != delegation_states.ITEM_RUNNING:
                continue
            item_id, attempt = item["id"], item.get("attempt")
            old = previous.get(item_id)
            started_at = old.started_at if old else now
            last_event, activity = watcher.review_activity(item_id, attempt)
            original_id = entry.get("item_ids", {}).get(item_id, item_id)
            items[item_id] = _ReviewItem(
                f"{entry['id']}#{original_id}", item.get("executor") or {}, started_at,
                max(started_at, last_event) if last_event is not None else started_at, activity,
            )
        entry["review_items"] = items
        room_id = entry["room_id"]
        review = slot.chat_delegation_reviews[room_id]
        interval = setting_value(slot.state, "task_review_interval_seconds", 1800)
        if not interval or now - review["interval_at"] < interval:
            return

        by_profile = {}
        rounds_by_profile = {}
        for active in slot.chat_delegations.values():
            if active["room_id"] != room_id or not delegation_states.is_entry_running(active):
                continue
            snapshots = active.get("review_items")
            if snapshots is None:
                return
            request = active["request"]
            profile = (request.get("agent_id"), request.get("model"), request.get("effort"))
            if profile[0] and snapshots:
                by_profile.setdefault(profile, []).extend(snapshots.values())
                run_id = request.get("run_id")
                origin = (find_run(slot.state, run_id) or {"id": run_id, "room_id": room_id}) if run_id else None
                round_number = incoming_round(slot.state, origin) if origin else 0
                prev_round, _ = rounds_by_profile.get(profile, (-1, None))
                if round_number > prev_round:
                    rounds_by_profile[profile] = (round_number, run_id)
        if not by_profile:
            return

        review["interval_at"] = now
        if self._chat_delegation_review_pending(slot, room_id):
            return
        for (agent_id, model, effort), snapshots in by_profile.items():
            _, source_run_id = rounds_by_profile.get((agent_id, model, effort), (0, None))
            queued = self.enqueue_chat_followup(
                slot, room_id=room_id, agent_id=agent_id, model=model, effort=effort,
                text=_review_prompt(snapshots, now, review["last_sent_at"]),
                run_extra={"delegation_review": True},
                source_run_id=source_run_id,
            )
            if inspect.isawaitable(queued):
                await queued
        review["last_sent_at"] = now
