# -*- coding: utf-8 -*-
from __future__ import annotations

from ...conversation import request_states
from ...texts import server_text
import threading
import time
from copy import deepcopy

from ...conversation.basics import all_messages, all_requests, set_messages
from ...conversation.desk_memory import expire_memory_entries, memory_path
from ...storage import runtime_retention
from ...storage.store import normalize_project_root, store_records
from ...storage.store_settings import get_settings, setting_value, state_revision

PROJECT_CLEANUP_INTERVAL = 24 * 60 * 60


def _cleanup_project_files(root, state, days, removed, attachment_root, memory_settings=None, usage=None):
    from . import projects

    if memory_settings is not None:
        memory_dir = memory_path(*memory_settings)
        if memory_dir:
            expire_memory_entries(memory_dir, root)
    attachments = projects.AttachmentStore(attachment_root, usage)
    removed_request_ids = {rid for request_ids in removed.values() for rid in request_ids}
    if removed_request_ids:
        runtime_retention.cleanup_request_runtime(root, removed_request_ids, state)
    for room_id in removed:
        attachments.delete_room(room_id)
    runtime_retention.cleanup_runtime(root, state, retention_days=days)
    retained = {r["id"] for r in state.get("rooms", []) if r.get("deleted_at")}
    set_messages(state, [m for m in all_messages(state) if m.get("room_id") not in retained])
    attachments.cleanup_sent_originals(state, retention_days=days)


class ProjectsCleanupMixin:
    def _start_cleanup(self, key, work, failure):
        def cleanup():
            try:
                work()
            except Exception as err:
                store_records(self.core.store).error("project_cleanup_failed", f"{failure}: {err}", project_root=key)
            finally:
                with self.core.runtime_cleanup_lock:
                    self.core.runtime_cleanup_threads.pop(key, None)

        thread = threading.Thread(target=cleanup, daemon=True, name="project-runtime-cleanup")
        with self.core.runtime_cleanup_lock:
            self.core.runtime_cleanup_threads[key] = thread
        try:
            thread.start()
        except RuntimeError as err:
            with self.core.runtime_cleanup_lock:
                self.core.runtime_cleanup_threads.pop(key, None)
            store_records(self.core.store).error("project_cleanup_start_failed",
                server_text(None, "project_cleanup_start_failed", detail=err), project_root=key)

    def cleanup_expired_runtime(self, target_root, state):
        if not target_root:
            return
        key = normalize_project_root(target_root)
        with self.core.runtime_cleanup_lock:
            if key in self.core.runtime_cleanup_threads:
                return
        days = setting_value(state, "runtime_retention_days", 14)
        if type(days) is not int or days < 0:
            days = 14
        cleanup_state = runtime_retention.cleanup_state_view(state)
        self._start_cleanup(key, lambda: runtime_retention.cleanup_runtime(
            target_root, cleanup_state, retention_days=days), server_text(None, "project_runtime_cleanup_failed"))

    async def cleanup_project_runtime(self, target_root, state, *, clock=time):
        if not target_root or not isinstance(state, dict):
            return
        key = normalize_project_root(target_root)
        with self.core.runtime_cleanup_lock:
            if key in self.core.runtime_cleanup_threads:
                return
            started = self.runtime_cleanup_started
            if key in started and clock.monotonic() - started[key] < PROJECT_CLEANUP_INTERVAL:
                return
        removed = {}
        if any(r.get("deleted_at") for r in state.get("rooms", [])):
            async with self.core.project_save_lock(target_root):
                previous = self.core.state
                revision = state_revision(state)
                self.core.state = deepcopy(state)
                try:
                    removed = await self.parts.rooms.cleanup_deleted_rooms()
                except Exception as err:
                    store_records(self.core.store).error("project_deleted_room_cleanup_failed",
                        server_text(None, "project_deleted_room_cleanup_failed", detail=err), project_root=target_root)
                    return
                finally:
                    state.update(deepcopy(self.core.state))
                    if state_revision(previous, None) == revision:
                        previous.update(deepcopy(state))
                    self.core.state = previous
        current_settings = get_settings(getattr(self.core, 'state', None))
        days = current_settings.get("runtime_retention_days", setting_value(state, "runtime_retention_days", 14))
        if type(days) is not int or days < 0:
            days = 14
        retained = {r["id"] for r in state.get("rooms", []) if r.get("deleted_at")}
        cleanup_state = deepcopy(state)
        for request in all_requests(cleanup_state):
            if request.get("room_id") in retained:
                request["status"] = request_states.RUNNING
        attachment_root = self.core.store.state_path(target_root).parent
        memory_settings = None
        if not self.memory_expiration_started and current_settings.get("desk_memory") is True:
            memory_settings = (self.core.store.data_dir, current_settings.copy())
            self.memory_expiration_started = True
        started[key] = clock.monotonic()
        self._start_cleanup(key, lambda: _cleanup_project_files(
            target_root, cleanup_state, days, removed, attachment_root, memory_settings,
            getattr(self.core.store, "attachment_usage", None)), server_text(None, "project_cleanup_failed"))
