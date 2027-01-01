from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
import uuid

from ..texts import server_text
from . import process as cli_process
from . import process_scope
from .program_owners import ProgramOwners


DEFAULT_STOP_TIMEOUT = 5.0
MONITOR_POLL_SECONDS = 0.25
CLEANUP_POLL_SECONDS = 0.02

STATUS_STARTING = "starting"
STATUS_RUNNING = "running"
STATUS_STOPPING = "stopping"
STATUS_EXITED = "exited"
STATUS_FAILED = "failed"
STATUS_STOP_FAILED = "stop_failed"

_SECRET_FLAGS = frozenset((
    "--api-key", "--apikey", "--token", "--access-token", "--refresh-token",
    "--auth-token", "--id-token", "--bearer", "--password", "--passwd",
    "--secret", "--client-secret", "--private-key", "--authorization",
))
_SECRET_ASSIGN_RE = re.compile(
    r"^(?:--?)?(?:api[_-]?key|access[_-]?token|refresh[_-]?token|auth[_-]?token|"
    r"id[_-]?token|token|password|passwd|client[_-]?secret|secret|private[_-]?key|authorization)=",
    re.IGNORECASE,
)
URL_CREDENTIAL_RE = re.compile(r"[a-zA-Z][a-zA-Z0-9+.-]*://[^/\s:@]+:[^/\s@]+@")
_SECRET_PREFIXES = ("sk-", "ghp_", "gho_", "ghu_", "ghs_", "github_pat_", "AIza", "AKIA")
_BLOCKED_ENV_PREFIXES = (
    "ADESK_",
    "ANTHROPIC_",
    "CLAUDE_",
    "OPENAI_",
    "CODEX_",
    "AGY_",
    "ANTIGRAVITY_",
    "GEMINI_",
    "GROK_",
    "XAI_",
    "AZURE_OPENAI_",
)
_BLOCKED_ENV_NAMES = frozenset((
    "DISABLE_AUTOUPDATER",
    "ENABLE_PROMPT_CACHING_1H",
    "GOOGLE_API_KEY",
    "GOOGLE_APPLICATION_CREDENTIALS",
    "GOOGLE_GENAI_API_KEY",
    "GOOGLE_CLOUD_API_KEY",
    "MISTRAL_API_KEY",
    "COHERE_API_KEY",
    "XAI_API_KEY",
    "DEEPSEEK_API_KEY",
    "GROQ_API_KEY",
    "OPENROUTER_API_KEY",
    "HUGGINGFACE_API_KEY",
    "HUGGING_FACE_HUB_TOKEN",
    "HF_TOKEN",
    "GITHUB_TOKEN",
    "GH_TOKEN",
    "NPM_TOKEN",
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_SESSION_TOKEN",
    "TOKEN",
    "BEARER_TOKEN",
    "AUTH_TOKEN",
    "ACCESS_TOKEN",
    "REFRESH_TOKEN",
    "API_KEY",
    "CLIENT_SECRET",
    "PRIVATE_KEY",
    "PASSWORD",
))
_BLOCKED_ENV_SUFFIXES = (
    "_API_KEY",
    "_APIKEY",
    "_AUTH_TOKEN",
    "_ACCESS_TOKEN",
    "_REFRESH_TOKEN",
    "_ID_TOKEN",
    "_SESSION_TOKEN",
    "_SECRET_KEY",
    "_CLIENT_SECRET",
    "_PRIVATE_KEY",
    "_PASSWORD",
    "_PASSWD",
    "_SECRET",
    "_CREDENTIALS",
)


def _is_blocked_env_name(name):
    upper = str(name).upper()
    return (
        upper in _BLOCKED_ENV_NAMES
        or upper.startswith(_BLOCKED_ENV_PREFIXES)
        or upper.endswith(_BLOCKED_ENV_SUFFIXES)
    )


def _build_program_env(environ=None):
    source = os.environ if environ is None else environ
    return {key: value for key, value in source.items() if not _is_blocked_env_name(key)}


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def _normalize_path_text(value):
    return str(Path(value).resolve())


def call_quietly(callback, *args):
    if callback is None:
        return
    try:
        callback(*args)
    except Exception:
        pass


def has_control_chars(value):
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in value)


def has_secret_arg(args):
    for arg in args:
        lower = arg.lower()
        if lower in _SECRET_FLAGS:
            return True
        if _SECRET_ASSIGN_RE.match(arg):
            return True
        if lower.startswith("bearer "):
            return True
        if URL_CREDENTIAL_RE.search(arg):
            return True
        if any(arg.startswith(prefix) and len(arg) > len(prefix) + 8 for prefix in _SECRET_PREFIXES):
            return True
    return False


def sanitize_error(err, *, empty_fallback=None):
    text = str("" if err is None else err).strip()
    if not text:
        if empty_fallback is not None:
            return empty_fallback
        return type(err).__name__
    return URL_CREDENTIAL_RE.sub("<redacted>@", text)


def _dedupe_key(executable, args, cwd):
    return (os.path.normcase(executable), tuple(args), os.path.normcase(cwd))


def _resolve_cwd(cwd, project_root, settings):
    target = project_root if cwd is None or (isinstance(cwd, str) and not cwd.strip()) else cwd
    if not isinstance(target, (str, Path)) or not str(target).strip():
        raise ValueError(server_text(settings, "managed_program_cwd_invalid", path=repr(target)))
    text = str(target)
    if "\x00" in text:
        raise ValueError(server_text(settings, "managed_program_cwd_invalid", path=text))
    path = Path(text)
    if not path.is_absolute():
        path = Path(project_root) / path
    try:
        resolved = path.resolve()
    except OSError as err:
        raise ValueError(server_text(settings, "managed_program_cwd_invalid", path=text)) from err
    if not resolved.exists() or not resolved.is_dir():
        raise ValueError(server_text(settings, "managed_program_cwd_invalid", path=text))
    return str(resolved)


def _resolve_executable(executable, cwd, settings):
    if not isinstance(executable, (str, Path)):
        raise ValueError(server_text(settings, "managed_program_executable_required"))
    raw = str(executable).strip()
    if not raw or "\x00" in raw:
        raise ValueError(server_text(settings, "managed_program_executable_required"))
    has_separator = os.sep in raw or (os.altsep and os.altsep in raw)
    if has_separator or Path(raw).is_absolute():
        candidate = Path(raw)
        if not candidate.is_absolute():
            candidate = Path(cwd) / candidate
    else:
        found = shutil.which(raw)
        if not found:
            raise ValueError(server_text(settings, "managed_program_executable_missing", path=raw))
        candidate = Path(found)
    try:
        resolved = candidate.resolve()
    except OSError as err:
        raise ValueError(server_text(settings, "managed_program_executable_missing", path=raw)) from err
    if not resolved.exists() or not resolved.is_file():
        raise ValueError(server_text(settings, "managed_program_executable_missing", path=raw))
    return str(resolved if os.name == "nt" else candidate.absolute())


def _validate_args(args, settings):
    if args is None:
        return ()
    if isinstance(args, (str, bytes)) or not isinstance(args, (list, tuple)):
        raise ValueError(server_text(settings, "managed_program_args_invalid"))
    items = []
    for arg in args:
        if not isinstance(arg, str) or "\x00" in arg:
            raise ValueError(server_text(settings, "managed_program_args_invalid"))
        items.append(arg)
    if has_secret_arg(items):
        raise ValueError(server_text(settings, "managed_program_secret_arg"))
    return tuple(items)


def _scope_ended(job):
    if job is None:
        return True, None
    if getattr(job, "closed", False):
        return True, getattr(job, "final_evidence", None)
    evidence = job.evidence()
    if os.name == "posix" and evidence.get("denied_processes"):
        return False, evidence
    return bool(evidence.get("root_ended") and evidence.get("active_processes", 0) == 0), evidence


def _close_job_once(entry):
    with entry.close_lock:
        if entry.job_closed:
            return None
        job = entry.job
        if job is None:
            entry.job_closed = True
            return None
        if getattr(job, "closed", False):
            entry.job_closed = True
            return None
        try:
            job.close()
        except Exception as err:
            return err
        entry.job_closed = True
        return None


@dataclass
class _ManagedEntry:
    id: str
    key: tuple
    name: str
    project_root: str
    room_id: str
    executable: str
    args: tuple
    cwd: str
    started_at: str
    purpose: str = ""
    status: str = STATUS_STARTING
    pid: int | None = None
    error: str | None = None
    job: object = None
    cleaned: bool = False
    job_closed: bool = False
    stop_requested: bool = False
    stopping_in_progress: bool = False
    stop_result: dict | None = None
    ready_event: threading.Event = field(default_factory=threading.Event)
    stop_event: threading.Event = field(default_factory=threading.Event)
    close_lock: threading.Lock = field(default_factory=threading.Lock)

    def snapshot(self):
        data = {
            "id": self.id,
            "name": self.name,
            "project_root": self.project_root,
            "room_id": self.room_id,
            "executable": self.executable,
            "args": list(self.args),
            "cwd": self.cwd,
            "pid": self.pid,
            "started_at": self.started_at,
            "status": self.status,
        }
        if self.purpose:
            data["purpose"] = self.purpose
        if self.error:
            data["error"] = self.error
        return data


class ManagedProgramManager:
    def __init__(self, *, on_change=None, poll_seconds=MONITOR_POLL_SECONDS, data_dir=None):
        self._lock = threading.Lock()
        self._entries: dict[str, _ManagedEntry] = {}
        self._active_by_key: dict[tuple, str] = {}
        self._closing = False
        self._on_change = on_change
        self._poll_seconds = max(0.02, float(poll_seconds))
        self._monitor_wake = threading.Event()
        self._monitor_thread: threading.Thread | None = None
        self._owners = ProgramOwners(data_dir) if os.name == "posix" and data_dir is not None else None
        if self._owners:
            self._owners.start_recovery()

    @property
    def closing(self) -> bool:
        with self._lock:
            return self._closing

    def _notify(self):
        call_quietly(self._on_change)

    def _ensure_monitor_locked(self):
        if self._monitor_thread is not None and self._monitor_thread.is_alive():
            return
        thread = threading.Thread(target=self._monitor_loop, name="managed-programs-watch", daemon=True)
        self._monitor_thread = thread
        thread.start()

    def _monitor_loop(self):
        while True:
            self._monitor_wake.wait(self._poll_seconds)
            self._monitor_wake.clear()
            self.refresh()
            with self._lock:
                if self._closing or not self._entries:
                    self._monitor_thread = None
                    return

    def _remove_entry_locked(self, entry, status, error=None):
        entry.status = status
        entry.error = error
        entry.cleaned = True
        self._entries.pop(entry.id, None)
        if self._active_by_key.get(entry.key) == entry.id:
            self._active_by_key.pop(entry.key, None)

    def _mark_stopping_locked(self, entry):
        entry.status = STATUS_STOPPING
        entry.stopping_in_progress = True
        entry.stop_event.clear()

    def _begin_stop_locked(self, entry):
        if entry.cleaned:
            return "cleaned"
        if entry.status == STATUS_STARTING:
            entry.stop_requested = True
            return "starting"
        if entry.stopping_in_progress:
            return "stopping"
        self._mark_stopping_locked(entry)
        return "terminate"

    def _prepare_request(self, executable, args, cwd, project_root, room_id, name, settings):
        if not isinstance(project_root, (str, Path)) or not str(project_root).strip():
            raise ValueError(server_text(settings, "managed_program_project_required"))
        resolved_project = _normalize_path_text(project_root)
        resolved_cwd = _resolve_cwd(cwd, resolved_project, settings)
        resolved_exe = _resolve_executable(executable, resolved_cwd, settings)
        validated_args = _validate_args(args, settings)
        cli_process.validate_windows_command([resolved_exe, *validated_args])
        display_name = Path(resolved_exe).name if name is None else str(name).strip()
        if not display_name:
            display_name = Path(resolved_exe).name
        if has_control_chars(display_name):
            raise ValueError(server_text(settings, "managed_program_name_invalid"))
        room = "" if room_id is None else str(room_id)
        return resolved_project, room, display_name, resolved_exe, validated_args, resolved_cwd

    def start(self, executable, args=(), *, cwd=None, project_root, room_id="", name=None, purpose="", settings=None,
              checked_exe=None):
        try:
            (resolved_project, room, display_name, resolved_exe,
             validated_args, resolved_cwd) = self._prepare_request(
                executable, args, cwd, project_root, room_id, name, settings,
            )
        except Exception as err:
            return {"ok": False, "reused": False, "error": sanitize_error(err)}

        key = _dedupe_key(resolved_exe, validated_args, resolved_cwd)
        self.refresh()

        existing = None
        with self._lock:
            if self._closing:
                return {
                    "ok": False,
                    "reused": False,
                    "error": server_text(settings, "managed_program_closing"),
                }
            existing_id = self._active_by_key.get(key)
            if existing_id is not None:
                existing = self._entries.get(existing_id)
                if existing is not None and existing.status == STATUS_RUNNING:
                    return {"ok": True, "reused": True, "program": existing.snapshot()}
                if existing is not None and existing.status == STATUS_STOPPING:
                    return {
                        "ok": False,
                        "reused": True,
                        "error": server_text(settings, "managed_program_stopping"),
                        "program": existing.snapshot(),
                    }
                if existing is not None and existing.status == STATUS_STOP_FAILED:
                    return {
                        "ok": False,
                        "reused": True,
                        "error": server_text(settings, "managed_program_stop_failed"),
                        "program": existing.snapshot(),
                    }
                if existing is None:
                    self._active_by_key.pop(key, None)

            if existing is None:
                entry = _ManagedEntry(
                    id=uuid.uuid4().hex,
                    key=key,
                    name=display_name,
                    project_root=resolved_project,
                    room_id=room,
                    executable=resolved_exe,
                    args=validated_args,
                    cwd=resolved_cwd,
                    started_at=now_iso(),
                    purpose=purpose,
                    status=STATUS_STARTING,
                )
                self._entries[entry.id] = entry
                self._active_by_key[key] = entry.id

        if existing is not None:
            existing.ready_event.wait()
            with self._lock:
                snap = existing.snapshot()
                if existing.status == STATUS_RUNNING:
                    return {"ok": True, "reused": True, "program": snap}
                return {
                    "ok": False,
                    "reused": True,
                    "error": existing.error or server_text(settings, "managed_program_start_failed", detail=existing.status),
                    "program": snap,
                }

        return self._launch_entry(entry, settings, checked_exe)

    def _launch_entry(self, entry, settings, checked_exe):
        job = None
        env = _build_program_env()

        def on_assigned(scope):
            entry.job = job
            entry.pid = scope.get("root_pid")
            if self._owners:
                self._owners.save(entry.id, scope)

        try:
            job = process_scope.new_scope()
            entry.job = job
            if os.name == "posix" and checked_exe and Path(entry.executable).resolve() != Path(checked_exe):
                raise ValueError(server_text(settings, "managed_program_request_target_changed"))
            proc = job.launch(
                [entry.executable, *entry.args],
                cwd=entry.cwd,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                on_assigned=on_assigned,
            )
            entry.pid = getattr(proc, "pid", entry.pid)
        except BaseException as err:
            if job is not None and not getattr(job, "closed", False):
                _close_job_once(entry)
            message = server_text(settings, "managed_program_start_failed", detail=sanitize_error(err))
            with self._lock:
                self._remove_entry_locked(entry, STATUS_FAILED, message)
                snap = entry.snapshot()
            entry.ready_event.set()
            self._notify()
            return {"ok": False, "reused": False, "error": message, "program": snap}

        cancel_now = False
        with self._lock:
            if self._closing or entry.stop_requested:
                self._mark_stopping_locked(entry)
                cancel_now = True
            else:
                entry.status = STATUS_RUNNING
                snap = entry.snapshot()
                self._ensure_monitor_locked()

        if cancel_now:
            result = self._terminate_entry(entry, timeout=DEFAULT_STOP_TIMEOUT, settings=settings)
            message = server_text(settings, "managed_program_cancelled_on_close")
            if not result["ok"]:
                message = result["error"]
            with self._lock:
                snap = entry.snapshot()
            entry.ready_event.set()
            self._notify()
            return {"ok": False, "reused": False, "error": message, "program": snap}

        entry.ready_event.set()
        self._notify()
        return {"ok": True, "reused": False, "program": snap}

    def list_programs(self, *, project_root=None, room_id=None):
        self.refresh()
        target_project = os.path.normcase(_normalize_path_text(project_root)) if project_root else None
        with self._lock:
            items = []
            for entry in self._entries.values():
                if target_project is not None and os.path.normcase(entry.project_root) != target_project:
                    continue
                if room_id is not None and entry.room_id != str(room_id):
                    continue
                items.append(entry.snapshot())
            return items

    def get(self, program_id):
        self.refresh()
        with self._lock:
            entry = self._entries.get(str(program_id or ""))
            return entry.snapshot() if entry is not None else None

    def refresh(self):
        watch_statuses = (STATUS_RUNNING, STATUS_STOP_FAILED)
        with self._lock:
            candidates = [
                entry for entry in self._entries.values()
                if entry.status in watch_statuses and not entry.stopping_in_progress and not entry.cleaned
            ]
        changed = False
        to_close = []
        for entry in candidates:
            try:
                ended, _ = _scope_ended(entry.job)
            except Exception:
                continue
            if not ended:
                continue
            with self._lock:
                if entry.cleaned or entry.stopping_in_progress or entry.status not in watch_statuses:
                    continue
                self._remove_entry_locked(entry, STATUS_EXITED)
                to_close.append(entry)
                changed = True
        for entry in to_close:
            _close_job_once(entry)
            if self._owners:
                self._owners.forget(entry.id)
        if changed:
            self._notify()
        return changed

    def stop(self, program_id, *, timeout=DEFAULT_STOP_TIMEOUT, settings=None):
        pid_key = str(program_id or "")
        with self._lock:
            entry = self._entries.get(pid_key)
            if entry is None:
                return {
                    "ok": False,
                    "program_id": pid_key,
                    "error": server_text(settings, "managed_program_not_found", program_id=pid_key),
                }
            action = self._begin_stop_locked(entry)
            if action == "cleaned":
                return {"ok": True, "program_id": entry.id, "status": entry.status, "program": entry.snapshot()}

        if action == "starting":
            entry.ready_event.wait()
            with self._lock:
                if entry.cleaned:
                    return {"ok": True, "program_id": entry.id, "status": entry.status, "program": entry.snapshot()}
                if entry.stop_result is not None and not entry.stopping_in_progress:
                    return dict(entry.stop_result)
                if entry.stopping_in_progress:
                    action = "stopping"
                else:
                    self._mark_stopping_locked(entry)
                    action = "terminate"

        if action == "stopping":
            entry.stop_event.wait()
            with self._lock:
                if entry.stop_result is not None:
                    return dict(entry.stop_result)
                return {"ok": entry.cleaned, "program_id": entry.id, "status": entry.status, "program": entry.snapshot()}

        return self._terminate_entry(entry, timeout=timeout, settings=settings)

    def _terminate_entry(self, entry, *, timeout=DEFAULT_STOP_TIMEOUT, settings=None, force_close_handle=False):
        job = entry.job
        error_message = None
        ended = False
        try:
            ended, _ = _scope_ended(job)
        except Exception as err:
            error_message = server_text(settings, "managed_program_stop_error", detail=sanitize_error(err))

        if not ended and job is not None and not getattr(job, "closed", False):
            try:
                job.terminate()
            except Exception as err:
                try:
                    ended, _ = _scope_ended(job)
                except Exception:
                    ended = False
                if not ended:
                    error_message = server_text(settings, "managed_program_stop_error", detail=sanitize_error(err))
            else:
                deadline = time.monotonic() + max(0.0, float(timeout))
                while True:
                    try:
                        ended, _ = _scope_ended(job)
                    except Exception as err:
                        error_message = server_text(settings, "managed_program_stop_error", detail=sanitize_error(err))
                        break
                    if ended:
                        error_message = None
                        break
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        error_message = server_text(settings, "managed_program_stop_timeout")
                        break
                    time.sleep(min(CLEANUP_POLL_SECONDS, remaining))

        if ended or force_close_handle:
            close_err = _close_job_once(entry)
            if close_err is not None:
                error_message = server_text(settings, "managed_program_stop_error", detail=sanitize_error(close_err))

        if error_message is None and (ended or force_close_handle):
            if ended and self._owners:
                self._owners.forget(entry.id)
            with self._lock:
                if not entry.cleaned:
                    self._remove_entry_locked(entry, STATUS_EXITED)
                entry.stopping_in_progress = False
                result = {"ok": True, "program_id": entry.id, "status": STATUS_EXITED, "program": entry.snapshot()}
                entry.stop_result = result
            entry.stop_event.set()
            self._notify()
            return dict(result)

        with self._lock:
            entry.stopping_in_progress = False
            if entry.cleaned:
                result = {"ok": True, "program_id": entry.id, "status": entry.status, "program": entry.snapshot()}
            else:
                entry.status = STATUS_STOP_FAILED
                entry.error = error_message
                result = {
                    "ok": False,
                    "program_id": entry.id,
                    "status": STATUS_STOP_FAILED,
                    "error": error_message,
                    "program": entry.snapshot(),
                }
            entry.stop_result = result
        entry.stop_event.set()
        self._notify()
        return dict(result)

    def _shutdown_all(self, *, timeout=DEFAULT_STOP_TIMEOUT, settings=None, force=False):
        with self._lock:
            self._closing = True
            entries = list(self._entries.values())
        self._monitor_wake.set()
        if not entries:
            return {"ok": True, "stopped": [], "errors": []}

        deadline = time.monotonic() + max(0.0, float(timeout))
        results = {}
        results_lock = threading.Lock()

        def stop_one(entry):
            remaining = max(0.0, deadline - time.monotonic())
            with self._lock:
                action = self._begin_stop_locked(entry)
            if action == "cleaned":
                with results_lock:
                    results[entry.id] = {"ok": True, "program_id": entry.id}
                return

            if action == "starting":
                entry.ready_event.wait(timeout=remaining)
                with self._lock:
                    if entry.cleaned:
                        with results_lock:
                            results[entry.id] = {"ok": True, "program_id": entry.id}
                        return
                    if entry.stopping_in_progress:
                        action = "stopping"
                    elif entry.status == STATUS_STARTING:
                        res = {
                            "ok": False,
                            "program_id": entry.id,
                            "error": server_text(settings, "managed_program_stop_timeout"),
                        }
                        with results_lock:
                            results[entry.id] = res
                        return
                    else:
                        self._mark_stopping_locked(entry)
                        action = "terminate"

            if action == "stopping":
                entry.stop_event.wait(timeout=max(0.0, deadline - time.monotonic()))
                with self._lock:
                    if entry.stop_result is not None:
                        res = dict(entry.stop_result)
                    elif entry.cleaned:
                        res = {"ok": True, "program_id": entry.id}
                    else:
                        res = {
                            "ok": False,
                            "program_id": entry.id,
                            "error": server_text(settings, "managed_program_stop_timeout"),
                        }
                with results_lock:
                    results[entry.id] = res
                return

            res = self._terminate_entry(
                entry,
                timeout=max(0.0, deadline - time.monotonic()),
                settings=settings,
                force_close_handle=force,
            )
            with results_lock:
                results[entry.id] = res

        threads = [threading.Thread(target=stop_one, args=(entry,), daemon=True) for entry in entries]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=max(0.1, deadline - time.monotonic() + 1.0))

        stopped = []
        errors = []
        for entry in entries:
            res = results.get(entry.id)
            if res and res.get("ok"):
                stopped.append(entry.id)
            else:
                errors.append({
                    "program_id": entry.id,
                    "name": entry.name,
                    "error": (res or {}).get("error") or server_text(settings, "managed_program_stop_timeout"),
                })
        return {"ok": not errors, "stopped": stopped, "errors": errors}

    def resume_after_shutdown(self):
        with self._lock:
            self._closing = False
            if self._entries:
                self._ensure_monitor_locked()

    def shutdown(self, *, timeout=DEFAULT_STOP_TIMEOUT, settings=None):
        return self._shutdown_all(timeout=timeout, settings=settings, force=False)

    def force_shutdown(self, *, timeout=DEFAULT_STOP_TIMEOUT, settings=None):
        return self._shutdown_all(timeout=timeout, settings=settings, force=True)
