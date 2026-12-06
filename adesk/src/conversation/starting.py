# -*- coding: utf-8 -*-
from __future__ import annotations

from . import request_states
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, Optional

from ..storage import chat_record
from ..project.computer_project import is_computer_project
from ..project.room_recipient import usable_agents
from ..project.rooms_state import find_room
from ..identity import CLI_NAMES, canonical_ai
from ..message_rules import is_human_message
from ..executor.model_bench import select_title_candidate
from ..storage.store_settings import (
    SETTINGS_DEFAULTS, bump_revision, get_settings, normalize_computer_start_folder, setting_value,
)
from .basics import now_iso, new_uuid
from .mentions import resolve_mentions, agent_profiles
from ..storage.chat_record import deliveries
from .delivery import bind_request, refresh_followup
from .routing import new_run, route_targets
from ..executor import model_bench
from ..texts import CATALOGS, server_text

DEFAULT_ROOM_TITLES = frozenset(catalog["project_new_room"] for catalog in CATALOGS.values()
                                if "project_new_room" in catalog)


def _validated_quotes(state: Dict[str, Any], payload: Dict[str, Any]):
    if "quoted_message_ids" not in payload:
        return None, None
    quoted = payload["quoted_message_ids"]
    if (not isinstance(quoted, list) or any(not isinstance(mid, str) or not mid for mid in quoted)
            or len(set(quoted)) != len(quoted)):
        raise ValueError(server_text(None, "chat_quote_ids_invalid"))
    if "quoted_messages" in payload:
        copies = payload["quoted_messages"]
        if (not isinstance(copies, list)
                or any(not isinstance(item, dict) or not isinstance(item.get("id"), str) for item in copies)):
            raise ValueError(server_text(None, "chat_quote_ids_invalid"))
        by_id = {item["id"]: item for item in copies}
        if len(by_id) != len(copies) or any(mid not in by_id for mid in quoted):
            raise ValueError(server_text(None, "chat_quote_ids_invalid"))
        return list(quoted), [deepcopy(by_id[mid]) for mid in quoted]
    live_ids = {m["id"] for m in state.get("messages", []) if not m.get("deleted_at")}
    if any(mid not in live_ids for mid in quoted):
        raise ValueError(server_text(None, "chat_quote_ids_invalid"))
    return list(quoted), None


def assigned_title(state, request):
    owner = next((m for m in state.get("messages", [])
                  if m.get("room_id") == request.get("room_id") and is_human_message(m)
                  and (m.get("title_assignment") or {}).get("run_id") == request.get("run_id")), {})
    assignment = owner.get("title_assignment")
    if (not assignment or owner.get("deleted_at") is not None
            or request.get("kind") not in ("mention", "discussion")
            or (request.get("stage") != 1 if request.get("kind") == "discussion" else request.get("turn") != 1)
            or any(assignment.get(key) != request.get(request_key) for key, request_key in (
                ("run_id", "run_id"), ("request_id", "id"), ("agent_id", "agent_id"),
                ("model", "model"), ("effort", "effort")))):
        return None
    return assignment


def _assign_title(state, room, message, calls):
    active = {run.get("id") for run in state.get("runs", []) if run.get("status") in request_states.ACTIVE}
    if (room.get("hub") or room.get("title") not in DEFAULT_ROOM_TITLES or not calls
            or any(m.get("room_id") == room["id"] and (m.get("title_assignment") or {}).get("run_id") in active
                   for m in state.get("messages", []))):
        return
    candidates = [dict(agent_id=agent, run_id=run["id"],
                       cli=CLI_NAMES[canonical_ai(agent)],
                       **run["agent_profiles"][agent]) for run, agent in calls]
    data = Path(__file__).resolve().parents[2] / "data"
    try:
        selected = select_title_candidate(model_bench.load_bench(data / "model_bench.json", tolerate_invalid_index=True),
                                          model_bench.load_cli_map(data / "model_cli_map.json"), candidates)
    except (OSError, ValueError):
        selected = dict(candidates[0], index=None)
    message["title_assignment"] = {key: selected[key] for key in ("agent_id", "model", "effort", "index", "run_id")}
    message["title_assignment"]["request_id"] = None


class StartingMixin:
    def __init__(self, data_dir=None):
        self._data_dir = data_dir

    def start(self, state: Dict[str, Any], payload: Dict[str, Any], *, record_only=False,
              profile_overrides=None) -> Optional[Dict[str, Any]]:
        room_id = payload.get("room_id")
        room_obj = find_room(state, room_id)
        if not room_id or room_obj is None or room_obj.get("deleted_at") is not None:
            raise ValueError(server_text(None, "project_room_id_invalid"))

        raw_text = payload.get("text")
        if raw_text is None or not isinstance(raw_text, str) or not raw_text.strip():
            raise ValueError(server_text(None, "chat_text_required"))
        text = raw_text

        if payload.get("mode") not in (None, "mention"):
            raise ValueError(server_text(None, "chat_mode_invalid", mode=payload.get("mode")))
        if payload.get("participants") is not None or payload.get("max_turns") is not None:
            raise ValueError(server_text(None, "chat_participants_unsupported"))

        client_message_id = payload.get("client_message_id")
        if client_message_id is not None and (not isinstance(client_message_id, str) or not client_message_id.strip()):
            raise ValueError(server_text(None, "chat_client_message_id_invalid"))
        target = payload.get("target")
        if "target" in payload and (not isinstance(target, str) or not target):
            raise ValueError(server_text(None, "chat_target_invalid"))
        worker = setting_value(state, "worker", "사용자")
        candidates = [a["identity"] for a in usable_agents(setting_value(state, "agents", []))]
        mentioned = [] if record_only else resolve_mentions(text, worker, candidates)
        if target is not None:
            if target not in candidates:
                raise ValueError(server_text(None, "project_recipient_unavailable"))
            mentioned = [target] if not record_only else []
        elif not record_only and not mentioned and not room_obj.get("hub"):
            raise ValueError(server_text(None, "chat_recipient_required"))
        input_payload = {key: deepcopy(payload.get(key)) for key in
                         ("mode", "agent_profiles")}
        if "card" in payload:
            input_payload["card"] = payload["card"]
        if "plan_reference" in payload:
            if not isinstance(payload["plan_reference"], dict):
                raise ValueError(server_text(None, "chat_plan_reference_invalid"))
            input_payload["plan_reference"] = deepcopy(payload["plan_reference"])
        quoted_ids, quoted_messages = _validated_quotes(state, payload)
        if quoted_ids is not None:
            input_payload["quoted_message_ids"] = quoted_ids
        if quoted_messages is not None:
            input_payload["quoted_messages"] = quoted_messages

        if client_message_id:
            existing_msg = next((m for m in state.get("messages", []) if m.get("client_message_id") == client_message_id), None)
            existing_run = next((r for r in state.get("runs", []) if r.get("client_message_id") == client_message_id), None)

            if existing_msg or existing_run:
                ex_room = (existing_msg.get("room_id") if existing_msg else None) or (existing_run.get("room_id") if existing_run else None)
                if ex_room and ex_room != room_id:
                    raise ValueError(server_text(None, "chat_client_message_id_other_room",
                                                 message_id=client_message_id, room_id=ex_room))

                ex_text = (existing_msg.get("text") if existing_msg else None) or (existing_run.get("root_text") if existing_run else None)
                if ex_text and ex_text != text:
                    raise ValueError(server_text(None, "chat_client_message_id_other_text", message_id=client_message_id))
                if existing_msg and existing_msg.get("input_payload", {}).get("plan_reference") != input_payload.get("plan_reference"):
                    raise ValueError(server_text(None, "chat_retry_plan_reference_conflict"))
                previous_payload = {key: value for key, value in (existing_msg or {}).get("input_payload", {}).items()
                                    if key not in ("tag", "corrects_message_id", "quoted_messages")}
                current_payload = {key: value for key, value in input_payload.items()
                                   if key != "quoted_messages"}
                if existing_msg and "input_payload" in existing_msg and (
                        previous_payload != current_payload or existing_msg.get("target") != target):
                    raise ValueError(server_text(None, "chat_retry_settings_conflict"))

                target_run = existing_run
                if not target_run and existing_msg:
                    target_run = next((r for r in state.get("runs", []) if r.get("id") == existing_msg.get("run_id")), None)
                if target_run:
                    return target_run
                return None

        overrides = payload.get("agent_profiles")
        if overrides is not None and (not isinstance(overrides, dict) or (overrides and
                (target is None or set(overrides) != {target} or target not in candidates))):
            raise ValueError(server_text(None, "chat_profile_scope"))

        profiles = agent_profiles(state, {**(profile_overrides or {}), **(overrides or {})}) if mentioned or overrides else None
        routes, fresh = ([], []) if record_only else route_targets(
            state, room_id, mentioned, profiles)
        message_id, now = chat_record.new_stamp()
        new_runs = [new_run(room_obj, text, [agent], deepcopy(profiles), target, now, client_message_id)
                    for agent in fresh]
        run = new_runs[0] if new_runs else None
        for created in new_runs:
            routes.append(dict(agent_id=created["participants"][0], run_id=created["id"],
                               request_id=None, kind="new", status="queued", reason="", delivery_id=None))
        human_msg = {
            "id": message_id,
            "room_id": room_id,
            "run_id": run["id"] if run else routes[0]["run_id"] if routes else None,
            "request_id": None,
            "sender": worker,
            "text": text,
            "created_at": now,
            "status": "completed",
            "input_payload": input_payload,
            "deliveries": routes,
        }
        if target is not None:
            human_msg["target"] = target
        if client_message_id:
            human_msg["client_message_id"] = client_message_id

        _assign_title(state, room_obj, human_msg, [(created, created["participants"][0]) for created in new_runs])
        state.setdefault("messages", []).append(human_msg)
        state.setdefault("runs", []).extend(new_runs)
        for linked in state.get("runs", []):
            if any(d["run_id"] == linked["id"] and d["kind"] != "new" for d in routes):
                refresh_followup(state, linked)
                linked["updated_at"] = now
        bump_revision(state)
        return run or next((r for r in state.get("runs", []) if routes and r["id"] == routes[0]["run_id"]), None)
    def start_discussion(self, state: Dict[str, Any], payload: Dict[str, Any]) -> Dict[str, Any]:
        room_id = payload.get("room_id")
        room_obj = find_room(state, room_id)
        if not room_id or room_obj is None or room_obj.get("deleted_at") is not None:
            raise ValueError(server_text(None, "project_room_id_invalid"))

        raw_text = payload.get("text")
        if raw_text is None or not isinstance(raw_text, str) or not raw_text.strip():
            raise ValueError(server_text(None, "chat_discussion_topic_invalid"))
        text = raw_text

        quoted_ids, quoted_messages = _validated_quotes(state, payload)
        discussion_input_payload: Dict[str, Any] = {}
        if quoted_ids is not None:
            discussion_input_payload["quoted_message_ids"] = quoted_ids
        if quoted_messages is not None:
            discussion_input_payload["quoted_messages"] = quoted_messages

        client_message_id = payload.get("client_message_id")
        if client_message_id is not None and (not isinstance(client_message_id, str) or not client_message_id.strip()):
            raise ValueError(server_text(None, "chat_client_message_id_invalid"))
        if client_message_id:
            existing_msg = next((m for m in state.get("messages", []) if m.get("client_message_id") == client_message_id), None)
            existing_run = next((r for r in state.get("runs", []) if r.get("client_message_id") == client_message_id), None)
            if existing_msg or existing_run:
                target_run = existing_run
                if not target_run and existing_msg:
                    target_run = next((r for r in state.get("runs", []) if r.get("id") == existing_msg.get("run_id")), None)
                if target_run:
                    prev_quoted = (existing_msg or {}).get("input_payload", {}).get("quoted_message_ids")
                    if (target_run.get("kind") != "discussion" or target_run.get("room_id") != room_id
                            or target_run.get("root_text") != text
                            or target_run.get("participants") != payload.get("participants")
                            or target_run.get("profile_overrides", {}) != (payload.get("agent_profiles") or {})
                            or target_run.get("synthesizer") != (payload.get("synthesizer") or (payload.get("participants") or [None])[0])
                            or (existing_msg is not None and prev_quoted != quoted_ids)):
                        raise ValueError(server_text(None, "chat_discussion_retry_conflict"))
                    return target_run
                raise ValueError(server_text(None, "chat_discussion_id_used"))

        participants = list(payload.get("participants", []))
        if len(participants) < 2:
            raise ValueError(server_text(None, "chat_discussion_too_few", count=len(participants)))
        if len(set(participants)) != len(participants):
            raise ValueError(server_text(None, "chat_discussion_participants"))

        usable = {a["identity"] for a in usable_agents(setting_value(state, "agents", []))}
        for p in participants:
            if p not in usable:
                raise ValueError(server_text(None, "chat_discussion_ai_unavailable", identity=p))

        overrides = payload.get("agent_profiles", {})
        if not isinstance(overrides, dict) or set(overrides) - set(participants):
            raise ValueError(server_text(None, "chat_discussion_profile_scope"))
        profiles = agent_profiles(state, overrides)
        synthesizer = payload.get("synthesizer") or participants[0]
        if synthesizer not in participants:
            raise ValueError(server_text(None, "chat_discussion_synthesizer_invalid", identity=synthesizer))
        n_participants = len(participants)
        max_turns = 3 * n_participants + 1
        worker = setting_value(state, "worker", "사용자")
        message_id, now = chat_record.new_stamp()
        run_id = new_uuid()

        human_msg = {
            "id": message_id,
            "room_id": room_id,
            "run_id": run_id,
            "request_id": None,
            "sender": worker,
            "text": text,
            "created_at": now,
            "status": "completed",
        }
        if discussion_input_payload:
            human_msg["input_payload"] = discussion_input_payload
        if client_message_id:
            human_msg["client_message_id"] = client_message_id

        run = {
            "id": run_id,
            "room_id": room_id,
            "participants": participants,
            "mode": "discussion",
            "kind": "discussion",
            "stage_index": 1,
            "participant_index": 0,
            "agent_profiles": {p: profiles[p] for p in participants},
            "profile_overrides": deepcopy(overrides),
            "synthesizer": synthesizer,
            "max_turns": max_turns,
            "turn": 0,
            "root_text": text,
            "followup": None,
            "error": None,
            "created_at": now,
            "updated_at": now,
        }
        request_states.transition_run(run, request_states.QUEUED)
        if client_message_id:
            run["client_message_id"] = client_message_id

        _assign_title(state, room_obj, human_msg, [(run, agent) for agent in participants])
        state.setdefault("messages", []).append(human_msg)
        state.setdefault("runs", []).append(run)
        bump_revision(state)
        return run

    def next_request(self, state: Dict[str, Any], run_id: str) -> Optional[Dict[str, Any]]:
        run = next((r for r in state.get("runs", []) if r.get("id") == run_id), None)
        if not run:
            return None
        room = find_room(state, run.get("room_id"))
        if room is not None and room.get("deleted_at") is not None:
            raise ValueError(server_text(None, "chat_run_room_deleted", room_id=run.get("room_id")))

        if run.get("status") in request_states.CHAT_TERMINAL:
            return None

        max_turns = run.get("max_turns", 1)
        completed_turns = run.get("turn", 0)
        if completed_turns >= max_turns:
            request_states.transition_run(run, request_states.COMPLETED)
            run["updated_at"] = now_iso()
            bump_revision(state)
            return None

        for req in state.get("requests", []):
            if req.get("run_id") == run_id and req.get("status") in request_states.ACTIVE:
                bind_request(state, req)
                return req

        next_turn = completed_turns + 1
        if next_turn > max_turns:
            request_states.transition_run(run, request_states.COMPLETED)
            run["updated_at"] = now_iso()
            bump_revision(state)
            return None

        participants = run.get("participants", [])
        if not participants:
            return None

        kind = run["kind"]
        is_discussion = kind == "discussion"

        scheduled_turn = next_turn - run.get("live_turns", 0)
        if is_discussion:
            n_part = len(participants)
            stage_index = ((scheduled_turn - 1) // n_part) + 1
            part_idx = (scheduled_turn - 1) % n_part
            agent_id = participants[part_idx]
            if stage_index >= 4:
                stage_index = 4
                agent_id = run["synthesizer"]
                part_idx = participants.index(agent_id)
            profile = run.get("agent_profiles", {}).get(agent_id, {})
            model = profile.get("model")
            effort = profile.get("effort")
            run["stage_index"] = stage_index
            run["participant_index"] = part_idx
        else:
            agent_id = participants[(scheduled_turn - 1) % len(participants)]
            profile = run.get("agent_profiles", {}).get(agent_id, {})
            model = profile.get("model")
            effort = profile.get("effort")
            stage_index = 1

        if not model or not effort:
            agents = setting_value(state, "agents", [])
            agent_info = next(
                (a for a in agents if a.get("identity") == agent_id or a.get("name") == agent_id),
                {},
            )
            model = model or agent_info.get("model")
            effort = effort or agent_info.get("effort")

        now = now_iso()
        req = {
            "id": new_uuid(),
            "run_id": run_id,
            "room_id": run.get("room_id"),
            "agent_id": agent_id,
            "turn": next_turn,
            "model": model,
            "effort": effort,
            "stage": stage_index if is_discussion else None,
            "kind": kind,
            "pid": None,
            "created_at": now,
            "error": None,
        }

        request_states.transition_request(req, request_states.QUEUED)
        settings = get_settings(state)
        hub = (room or {}).get("hub")
        if hub:
            req["work_root"] = hub["worktree"]
        elif self._data_dir is not None and is_computer_project(settings.get("project_root", ""), self._data_dir):
            req["work_root"] = normalize_computer_start_folder(
                settings.get("computer_start_folder", SETTINGS_DEFAULTS["computer_start_folder"]), check_exists=False)
        state.setdefault("requests", []).append(req)
        bind_request(state, req)
        for message in state.get("messages", []):
            assignment = message.get("title_assignment")
            if (assignment and assignment["request_id"] is None
                    and assignment["run_id"] == run_id and assignment["agent_id"] == agent_id
                    and (stage_index == 1 if is_discussion else next_turn == 1)
                    and not run.get("stopped_by_user")
                    and not any(q.get("run_id") == run_id and q.get("status") in request_states.CHAT_RESUMABLE
                                for q in state.get("requests", []))):
                assignment["request_id"] = req["id"]
        request_states.transition_run(run, request_states.RUNNING)
        run["updated_at"] = now
        bump_revision(state)
        return req

    def update_delivery(self, state, message_id, delivery, *, agent_id=None):
        message = next((m for m in state["messages"] if m["id"] == message_id), None)
        items = deliveries(message, agent_id=agent_id) if message else []
        if len(items) > 1 and delivery.get("request_id"):
            request = next(r for r in state["requests"] if r["id"] == delivery["request_id"])
            items = deliveries(message, agent_id=request["agent_id"])
        if len(items) != 1:
            raise ValueError(server_text(None, "chat_delivery_target_missing"))
        item = items[0]
        delivery = dict(item, **delivery)
        if delivery.get("status") not in ("same_turn", "next_turn", "queued"):
            raise ValueError(server_text(None, "chat_delivery_status_invalid"))
        if delivery["status"] != "queued" and not delivery.get("delivery_id"):
            raise ValueError(server_text(None, "chat_delivery_id_required"))
        if item.get("status") == "same_turn" and delivery["status"] == "next_turn":
            delivery.pop("reply_request_id", None)
            item.pop("reply_request_id", None)
        item.update(deepcopy(delivery))
        run = next(r for r in state["runs"] if r["id"] == item.get("run_id", message["run_id"]))
        refresh_followup(state, run)
        run["updated_at"] = now_iso()
        bump_revision(state)
