from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import threading
import time
import uuid

from ... import fileio
from ...cli_runner.managed_programs import (
    call_quietly,
    has_control_chars,
    has_secret_arg,
    now_iso,
    sanitize_error,
)
from ...conversation.prompt_files import render_prompt
from ...storage import runtime_paths
from ...texts import server_text


REQUEST_STARTED = "started"
REQUEST_DUPLICATE = "duplicate"
REQUEST_REJECTED = "rejected"
REQUEST_CANCELLED = "cancelled"
REQUEST_EXPIRED = "expired"
REQUEST_INVALID = "invalid"
REQUEST_FAILED = "failed"

CWD_MODE_PROJECT = "project"
CWD_MODE_EXECUTABLE_DIR = "executable_dir"
CWD_MODES = frozenset((CWD_MODE_PROJECT, CWD_MODE_EXECUTABLE_DIR))

DEFAULT_POLL_SECONDS = 0.1
IDLE_VERIFY_SECONDS = 1.0
DEFAULT_STALE_SECONDS = 300.0
DEFAULT_CLOCK_SKEW_SECONDS = 5.0
MAX_REQUEST_BYTES = 64 * 1024
MAX_PURPOSE_CHARS = 240
MAX_NAME_CHARS = 120
MAX_HISTORY_ITEMS = 100
DEFAULT_SAVE_RETRY_SECONDS = 0.2
DEFAULT_MAX_SAVE_ATTEMPTS = 5

REQUEST_ALLOWED_KEYS = frozenset((
    "executable", "args", "cwd", "cwd_mode", "purpose", "name", "request_id", "created_at",
))
REQUEST_FORBIDDEN_KEYS = frozenset((
    "env", "environ", "environment",
    "shell", "command", "cmd",
    "elevate", "run_as", "runas", "admin", "sudo", "uac",
    "project_root", "project", "room_id", "room",
))
_SHELL_EXECUTABLES = frozenset((
    "cmd", "cmd.exe",
    "powershell", "powershell.exe",
    "pwsh", "pwsh.exe",
    "bash", "bash.exe",
    "sh", "sh.exe",
    "zsh", "zsh.exe",
    "wsl", "wsl.exe",
    "wscript", "wscript.exe",
    "cscript", "cscript.exe",
    "mshta", "mshta.exe",
))
_BATCH_EXTENSIONS = frozenset((".cmd", ".bat"))
_BATCH_METACHARS = frozenset('&|<>^%!"\r\n')
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def _norm_path(value):
    return os.path.normcase(str(Path(value).resolve()))


def _sanitize_error(value):
    return sanitize_error(value, empty_fallback="")


def _fail(base: dict, status: str, error: str) -> dict:
    return dict(base, status=status, ok=False, reused=False, error=error)


def _fail_from_error(base: dict, err: ValueError, default_status: str = REQUEST_INVALID) -> dict:
    if len(err.args) == 2:
        return _fail(base, err.args[0], _sanitize_error(err.args[1]))
    return _fail(base, default_status, _sanitize_error(err))


def _has_link_in_chain(target: Path, *, stop_at: Path | None = None, exclude_stop: bool = False) -> bool:
    current = target
    while True:
        if exclude_stop and stop_at is not None and current == stop_at:
            break
        try:
            if fileio.is_link(current):
                return True
        except OSError:
            return True
        if not exclude_stop and stop_at is not None and current == stop_at:
            break
        parent = current.parent
        if parent == current:
            break
        current = parent
    return False


def _has_link_between(base: Path, target: Path) -> bool:
    if not target.is_relative_to(base):
        return False
    return _has_link_in_chain(target, stop_at=base, exclude_stop=True)


def _parse_iso_timestamp(value, settings):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(server_text(settings, "managed_program_request_invalid_timestamp"))
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError as err:
        raise ValueError(server_text(settings, "managed_program_request_invalid_timestamp")) from err
    if parsed.tzinfo is None:
        raise ValueError(server_text(settings, "managed_program_request_invalid_timestamp"))
    return parsed.timestamp()


def _response_path(responses_dir: Path, request_name: str) -> Path:
    stem = Path(request_name).stem
    return responses_dir / f"{stem}.response.json"


def _validate_batch_safety(raw_executable: str, resolved_exe: str, args: list[str], settings) -> None:
    if os.name != "nt":
        return
    if (Path(raw_executable).suffix.lower() not in _BATCH_EXTENSIONS
            and Path(resolved_exe).suffix.lower() not in _BATCH_EXTENSIONS):
        return
    for value in (raw_executable, resolved_exe, *args):
        if any(ch in _BATCH_METACHARS for ch in value):
            raise ValueError(
                REQUEST_REJECTED,
                server_text(settings, "managed_program_request_batch_metachar", path=raw_executable),
            )


def _resolve_request_executable(raw_executable, project_root: Path, settings):
    if not isinstance(raw_executable, str) or not raw_executable.strip():
        raise ValueError(REQUEST_INVALID, server_text(settings, "managed_program_executable_required"))
    raw = raw_executable.strip()
    if "\x00" in raw or has_control_chars(raw):
        raise ValueError(REQUEST_INVALID, server_text(settings, "managed_program_executable_required"))
    if Path(raw).name.lower() in _SHELL_EXECUTABLES:
        raise ValueError(REQUEST_REJECTED, server_text(settings, "managed_program_request_shell_forbidden", path=raw))
    has_sep = os.sep in raw or (os.altsep and os.altsep in raw)
    if has_sep or Path(raw).is_absolute():
        candidate = Path(raw)
        if not candidate.is_absolute():
            candidate = project_root / candidate
    else:
        found = shutil.which(raw)
        if not found:
            raise ValueError(REQUEST_FAILED, server_text(settings, "managed_program_executable_missing", path=raw))
        candidate = Path(found)
    abs_candidate = Path(os.path.abspath(candidate))
    if abs_candidate.is_relative_to(project_root) and _has_link_between(project_root, abs_candidate):
        raise ValueError(REQUEST_REJECTED, server_text(settings, "managed_program_request_executable_link", path=raw))
    try:
        is_candidate_link = fileio.is_link(candidate)
    except OSError as err:
        raise ValueError(REQUEST_REJECTED, server_text(settings, "managed_program_request_executable_link", path=raw)) from err
    if is_candidate_link:
        raise ValueError(REQUEST_REJECTED, server_text(settings, "managed_program_request_executable_link", path=raw))
    try:
        resolved = candidate.resolve()
    except OSError as err:
        raise ValueError(REQUEST_FAILED, server_text(settings, "managed_program_executable_missing", path=raw)) from err
    if resolved.name.lower() in _SHELL_EXECUTABLES:
        raise ValueError(REQUEST_REJECTED, server_text(settings, "managed_program_request_shell_forbidden", path=str(resolved)))
    if not resolved.exists() or not resolved.is_file():
        raise ValueError(REQUEST_FAILED, server_text(settings, "managed_program_executable_missing", path=raw))
    return raw, str(resolved)


def _resolve_request_cwd(raw_cwd, raw_mode, resolved_exe: str, project_root: Path, settings):
    if raw_mode is None:
        mode = CWD_MODE_PROJECT
    elif isinstance(raw_mode, str) and raw_mode in CWD_MODES:
        mode = raw_mode
    else:
        raise ValueError(REQUEST_INVALID, server_text(settings, "managed_program_request_cwd_mode_invalid"))

    install_dir = Path(resolved_exe).parent
    if mode == CWD_MODE_EXECUTABLE_DIR:
        if raw_cwd is None or (isinstance(raw_cwd, str) and not raw_cwd.strip()):
            if not install_dir.exists() or not install_dir.is_dir():
                raise ValueError(REQUEST_INVALID, server_text(settings, "managed_program_cwd_invalid", path=str(install_dir)))
            return mode, str(install_dir.resolve())
        if not isinstance(raw_cwd, str) or "\x00" in raw_cwd or has_control_chars(raw_cwd):
            raise ValueError(REQUEST_INVALID, server_text(settings, "managed_program_cwd_invalid", path=repr(raw_cwd)))
        candidate = Path(raw_cwd.strip())
        if not candidate.is_absolute():
            candidate = project_root / candidate
        if _has_link_in_chain(candidate):
            raise ValueError(REQUEST_REJECTED, server_text(settings, "managed_program_request_cwd_link", path=raw_cwd))
        try:
            resolved = candidate.resolve()
        except OSError as err:
            raise ValueError(REQUEST_INVALID, server_text(settings, "managed_program_cwd_invalid", path=raw_cwd)) from err
        if _norm_path(resolved) != _norm_path(install_dir):
            raise ValueError(REQUEST_REJECTED, server_text(settings, "managed_program_request_cwd_mismatch", path=raw_cwd))
        if not resolved.exists() or not resolved.is_dir():
            raise ValueError(REQUEST_INVALID, server_text(settings, "managed_program_cwd_invalid", path=raw_cwd))
        return mode, str(resolved)

    if raw_cwd is None or (isinstance(raw_cwd, str) and not raw_cwd.strip()):
        return mode, str(project_root)
    if not isinstance(raw_cwd, str) or "\x00" in raw_cwd or has_control_chars(raw_cwd):
        raise ValueError(REQUEST_INVALID, server_text(settings, "managed_program_cwd_invalid", path=repr(raw_cwd)))
    raw = raw_cwd.strip()
    candidate = Path(raw)
    if not candidate.is_absolute():
        abs_candidate = Path(os.path.abspath(project_root / candidate))
        raw_join = project_root / candidate
        if raw_join.is_relative_to(project_root) and _has_link_between(project_root, raw_join):
            raise ValueError(REQUEST_REJECTED, server_text(settings, "managed_program_request_cwd_link", path=raw))
        candidate = abs_candidate
    elif _has_link_in_chain(candidate):
        raise ValueError(REQUEST_REJECTED, server_text(settings, "managed_program_request_cwd_link", path=raw))
    try:
        resolved = candidate.resolve()
    except OSError as err:
        raise ValueError(REQUEST_INVALID, server_text(settings, "managed_program_cwd_invalid", path=raw)) from err
    if resolved.is_relative_to(project_root):
        if _has_link_between(project_root, resolved):
            raise ValueError(REQUEST_REJECTED, server_text(settings, "managed_program_request_cwd_link", path=raw))
    elif _norm_path(resolved) != _norm_path(install_dir):
        raise ValueError(REQUEST_REJECTED, server_text(settings, "managed_program_request_cwd_outside", path=raw))
    if not resolved.exists() or not resolved.is_dir():
        raise ValueError(REQUEST_INVALID, server_text(settings, "managed_program_cwd_invalid", path=raw))
    return mode, str(resolved)


def _revalidate_target(raw_executable: str, resolved_exe: str, resolved_cwd: str, cwd_mode: str, project_root: Path, settings):
    _, fresh_exe = _resolve_request_executable(raw_executable, project_root, settings)
    if os.path.normcase(fresh_exe) != os.path.normcase(resolved_exe):
        raise ValueError(REQUEST_CANCELLED, server_text(settings, "managed_program_request_target_changed"))
    cwd_path = Path(resolved_cwd)
    if _has_link_in_chain(cwd_path):
        raise ValueError(REQUEST_CANCELLED, server_text(settings, "managed_program_request_target_changed"))
    try:
        fresh_cwd = cwd_path.resolve()
    except OSError as err:
        raise ValueError(REQUEST_CANCELLED, server_text(settings, "managed_program_request_target_changed")) from err
    if os.path.normcase(str(fresh_cwd)) != os.path.normcase(resolved_cwd) or not fresh_cwd.exists() or not fresh_cwd.is_dir():
        raise ValueError(REQUEST_CANCELLED, server_text(settings, "managed_program_request_target_changed"))
    install_dir = Path(fresh_exe).parent
    if cwd_mode == CWD_MODE_EXECUTABLE_DIR:
        if os.path.normcase(str(fresh_cwd)) != os.path.normcase(str(install_dir)):
            raise ValueError(REQUEST_CANCELLED, server_text(settings, "managed_program_request_target_changed"))
    elif not fresh_cwd.is_relative_to(project_root) and os.path.normcase(str(fresh_cwd)) != os.path.normcase(str(install_dir)):
        raise ValueError(REQUEST_CANCELLED, server_text(settings, "managed_program_request_target_changed"))
    return fresh_exe


def _validate_request_payload(data, settings):
    if not isinstance(data, dict):
        raise ValueError(REQUEST_INVALID, server_text(settings, "managed_program_request_invalid_json"))
    for key in data:
        if key in REQUEST_FORBIDDEN_KEYS:
            raise ValueError(REQUEST_REJECTED, server_text(settings, "managed_program_request_forbidden_field", field=key))
        if key not in REQUEST_ALLOWED_KEYS:
            raise ValueError(REQUEST_INVALID, server_text(settings, "managed_program_request_unknown_field", field=key))

    purpose = data.get("purpose")
    if purpose is None or (isinstance(purpose, str) and not purpose.strip()):
        raise ValueError(REQUEST_INVALID, server_text(settings, "managed_program_request_purpose_required"))
    if not isinstance(purpose, str) or has_control_chars(purpose) or len(purpose.strip()) > MAX_PURPOSE_CHARS:
        raise ValueError(REQUEST_INVALID, server_text(settings, "managed_program_request_purpose_invalid"))
    purpose = purpose.strip()

    raw_args = data.get("args", [])
    if isinstance(raw_args, (str, bytes)) or not isinstance(raw_args, list):
        raise ValueError(REQUEST_INVALID, server_text(settings, "managed_program_args_invalid"))
    args = []
    for item in raw_args:
        if not isinstance(item, str) or "\x00" in item or has_control_chars(item):
            raise ValueError(REQUEST_INVALID, server_text(settings, "managed_program_args_invalid"))
        args.append(item)
    if has_secret_arg(args):
        raise ValueError(REQUEST_REJECTED, server_text(settings, "managed_program_secret_arg"))

    name = data.get("name")
    if name is not None:
        if not isinstance(name, str) or has_control_chars(name) or len(name.strip()) > MAX_NAME_CHARS:
            raise ValueError(REQUEST_INVALID, server_text(settings, "managed_program_name_invalid"))
        name = name.strip() or None

    request_id = data.get("request_id")
    if request_id is not None:
        if not isinstance(request_id, str) or not _REQUEST_ID_RE.fullmatch(request_id):
            raise ValueError(REQUEST_INVALID, server_text(settings, "managed_program_request_id_invalid"))

    created_ts = None
    if "created_at" in data and data["created_at"] is not None:
        created_ts = _parse_iso_timestamp(data["created_at"], settings)

    return dict(
        executable=data.get("executable"),
        args=args,
        cwd=data.get("cwd"),
        cwd_mode=data.get("cwd_mode"),
        purpose=purpose,
        name=name,
        request_id=request_id,
        created_ts=created_ts,
    )


@dataclass
class ProgramRequestChannel:
    channel_id: str
    call_id: str
    project_root: str
    room_id: str
    temp_root: Path
    requests_parent: Path
    folder: Path
    requests_dir: Path
    responses_dir: Path
    created_at_utc: float
    stale_seconds: float
    settings: dict | None = None
    active: bool = True
    closed: bool = False
    tamper_error: str | None = None
    next_verify_at: float = 0.0
    seen_files: set[str] = field(default_factory=set)
    seen_request_ids: set[str] = field(default_factory=set)
    scan_lock: threading.Lock = field(default_factory=threading.Lock)
    save_lock: threading.Lock = field(default_factory=threading.Lock)

    def prompt_line(self) -> str:
        return format_channel_prompt_line(self)


@dataclass
class _PendingResponse:
    key: tuple[str, str]
    channel: ProgramRequestChannel
    entry_name: str
    response: dict
    attempts: int = 0
    last_error: str = ""
    next_retry_at: float = 0.0
    blocked: bool = False
    exhausted: bool = False
    notified: bool = False


def _verify_channel_dirs(
    channel: ProgramRequestChannel,
    settings,
    *,
    targets: tuple[Path, ...] | None = None,
) -> None:
    project_path = Path(channel.project_root)
    temp_path = channel.temp_root
    parent_path = channel.requests_parent
    folder_path = channel.folder
    target_dirs = (channel.requests_dir, channel.responses_dir) if targets is None else targets
    common_chain = (project_path, temp_path, parent_path, folder_path)
    for part in (*common_chain, *target_dirs):
        try:
            if fileio.is_link(part):
                raise ValueError(server_text(settings, "managed_program_request_folder_tampered", detail=str(part)))
        except OSError as err:
            raise ValueError(server_text(settings, "managed_program_request_folder_tampered", detail=str(part))) from err
    if _has_link_between(project_path, temp_path):
        raise ValueError(server_text(settings, "managed_program_request_folder_tampered", detail=str(temp_path)))
    try:
        resolved_project = project_path.resolve()
        resolved_temp = temp_path.resolve()
        resolved_parent = parent_path.resolve()
        resolved_folder = folder_path.resolve()
        resolved_targets = [target.resolve() for target in target_dirs]
    except OSError as err:
        raise ValueError(server_text(settings, "managed_program_request_folder_tampered", detail=_sanitize_error(err))) from err
    if os.path.normcase(str(resolved_project)) != os.path.normcase(channel.project_root):
        raise ValueError(server_text(settings, "managed_program_request_folder_tampered", detail=str(project_path)))
    checks = (
        (temp_path, resolved_temp, resolved_project),
        (parent_path, resolved_parent, resolved_temp),
        (folder_path, resolved_folder, resolved_parent),
        *((target, resolved_target, resolved_folder) for target, resolved_target in zip(target_dirs, resolved_targets)),
    )
    for original, resolved, expected_parent in checks:
        if os.path.normcase(str(resolved)) != os.path.normcase(str(original)) or not resolved.is_relative_to(expected_parent):
            raise ValueError(server_text(settings, "managed_program_request_folder_tampered", detail=str(original)))


def format_channel_prompt_line(channel: ProgramRequestChannel | None) -> str:
    if channel is None or not channel.active:
        return ""
    return render_prompt(
        "2_chat.md",
        "programs_request",
        value_0=channel.requests_dir,
        value_1=channel.responses_dir,
    )


def _read_request_data(channel: ProgramRequestChannel, entry: Path, base: dict, settings):
    try:
        is_entry_link = fileio.is_link(entry)
    except OSError:
        return None, None, _fail(base, REQUEST_REJECTED, server_text(settings, "managed_program_request_link_forbidden"))
    if is_entry_link:
        return None, None, _fail(base, REQUEST_REJECTED, server_text(settings, "managed_program_request_link_forbidden"))
    try:
        resolved_dir = channel.requests_dir.resolve()
        resolved_entry = entry.resolve()
        if not resolved_entry.is_relative_to(resolved_dir):
            return None, None, _fail(base, REQUEST_REJECTED, server_text(settings, "managed_program_request_path_outside"))
        if not resolved_entry.is_file():
            return None, None, _fail(base, REQUEST_INVALID, server_text(settings, "managed_program_request_invalid_json"))
        stat_info = resolved_entry.stat()
        if stat_info.st_size > MAX_REQUEST_BYTES:
            return None, None, _fail(base, REQUEST_INVALID, server_text(settings, "managed_program_request_too_large"))
        raw_bytes = resolved_entry.read_bytes()
        text = raw_bytes.decode("utf-8-sig", errors="strict")
    except UnicodeDecodeError:
        return None, None, _fail(base, REQUEST_INVALID, server_text(settings, "managed_program_request_invalid_encoding"))
    except OSError:
        return None, None, _fail(base, REQUEST_INVALID, server_text(settings, "managed_program_request_invalid_json"))
    try:
        data = json.loads(text)
    except ValueError:
        return None, None, _fail(base, REQUEST_INVALID, server_text(settings, "managed_program_request_invalid_json"))
    return data, stat_info, None


def _note_save_failure(pending: _PendingResponse, error_text: str) -> None:
    pending.attempts += 1
    pending.last_error = error_text
    pending.response["response_saved"] = False
    pending.response["response_save_attempts"] = pending.attempts
    pending.response["response_save_error"] = error_text


class ProgramRequestCoordinator:
    def __init__(
        self,
        manager,
        *,
        on_change=None,
        on_error=None,
        poll_seconds=DEFAULT_POLL_SECONDS,
        stale_seconds=DEFAULT_STALE_SECONDS,
        save_retry_seconds=DEFAULT_SAVE_RETRY_SECONDS,
        max_save_attempts=DEFAULT_MAX_SAVE_ATTEMPTS,
        clock=None,
    ):
        self.manager = manager
        self._on_change = on_change
        self._on_error = on_error
        self._poll_seconds = max(0.02, float(poll_seconds))
        self._stale_seconds = max(1.0, float(stale_seconds))
        self._save_retry_seconds = max(0.02, float(save_retry_seconds))
        self._max_save_attempts = max(1, int(max_save_attempts))
        self._clock = time.time if clock is None else clock
        self._lock = threading.Lock()
        self._channels: dict[str, ProgramRequestChannel] = {}
        self._history: list[dict] = []
        self._history_by_key: dict[tuple[str, str], dict] = {}
        self._pending_responses: dict[tuple[str, str], _PendingResponse] = {}
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._stopped = False

    def _notify(self):
        call_quietly(self._on_change)

    def _report_error(self, message: str):
        if message:
            call_quietly(self._on_error, message)

    def _has_background_work_locked(self) -> bool:
        if any(ch.active for ch in self._channels.values()):
            return True
        return any(not item.blocked and not item.exhausted for item in self._pending_responses.values())

    def _ensure_thread_locked(self):
        if self._thread is not None and self._thread.is_alive():
            return
        thread = threading.Thread(target=self._loop, name="managed-program-requests", daemon=True)
        self._thread = thread
        thread.start()

    def _loop(self):
        delay = self._poll_seconds
        while True:
            self._wake.wait(delay)
            self._wake.clear()
            try:
                self.scan_all()
            except Exception as err:
                self._report_error(_sanitize_error(err))
            with self._lock:
                if self._stopped or not self._has_background_work_locked():
                    self._thread = None
                    return
                now = time.monotonic()
                delay = self._poll_seconds
                for channel in self._channels.values():
                    if channel.active and channel.next_verify_at:
                        delay = min(delay, max(0.0, channel.next_verify_at - now))

    def open_channel(self, project_root, room_id, call_id, temp_root, *, settings=None, stale_seconds=None):
        if not project_root or not temp_root:
            return None
        resolved_project = Path(project_root).resolve()
        resolved_temp = fileio.resolve_in_root(
            resolved_project,
            temp_root,
            link_error=server_text(settings, "managed_program_request_link_forbidden"),
            outside_error=server_text(settings, "managed_program_request_path_outside"),
        )
        parent = runtime_paths.program_requests_dir(resolved_temp)
        if fileio.is_link(parent):
            raise ValueError(server_text(settings, "managed_program_request_link_forbidden"))
        channel_id = uuid.uuid4().hex
        folder = parent / runtime_paths.short_id(channel_id)
        requests_dir = folder / "requests"
        responses_dir = folder / "responses"
        requests_dir.mkdir(parents=True, exist_ok=True)
        responses_dir.mkdir(parents=True, exist_ok=True)
        with self._lock:
            active = not self._stopped and not self.manager.closing
            channel = ProgramRequestChannel(
                channel_id=channel_id,
                call_id=str(call_id or ""),
                project_root=str(resolved_project),
                room_id=str(room_id or ""),
                temp_root=resolved_temp,
                requests_parent=parent,
                folder=folder,
                requests_dir=requests_dir,
                responses_dir=responses_dir,
                created_at_utc=float(self._clock()),
                stale_seconds=float(self._stale_seconds if stale_seconds is None else stale_seconds),
                settings=settings,
                active=active,
            )
            if active:
                self._channels[channel_id] = channel
                self._ensure_thread_locked()
        return channel if active else None

    def _release_channel_locked(self, channel_id: str) -> None:
        self._channels.pop(channel_id, None)
        stale_keys = [key for key, item in self._pending_responses.items() if key[0] == channel_id]
        for key in stale_keys:
            self._pending_responses.pop(key, None)

    def close_channel(self, channel_id):
        with self._lock:
            channel = self._channels.get(str(channel_id or ""))
            if channel is None:
                return
            channel.active = False
        try:
            with channel.scan_lock:
                try:
                    self._scan_channel_locked(channel, closing=True)
                except Exception as err:
                    self._report_error(_sanitize_error(err))
                self.retry_pending_responses(channel_id=channel.channel_id, force=True)
        finally:
            with channel.save_lock:
                with self._lock:
                    channel.closed = True
                    self._release_channel_locked(channel.channel_id)
            self._wake.set()

    def resume_after_shutdown(self):
        with self._lock:
            self._stopped = False

    def close_all(self):
        with self._lock:
            self._stopped = True
            channels = list(self._channels.values())
            for channel in channels:
                channel.active = False
        for channel in channels:
            with channel.scan_lock:
                try:
                    self._scan_channel_locked(channel, closing=True)
                except Exception as err:
                    self._report_error(_sanitize_error(err))
        self.retry_pending_responses(force=True)
        for channel in channels:
            with channel.save_lock:
                with self._lock:
                    channel.closed = True
                    self._release_channel_locked(channel.channel_id)
        with self._lock:
            self._pending_responses.clear()
        self._wake.set()

    def list_requests(self) -> list[dict]:
        with self._lock:
            return [dict(item) for item in self._history]

    def list_programs(self) -> list[dict]:
        return self.manager.list_programs()

    def stop_program(self, program_id, *, timeout=5.0, settings=None) -> dict:
        result = self.manager.stop(program_id, timeout=timeout, settings=settings)
        self._notify()
        return result

    def scan_all(self):
        with self._lock:
            channels = [ch for ch in self._channels.values() if ch.active]
        for channel in channels:
            try:
                self._scan_channel(channel, closing=False)
            except Exception as err:
                self._report_error(_sanitize_error(err))
        try:
            self.retry_pending_responses()
        except Exception as err:
            self._report_error(_sanitize_error(err))

    def _upsert_history_locked(self, key: tuple[str, str], item: dict):
        saved = dict(item)
        existing = self._history_by_key.get(key)
        if existing is not None:
            existing.clear()
            existing.update(saved)
            return
        self._history_by_key[key] = saved
        self._history.append(saved)
        if len(self._history) > MAX_HISTORY_ITEMS:
            removed = self._history[:-MAX_HISTORY_ITEMS]
            del self._history[:-MAX_HISTORY_ITEMS]
            for old in removed:
                old_key = next((k for k, v in self._history_by_key.items() if v is old), None)
                if old_key is not None:
                    self._history_by_key.pop(old_key, None)

    def _mark_tampered_locked(self, channel: ProgramRequestChannel, message: str, *, overwrite: bool = False) -> bool:
        already = channel.tamper_error is not None
        if overwrite or not already:
            channel.tamper_error = message
        channel.active = False
        return not already

    def _verify_or_reject(
        self,
        channel: ProgramRequestChannel,
        base: dict,
        *,
        targets: tuple[Path, ...] | None = None,
    ) -> dict | None:
        try:
            _verify_channel_dirs(channel, channel.settings, targets=targets)
        except ValueError as err:
            message = _sanitize_error(err)
            with self._lock:
                should_report = self._mark_tampered_locked(channel, message, overwrite=False)
            if should_report:
                self._report_error(message)
            return _fail(base, REQUEST_REJECTED, message)
        return None

    def _record_tamper(self, channel: ProgramRequestChannel, message: str, *, entry_name: str = "<channel>"):
        request_id = Path(entry_name).stem if entry_name != "<channel>" else channel.channel_id
        with self._lock:
            should_report = self._mark_tampered_locked(channel, message, overwrite=True)
            key = (channel.channel_id, entry_name)
            entry = dict(
                self._base_response(channel, entry_name, request_id),
                status=REQUEST_REJECTED,
                ok=False,
                reused=False,
                error=message,
                response_saved=False,
                response_save_error=message,
            )
            self._upsert_history_locked(key, entry)
        self._notify()
        if should_report:
            self._report_error(message)

    def _attempt_save_response(self, pending: _PendingResponse) -> bool:
        channel = pending.channel
        settings = channel.settings
        with channel.save_lock:
            return self._attempt_save_response_locked(pending, channel, settings)

    def _attempt_save_response_locked(self, pending: _PendingResponse, channel: ProgramRequestChannel, settings) -> bool:
        try:
            _verify_channel_dirs(channel, settings, targets=(channel.responses_dir,))
        except ValueError as err:
            error_text = _sanitize_error(err)
            _note_save_failure(pending, error_text)
            pending.blocked = True
            should_report = False
            with self._lock:
                first_tamper = self._mark_tampered_locked(channel, error_text, overwrite=False)
                self._pending_responses.pop(pending.key, None)
                self._upsert_history_locked(pending.key, pending.response)
                if first_tamper and not pending.notified:
                    pending.notified = True
                    should_report = True
            self._notify()
            if should_report:
                self._report_error(error_text)
            return False

        target = _response_path(channel.responses_dir, pending.entry_name)
        try:
            if fileio.is_link(target):
                raise ValueError(server_text(settings, "managed_program_request_link_forbidden"))
            if not target.resolve().is_relative_to(channel.responses_dir.resolve()):
                raise ValueError(server_text(settings, "managed_program_request_path_outside"))
        except (OSError, ValueError) as err:
            error_text = _sanitize_error(err)
            _note_save_failure(pending, error_text)
            pending.blocked = True
            should_report = False
            with self._lock:
                self._pending_responses.pop(pending.key, None)
                self._upsert_history_locked(pending.key, pending.response)
                if not pending.notified:
                    pending.notified = True
                    should_report = True
            self._notify()
            if should_report:
                self._report_error(error_text)
            return False

        payload = {
            k: v for k, v in pending.response.items()
            if k not in ("response_saved", "response_save_attempts", "response_save_error")
        }
        try:
            fileio.atomic_json(target, payload)
        except OSError as err:
            error_text = _sanitize_error(err)
            _note_save_failure(pending, error_text)
            pending.next_retry_at = time.monotonic() + self._save_retry_seconds
            exhausted = pending.attempts >= self._max_save_attempts
            pending.exhausted = exhausted
            should_report = False
            with self._lock:
                if channel.closed or self._stopped:
                    self._pending_responses.pop(pending.key, None)
                else:
                    self._pending_responses[pending.key] = pending
                self._upsert_history_locked(pending.key, pending.response)
                if not exhausted and not channel.closed and not self._stopped:
                    self._ensure_thread_locked()
                if exhausted and not pending.notified:
                    pending.notified = True
                    should_report = True
            self._notify()
            if should_report:
                self._report_error(server_text(
                    settings,
                    "managed_program_request_response_save_failed",
                    file=pending.entry_name,
                    detail=error_text,
                ))
            return False

        pending.attempts += 1
        pending.last_error = ""
        pending.response["response_saved"] = True
        pending.response["response_save_attempts"] = pending.attempts
        pending.response.pop("response_save_error", None)
        with self._lock:
            self._pending_responses.pop(pending.key, None)
            self._upsert_history_locked(pending.key, pending.response)
        self._notify()
        return True

    def retry_pending_responses(self, *, channel_id: str | None = None, force: bool = False) -> int:
        now_mono = time.monotonic()
        with self._lock:
            items = [
                item for item in self._pending_responses.values()
                if not item.blocked
                and (channel_id is None or item.channel.channel_id == channel_id)
                and (force or (not item.exhausted and now_mono >= item.next_retry_at))
            ]
        saved = 0
        for item in items:
            if force and item.exhausted:
                item.exhausted = False
            try:
                if self._attempt_save_response(item):
                    saved += 1
            except Exception as err:
                self._report_error(_sanitize_error(err))
        return saved

    def _record_response(self, channel: ProgramRequestChannel, entry_name: str, response: dict):
        pending = _PendingResponse(
            key=(channel.channel_id, entry_name),
            channel=channel,
            entry_name=entry_name,
            response=dict(response),
        )
        try:
            self._attempt_save_response(pending)
        except Exception as err:
            error_text = _sanitize_error(err)
            _note_save_failure(pending, error_text)
            with self._lock:
                self._upsert_history_locked(pending.key, pending.response)
            self._notify()
            self._report_error(error_text)

    def _base_response(self, channel: ProgramRequestChannel, file_name: str, request_id: str | None):
        return {
            "request_id": request_id or Path(file_name).stem,
            "file": file_name,
            "call_id": channel.call_id,
            "project_root": channel.project_root,
            "room_id": channel.room_id,
            "processed_at": now_iso(),
        }

    def _scan_channel(self, channel: ProgramRequestChannel, *, closing: bool) -> int:
        with channel.scan_lock:
            return self._scan_channel_locked(channel, closing=closing)

    def _scan_channel_locked(self, channel: ProgramRequestChannel, *, closing: bool) -> int:
        try:
            entries = [entry for entry in channel.requests_dir.iterdir()
                       if entry.suffix.lower() == ".json" and entry.name not in channel.seen_files]
        except OSError:
            entries = []
        now = time.monotonic()
        if not entries and not closing and now < channel.next_verify_at:
            return 0
        try:
            _verify_channel_dirs(channel, channel.settings)
        except ValueError as err:
            self._record_tamper(channel, _sanitize_error(err))
            return 0
        channel.next_verify_at = now + IDLE_VERIFY_SECONDS
        processed = 0
        for entry in sorted(entries, key=lambda p: p.name):
            name = entry.name
            with self._lock:
                channel.seen_files.add(name)
            try:
                _verify_channel_dirs(channel, channel.settings)
            except ValueError as err:
                self._record_tamper(channel, _sanitize_error(err), entry_name=name)
                return processed
            try:
                already_responded = _response_path(channel.responses_dir, name).exists()
            except OSError as err:
                base = self._base_response(channel, name, None)
                self._record_response(channel, name, _fail(base, REQUEST_FAILED, _sanitize_error(err)))
                processed += 1
                continue
            if already_responded:
                continue
            processed += 1
            try:
                response = self._process_entry(channel, entry, closing=closing, verify_channel=False)
            except Exception as err:
                base = self._base_response(channel, name, None)
                response = _fail(base, REQUEST_FAILED, _sanitize_error(err))
            self._record_response(channel, name, response)
        return processed

    def _validate_target_and_timing(
        self,
        channel: ProgramRequestChannel,
        parsed: dict,
        stat_info,
        base: dict,
        settings,
        *,
        closing: bool,
    ):
        if closing or not channel.active:
            return None, _fail(base, REQUEST_EXPIRED, server_text(settings, "managed_program_request_channel_closed"))

        now_ts = float(self._clock())
        created_ts = parsed["created_ts"]
        if created_ts is not None:
            if created_ts < channel.created_at_utc - DEFAULT_CLOCK_SKEW_SECONDS or now_ts - created_ts > channel.stale_seconds:
                return None, _fail(base, REQUEST_EXPIRED, server_text(settings, "managed_program_request_expired"))
        elif stat_info.st_mtime < channel.created_at_utc - DEFAULT_CLOCK_SKEW_SECONDS or now_ts - stat_info.st_mtime > channel.stale_seconds:
            return None, _fail(base, REQUEST_EXPIRED, server_text(settings, "managed_program_request_expired"))

        project_path = Path(channel.project_root).resolve()
        try:
            raw_exe, resolved_exe = _resolve_request_executable(parsed["executable"], project_path, settings)
            cwd_mode, resolved_cwd = _resolve_request_cwd(parsed["cwd"], parsed["cwd_mode"], resolved_exe, project_path, settings)
            _validate_batch_safety(raw_exe, resolved_exe, parsed["args"], settings)
        except ValueError as err:
            return None, _fail_from_error(base, err)

        base.update(
            executable=resolved_exe,
            args=list(parsed["args"]),
            cwd=resolved_cwd,
            cwd_mode=cwd_mode,
        )
        return (project_path, raw_exe, resolved_exe, cwd_mode, resolved_cwd), None

    def _process_entry(
        self,
        channel: ProgramRequestChannel,
        entry: Path,
        *,
        closing: bool,
        verify_channel: bool = True,
    ) -> dict:
        settings = channel.settings
        base = self._base_response(channel, entry.name, None)
        if verify_channel:
            rejected = self._verify_or_reject(channel, base)
            if rejected is not None:
                return rejected

        data, stat_info, read_error = _read_request_data(channel, entry, base, settings)
        if read_error is not None:
            return read_error

        try:
            parsed = _validate_request_payload(data, settings)
        except ValueError as err:
            return _fail_from_error(base, err)

        request_id = parsed["request_id"] or Path(entry.name).stem
        base["request_id"] = request_id
        base["purpose"] = parsed["purpose"]
        if parsed["name"]:
            base["name"] = parsed["name"]
        with self._lock:
            if request_id in channel.seen_request_ids:
                return dict(
                    base,
                    status=REQUEST_DUPLICATE,
                    ok=False,
                    reused=True,
                    error=server_text(settings, "managed_program_request_duplicate_id", request_id=request_id),
                )
            channel.seen_request_ids.add(request_id)

        target, target_error = self._validate_target_and_timing(
            channel, parsed, stat_info, base, settings, closing=closing,
        )
        if target_error is not None:
            return target_error
        project_path, raw_exe, resolved_exe, cwd_mode, resolved_cwd = target

        if not channel.active or self.manager.closing:
            return _fail(base, REQUEST_CANCELLED, server_text(settings, "managed_program_request_channel_closed"))

        rejected = self._verify_or_reject(channel, base)
        if rejected is not None:
            return rejected

        try:
            fresh_exe = _revalidate_target(raw_exe, resolved_exe, resolved_cwd, cwd_mode, project_path, settings)
            _validate_batch_safety(raw_exe, fresh_exe, parsed["args"], settings)
        except ValueError as err:
            return _fail_from_error(base, err, default_status=REQUEST_CANCELLED)

        result = self.manager.start(
            resolved_exe,
            parsed["args"],
            cwd=resolved_cwd,
            project_root=channel.project_root,
            room_id=channel.room_id,
            name=parsed["name"],
            purpose=parsed["purpose"],
            settings=settings,
        )
        if result.get("ok"):
            status = REQUEST_DUPLICATE if result.get("reused") else REQUEST_STARTED
            return dict(
                base,
                status=status,
                ok=True,
                reused=bool(result.get("reused")),
                program=result.get("program"),
            )
        return dict(
            base,
            status=REQUEST_FAILED,
            ok=False,
            reused=bool(result.get("reused")),
            error=_sanitize_error(result.get("error")),
            **({"program": result["program"]} if result.get("program") else {}),
        )
