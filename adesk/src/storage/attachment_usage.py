from pathlib import Path
from threading import RLock

from .runtime_paths import attachment_dir
from ..conversation import request_states
from ..conversation.basics import all_messages, all_requests, all_runs


def active_references(state):
    runs = {r["id"] for r in all_runs(state) if r.get("status") in request_states.ACTIVE
            or r.get("live_input_active")}
    requests = set()
    for request in all_requests(state):
        owner = request.get("process_owner") or {}
        if (request.get("status") in request_states.ACTIVE
                or owner.get("cleanup_status") in request_states.UNREAPED_PROCESS_STATUSES):
            requests.add(request["id"])
            runs.add(request["run_id"])
    return runs, requests


def local_quotes(message, project_dir):
    for quote in message.get("input_payload", {}).get("quoted_messages") or ():
        if not isinstance(quote, dict):
            continue
        root = quote.get("project_root")
        if root and (not isinstance(root, str) or Path(root) / "adk" / "chat" != project_dir):
            continue
        for item in quote.get("attachments") or ():
            if isinstance(item, dict) and isinstance(item.get("id"), str) and isinstance(quote.get("room_id"), str):
                yield quote["room_id"], item["id"]


def _uses(message, runs, requests):
    return (message.get("run_id") in runs or message.get("request_id") in requests
            or any(d.get("request_id") in requests or d.get("run_id") in runs
                   for d in message.get("deliveries", [])))


def protected_attachments(state, project_dir, references=None):
    runs, requests = active_references(state) if references is None else references
    protected = set()
    for message in all_messages(state):
        if _uses(message, runs, requests):
            protected.update((message["room_id"], item["id"]) for item in message.get("attachments", []))
            protected.update(local_quotes(message, project_dir))
    for request in all_requests(state):
        if request.get("run_id") in runs:
            protected.update(Path(item["path"]).parent for item in request.get("attachments", []) if item.get("path"))
    return protected


class AttachmentUsage:
    def __init__(self):
        self.lock = RLock()
        self.paths = {}
        self.deferred = {}

    def hold(self, project, run_id, items):
        with self.lock:
            self.paths.setdefault((project, run_id), set()).update(Path(item["path"]).parent for item in items)

    def busy(self, directory):
        return any(directory in paths for paths in self.paths.values())

    def release(self, project, run_id):
        with self.lock:
            for directory in self.paths.pop((project, run_id), ()):
                if directory in self.deferred and not self.busy(directory):
                    store, key = self.deferred.pop(directory)
                    store.retire_attachment(*key)


class AttachmentRetirement:
    def can_retire(self, room_id, attachment_id, protected):
        directory = attachment_dir(self.base, room_id, attachment_id)
        with self.usage.lock:
            return ((room_id, attachment_id) not in protected and directory not in protected
                    and not self.usage.busy(directory))

    def retire_deleted(self, state, *, protected=None, targets=None):
        if protected is None:
            protected = protected_attachments(state, self.project_dir)
        deleted = set()
        linked = set()
        for message in all_messages(state):
            keys = deleted if message.get("deleted_at") and not message.get("remote") else linked
            keys.update((message["room_id"], item["id"]) for item in message.get("attachments", []))
        for key in deleted - linked:
            if targets is not None and key not in targets:
                continue
            directory = attachment_dir(self.base, *key)
            with self.usage.lock:
                if key in protected or directory in protected:
                    continue
                if self.can_retire(*key, protected):
                    self.retire_attachment(*key)
                else:
                    self.usage.deferred[directory] = (self, key)
        return deleted

    def hold_run(self, run_id, items):
        self.usage.hold(self.project_dir, run_id, items)

    def finish_run(self, state, run_id):
        references = active_references(state)
        if run_id in references[0]:
            return
        self.usage.release(self.project_dir, run_id)
        targets = set()
        requests = {r["id"] for r in all_requests(state) if r.get("run_id") == run_id}
        for message in all_messages(state):
            if _uses(message, {run_id}, requests):
                if message.get("deleted_at"):
                    targets.update((message["room_id"], item["id"]) for item in message.get("attachments", []))
                targets.update(local_quotes(message, self.project_dir))
        if targets:
            protected = protected_attachments(state, self.project_dir, references)
            self.retire_deleted(state, protected=protected, targets=targets)
