# -*- coding: utf-8 -*-
from __future__ import annotations

from contextlib import contextmanager
from ..storage.store_settings import get_settings, state_revision
from ..storage.state_copy import copy_state
from ..texts import server_text
import json
import os
from pathlib import Path

import psutil

from ..cli_runner.process import process_start_id, same_process_identity
from ..fileio import atomic_json, resolve_in_root


class ProjectLocked(RuntimeError):
    pass


@contextmanager
def _instance_guard(path, settings):
    with path.open("a+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(1 << 30)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as err:
            raise ProjectLocked(server_text(settings, "project_locked_by_window")) from err
        yield


class ProjectLock:
    def __init__(self, root, *, settings=None):
        self.settings = settings
        self.root = str(Path(root).resolve())
        self.path = Path(self.root) / "adk" / "chat" / "instance.lock"
        self._guard = None

    def _check_path(self):
        root = Path(self.root)
        for target in (self.path, self.path.with_suffix(".lock.guard"), self.path.parent / ".gitignore"):
            resolve_in_root(
                root,
                target,
                link_error=server_text(self.settings, "project_lock_path_unsafe"),
                outside_error=server_text(self.settings, "project_lock_path_unsafe"),
            )

    def acquire(self):
        self._check_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        ignore = self.path.parent / ".gitignore"
        if not ignore.exists():
            ignore.write_text("*\n", encoding="utf-8")
        guard = _instance_guard(self.path.with_suffix(".lock.guard"), self.settings)
        guard.__enter__()
        try:
            if self.path.exists():
                try:
                    owner = json.loads(self.path.read_text(encoding="utf-8", errors="replace"))
                except (FileNotFoundError, ValueError):
                    owner = {}
                except PermissionError as err:
                    raise ProjectLocked(server_text(self.settings, "project_locked_by_window")) from err
                if (isinstance(owner, dict) and type(owner.get("pid")) is int and owner["pid"] > 0
                        and owner.get("project_root", self.root) == self.root):
                    started_at = owner.get("started_at")
                    expected_start_id = owner.get("start_id")
                    try:
                        if expected_start_id:
                            if not psutil.pid_exists(owner["pid"]):
                                alive = False
                            else:
                                actual_start_id = process_start_id(owner["pid"])
                                if actual_start_id is None:
                                    alive = psutil.pid_exists(owner["pid"])
                                else:
                                    alive = same_process_identity(None, started_at,
                                                                  actual_start_id=actual_start_id,
                                                                  expected_start_id=expected_start_id)
                        else:
                            alive = (isinstance(started_at, (int, float)) and not isinstance(started_at, bool)
                                     and same_process_identity(psutil.Process(owner["pid"]).create_time(), started_at))
                    except psutil.NoSuchProcess:
                        alive = False
                    except psutil.AccessDenied:
                        alive = True
                    if alive:
                        raise ProjectLocked(server_text(self.settings, "project_locked_by_window"))
            owner = dict(pid=os.getpid(), started_at=psutil.Process().create_time(), project_root=self.root)
            start_id = process_start_id(owner["pid"])
            if start_id:
                owner["start_id"] = start_id
            atomic_json(self.path, owner)
        except BaseException:
            guard.__exit__(None, None, None)
            raise
        self._guard = guard
        return self

    def release(self):
        if self._guard is None:
            return
        guard, self._guard = self._guard, None
        try:
            self._check_path()
            atomic_json(self.path, {})
        finally:
            guard.__exit__(None, None, None)


def _saved_since(current, previous):
    revisions = [state_revision(state, None) if isinstance(state, dict) else None for state in (current, previous)]
    return all(type(value) is int for value in revisions) and revisions[0] > revisions[1]


@contextmanager
def project_access(core, root, *, retain=False):
    previous_root = getattr(core, 'root', None)
    previous = getattr(core, 'project_lock', None)
    target_resolved = str(Path(root).resolve()) if root else None
    if not root or (previous is not None and getattr(previous, "_guard", None) is not None
                    and previous.root == target_resolved):
        yield
        return
    has_slots = hasattr(core, 'set_slot_lock')
    existing = core.slot_lock(root) if has_slots else None
    reused = existing is not None and getattr(existing, "_guard", None) is not None
    current = existing if reused else ProjectLock(root, settings=get_settings(getattr(core, "state", None))).acquire()
    older = getattr(core, 'older_state', None)
    had_slot = core.has_slot(root) if has_slots else False
    prev_target_state = copy_state(core.slot_state(root)) if has_slots and had_slot else None
    prev_source_state = getattr(core, 'state', None)
    if has_slots:
        core.set_slot_lock(root, current)
    else:
        core.project_lock = current
    try:
        yield
    finally:
        active_root = getattr(core, 'root', None)
        switched = bool(active_root and str(Path(active_root).resolve()) == target_resolved)
        if switched:
            if has_slots:
                core.set_slot_lock(root, current)
            if previous is not None and previous is not current:
                keep = bool(hasattr(core, 'retain_project_lock')
                            and core.retain_project_lock(previous_root))
                if keep and has_slots:
                    core.set_slot_lock(previous_root, previous)
                else:
                    previous.release()
                    if has_slots:
                        core.set_slot_lock(previous_root, None)
        elif has_slots and retain and core.retain_project_lock(root):
            core.set_slot_lock(root, current)
        elif has_slots:
            if not reused:
                current.release()
            if not had_slot:
                core.discard_slot(root)
            else:
                if not _saved_since(core.slot_state(root), prev_target_state):
                    core.restore_slot_state(root, prev_target_state)
                core.set_slot_lock(root, existing if reused else None)
            if previous_root and not _saved_since(core.slot_state(previous_root), prev_source_state):
                core.restore_slot_state(previous_root, prev_source_state)
                core.set_slot_lock(previous_root, previous)
            core.older_state = older
        elif core.project_lock is current:
            core.project_lock = previous
            core.older_state = older
            current.release()
        elif previous is not None:
            previous.release()
