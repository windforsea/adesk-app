from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ...conversation.basics import find_message
from ...storage.store import normalize_project_root
from ...storage.store_settings import state_settings
from ...texts import server_text
from .. import state_edit

REQUEST_TTL = timedelta(days=1)
SOURCES = {"new": ("local",), "linked": ("worktree",), "remote": ("remote", "github")}
OPEN_PHASES = ("pending", "starting")


def _age(message):
    try:
        created = datetime.fromisoformat(str(message.get("created_at")).replace("Z", "+00:00"))
    except ValueError:
        return REQUEST_TTL
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - created


class ChatWorktreeRequestsMixin:
    def _worktree_text(self, key, **values):
        return server_text(state_settings(self.core.state), key, **values)

    def _request_root(self, payload):
        raw = payload.get("project_root") if isinstance(payload, dict) else None
        root = normalize_project_root(raw) if isinstance(raw, str) and raw else self.core.root
        slot = self.core.slot(root, create=False) if root else None
        if slot is None or not isinstance(slot.state, dict) or not slot.state:
            raise ValueError(self._worktree_text("worktree_request_missing"))
        return root, slot.state

    def _worktree_message(self, state, payload):
        message = find_message(state, payload.get("message_id")) if isinstance(payload, dict) else None
        if (message is None or message.get("deleted_at") or message.get("room_id") != payload.get("room_id")
                or not isinstance(message.get("worktree_request"), dict)):
            raise ValueError(self._worktree_text("worktree_request_missing"))
        return message

    def _worktree_expired(self, state, message):
        if _age(message) >= REQUEST_TTL:
            return True
        return any(other.get("room_id") == message["room_id"] and other["id"] != message["id"]
                   and other.get("created_at", "") > message.get("created_at", "")
                   and (other.get("worktree_request") or {}).get("phase") in OPEN_PHASES
                   for other in state.get("messages", []))

    async def _set_worktree_request(self, root, room_id, message_id, **fields):
        def change(candidate):
            request = (find_message(candidate, message_id) or {}).get("worktree_request")
            if not isinstance(request, dict):
                return state_edit.SKIP
            request.update(fields)
            for key in [key for key, value in fields.items() if value is None]:
                request.pop(key, None)
            return None

        with self.core.project_context(root):
            await state_edit.edit_async(self.core, change, rooms=[room_id])

    def worktree_request_cancel(self, payload):
        return self.core.call(self._cancel_worktree_request(payload))

    async def _cancel_worktree_request(self, payload):
        self.core.assert_ready()
        root, state = self._request_root(payload)
        message = self._worktree_message(state, payload)
        request = message["worktree_request"]
        if request["phase"] != "pending":
            return dict(ok=True, status=request["phase"], request=dict(request))
        await self._set_worktree_request(root, message["room_id"], message["id"], phase="cancelled")
        return dict(ok=True, status="cancelled")

    def worktree_request_start(self, payload):
        return self.core.call(self._start_worktree_request(payload), timeout=self.parts.worktrees.call_timeout)

    async def _start_worktree_request(self, payload):
        self.core.assert_ready()
        root, state = self._request_root(payload)
        message = self._worktree_message(state, payload)
        request = dict(message["worktree_request"])
        room_id = message["room_id"]
        if request["phase"] in ("opened", "started", "failed"):
            return dict(ok=True, status=request["phase"], request=request)
        if request["phase"] == "starting":
            raise RuntimeError(self._worktree_text("worktree_create_running"))
        if request["phase"] != "pending":
            raise ValueError(self._worktree_text("worktree_request_closed"))
        if self._worktree_expired(state, message):
            await self._set_worktree_request(root, room_id, message["id"], phase="expired")
            return dict(ok=True, status="expired")
        create = payload.get("create") if isinstance(payload.get("create"), dict) else {}
        source = create.get("source") if isinstance(create.get("source"), dict) else {}
        if source.get("kind") not in SOURCES[request["kind"]]:
            raise ValueError(self._worktree_text("worktree_request_kind"))
        start_ai = payload.get("start_ai") is True and bool(request["task"])
        chosen = create.get("action_id")
        saved = dict(action_id=chosen) if self.parts.worktrees.valid_action_id(chosen) else {}
        await self._set_worktree_request(root, room_id, message["id"], phase="starting", **saved)
        try:
            created = await self.parts.worktrees.create(dict(
                create, action_id=(chosen or request.get("action_id")
                                   or self.parts.worktrees.request_action_id(request["id"])),
                project_root=root,
                title=create.get("title") or (request["task"] or message.get("text") or "").strip()[:80]))
        except BaseException:
            await self._set_worktree_request(root, room_id, message["id"], phase="pending")
            raise
        if created.get("status") != "opened":
            await self._set_worktree_request(root, room_id, message["id"], phase="pending")
            return created
        link = created["link"]
        target = dict(project_root=created["project_root"], room_id=created["room_id"], link_id=link["id"],
                      branch=link["branch"], commit=created.get("commit") or link["source"].get("commit"))
        if not start_ai:
            await self._set_worktree_request(root, room_id, message["id"], phase="opened", target=target)
            return dict(created, request_phase="opened")
        text = self._worktree_text("worktree_request_message", task=request["task"], branch=link["branch"],
                                   target=link["target_branch"], commit=(target["commit"] or "")[:12])
        try:
            sent = await self.send_message_async(dict(
                room_id=created["room_id"], text=text, target=payload.get("target") or message.get("sender"),
                client_message_id=f"worktree-{request['id']}"))
        except Exception as err:
            await self._set_worktree_request(root, room_id, message["id"], phase="failed", target=target,
                                             error=str(err))
            return dict(created, request_phase="failed", error=str(err))
        await self._set_worktree_request(root, room_id, message["id"], phase="started", target=target)
        return dict(created, request_phase="started", run_id=sent.get("run_id"), message_id=sent.get("message_id"))
