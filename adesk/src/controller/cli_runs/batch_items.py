from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from ...conversation import request_states
from ...fileio import file_version, read_json
from ...task import delegation_states


MAX_BATCH_FILES = 256
ENDED_ITEM_CLASSES = frozenset({
    delegation_states.ITEM_DONE, delegation_states.ITEM_RUN_ERROR, delegation_states.ITEM_BOUNDARY_VIOLATION,
    delegation_states.ITEM_SKIPPED, delegation_states.ITEM_CANCELLED,
})


def _item_cli(item):
    executor = item.get("executor") if isinstance(item.get("executor"), dict) else {}
    return str(executor.get("cli") or item.get("cli") or "")


class CliRunsBatchMixin:
    def _batch_items_for_request(self, root, request):
        return self._scan_batch_items(root, request)[0]

    def _scan_batch_items(self, root, request):
        merged, latest = {}, {}
        for runtime_dir in self.request_runtime_dirs(root, request):
            batch_dir = Path(runtime_dir) / "delegation_batches"
            try:
                paths = []
                for path in batch_dir.glob("*.json"):
                    version = file_version(path)
                    if version is not None:
                        paths.append((version[0], path.name, path, version))
            except OSError:
                continue
            for _, _, path, version in sorted(paths):
                data = self._read_batch_file(path, version)
                if not isinstance(data, dict) or not isinstance(data.get("items"), list):
                    continue
                terminal = delegation_states.is_batch_terminal(data)
                for item in data["items"]:
                    if not isinstance(item, dict):
                        continue
                    item_id = str(item.get("id") or item.get("item_id") or "")
                    if not item_id:
                        continue
                    latest[item_id] = path, item
                    if not terminal:
                        merged[item_id] = path, item
        return merged, latest

    def _read_batch_file(self, path, version):
        cached = self._batch_files.get(path)
        if cached and cached[0] == version:
            self._batch_files.move_to_end(path)
            return cached[1]
        data = read_json(path)
        if data is not None:
            self._batch_files[path] = version, data
            self._batch_files.move_to_end(path)
            if len(self._batch_files) > MAX_BATCH_FILES:
                self._batch_files.popitem(last=False)
        else:
            self._batch_files.pop(path, None)
        return data

    def _batch_dir_key(self, root, request):
        try:
            base = str(self._runtime_base(root)) if root else ""
        except Exception:
            return None
        return base, request.get("agent_id"), request.get("runtime_dir")

    def _batch_dir_paths(self, root, request):
        return [str(Path(runtime_dir) / "delegation_batches")
                for runtime_dir in self.request_runtime_dirs(root, request)]

    def _batch_dir_signatures(self, batch_dirs):
        sigs = []
        memo = getattr(self, "_refresh_memo", None)
        stats = memo["stats"] if memo is not None else {}
        for batch_dir in batch_dirs:
            if batch_dir not in stats:
                try:
                    info = Path(batch_dir).stat()
                except OSError:
                    stats[batch_dir] = None
                else:
                    stats[batch_dir] = (info.st_mtime_ns, info.st_ino)
            sigs.append((batch_dir, stats[batch_dir]))
        return tuple(sigs)

    def _build_delegations(self, root, request, queued_by_request):
        request_id = str(request.get("id") or "")
        active_request = request.get("status") in request_states.ACTIVE
        queued = queued_by_request.get(request_id, ())
        dir_sigs = None
        if not active_request and request_id and not queued:
            dir_key = self._batch_dir_key(root, request)
            cached = self._finished_delegations.get(request_id)
            if cached is not None and dir_key is not None and cached[0] == dir_key:
                batch_dirs = [batch_dir for batch_dir, _ in cached[1]]
            else:
                batch_dirs = self._batch_dir_paths(root, request)
            dir_sigs = self._batch_dir_signatures(batch_dirs)
            if cached is not None and cached[1] == dir_sigs:
                self._finished_delegations[request_id] = (dir_key, dir_sigs, cached[2])
                return [], [dict(item) for item in cached[2]]
        elif request_id:
            self._finished_delegations.pop(request_id, None)
        active, latest = self._scan_batch_items(root, request)
        children = []
        for _, item in active.values():
            item_class = item.get("class")
            if item_class == delegation_states.ITEM_RUNNING:
                child_status = delegation_states.DISPLAY_ENDED if item.get("ended_at") else delegation_states.DISPLAY_RUNNING
            elif item_class == delegation_states.ITEM_PENDING:
                child_status = delegation_states.DISPLAY_QUEUED
            else:
                continue
            executor = item.get("executor") if isinstance(item.get("executor"), dict) else {}
            created = item.get("pid_created_at")
            started = (datetime.fromtimestamp(created, timezone.utc).isoformat()
                       if child_status == delegation_states.DISPLAY_RUNNING and isinstance(created, (int, float)) else "")
            children.append(dict(
                item_id=str(item.get("id") or item.get("item_id") or ""),
                cli=_item_cli(item),
                model=str(executor.get("model") or item.get("model") or ""),
                effort=str(executor.get("effort") or item.get("effort") or ""),
                **{"class": str(item_class)},
                pid=item.get("pid"),
                status=child_status,
                **({"started_at": started} if started else {}),
                **({"summary": str(item["assignment"])} if item.get("assignment") else {}),
            ))
        children.extend(queued)
        ended = [dict(item_id=item_id, cli=_item_cli(item), **{"class": str(item.get("class"))})
                 for item_id, (_, item) in latest.items()
                 if item.get("class") in ENDED_ITEM_CLASSES
                 and not delegation_states.is_item_active(active.get(item_id, (None, None))[1])]
        if not active_request and request_id and not children:
            self._finished_delegations[request_id] = (dir_key, dir_sigs, [dict(item) for item in ended])
        elif request_id:
            self._finished_delegations.pop(request_id, None)
        return children, ended
