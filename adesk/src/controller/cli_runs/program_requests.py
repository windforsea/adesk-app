from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import threading
import time
import uuid

from ... import fileio
from ...cli_runner.managed_programs import has_control_chars, has_secret_arg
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
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_URL_CREDENTIAL_RE = re.compile(r"[a-zA-Z][a-zA-Z0-9+.-]*://[^/\s:@]+:[^/\s@]+@")


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


def _norm_path(value):
    return os.path.normcase(str(Path(value).resolve()))


def _sanitize_error(value):
    text = str(value or "").strip()
    if not text:
        return ""
    return _URL_CREDENTIAL_RE.sub("<redacted>@", text)


def _has_link_component(path: Path, *, stop_at: Path | None = None) -> bool:
    current = path
    while True:
        try:
            if fileio.is_link(current):
                return True
        except OSError:
            return True
        if stop_at is not None and current == stop_at:
            break
        parent = current.parent
        if parent == current:
            break
        current = parent
    return False


def _has_link_between(base: Path, target: Path) -> bool:
    if not target.is_relative_to(base):
        return False
    current = target
    while True:
        if current == base:
            break
        try:
            if fileio.is_link(current):
                return True
        except OSError:
            return True
        parent = current.parent
        if parent == current:
            break
        current = parent
    return False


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
    if fileio.is_link(candidate):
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
        if _has_link_component(candidate):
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
    else:
        if _has_link_component(candidate):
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
    if _has_link_component(cwd_path):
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
    tamper_error: str | None = None
    seen_files: set[str] = field(default_factory=set)
    seen_request_ids: set[str] = field(default_factory=set)
    scan_lock: threading.Lock = field(default_factory=threading.Lock)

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


def _verify_channel_path(channel: ProgramRequestChannel, target_dir: Path, settings) -> None:
    project_path = Path(channel.project_root)
    temp_path = channel.temp_root
    parent_path = channel.requests_parent
    folder_path = channel.folder
    chain = (project_path, temp_path, parent_path, folder_path, target_dir)
    for part in chain:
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
        resolved_target = target_dir.resolve()
    except OSError as err:
        raise ValueError(server_text(settings, "managed_program_request_folder_tampered", detail=_sanitize_error(err))) from err
    if os.path.normcase(str(resolved_project)) != os.path.normcase(channel.project_root):
        raise ValueError(server_text(settings, "managed_program_request_folder_tampered", detail=str(project_path)))
    if (os.path.normcase(str(resolved_temp)) != os.path.normcase(str(temp_path))
            or not resolved_temp.is_relative_to(resolved_project)):
        raise ValueError(server_text(settings, "managed_program_request_folder_tampered", detail=str(temp_path)))
    if (os.path.normcase(str(resolved_parent)) != os.path.normcase(str(parent_path))
            or not resolved_parent.is_relative_to(resolved_temp)):
        raise ValueError(server_text(settings, "managed_program_request_folder_tampered", detail=str(parent_path)))
    if (os.path.normcase(str(resolved_folder)) != os.path.normcase(str(folder_path))
            or not resolved_folder.is_relative_to(resolved_parent)):
        raise ValueError(server_text(settings, "managed_program_request_folder_tampered", detail=str(folder_path)))
    if (os.path.normcase(str(resolved_target)) != os.path.normcase(str(target_dir))
            or not resolved_target.is_relative_to(resolved_folder)):
        raise ValueError(server_text(settings, "managed_program_request_folder_tampered", detail=str(target_dir)))


def format_channel_prompt_line(channel: ProgramRequestChannel | None) -> str:
    if channel is None or not channel.active:
        return ""
    return (
        f"상주 프로그램 실행 요청 폴더: {channel.requests_dir} "
        f"(UTF-8 JSON 원자 게시, 응답 폴더: {channel.responses_dir})"
    )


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
        callback = self._on_change
        if callback is not None:
            try:
                callback()
            except Exception:
                pass

    def _report_error(self, message: str):
        callback = self._on_error
        if callback is not None and message:
            try:
                callback(message)
            except Exception:
                pass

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
        while True:
            self._wake.wait(self._poll_seconds)
            self._wake.clear()
            self.scan_all()
            with self._lock:
                if self._stopped or not self._has_background_work_locked():
                    self._thread = None
                    return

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
        parent = resolved_temp / "program_requests"
        if fileio.is_link(parent):
            raise ValueError(server_text(settings, "managed_program_request_link_forbidden"))
        channel_id = uuid.uuid4().hex
        folder = parent / channel_id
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

    def close_channel(self, channel_id):
        with self._lock:
            channel = self._channels.get(str(channel_id or ""))
            if channel is None:
                return
            channel.active = False
        self._scan_channel(channel, closing=True)
        self.retry_pending_responses(channel_id=channel.channel_id, force=True)
        with self._lock:
            self._channels.pop(channel.channel_id, None)
        self._wake.set()

    def close_all(self):
        with self._lock:
            self._stopped = True
            channels = list(self._channels.values())
            for channel in channels:
                channel.active = False
        for channel in channels:
            self._scan_channel(channel, closing=True)
        self.retry_pending_responses(force=True)
        with self._lock:
            self._channels.clear()
        self._wake.set()

    def list_requests(self) -> list[dict]:
        with self._lock:
            return [dict(item) for item in self._history]

    def active_channel_count(self) -> int:
        with self._lock:
            return sum(1 for ch in self._channels.values() if ch.active)

    def pending_response_count(self) -> int:
        with self._lock:
            return sum(1 for item in self._pending_responses.values() if not item.blocked and not item.exhausted)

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
            self._scan_channel(channel, closing=False)
        self.retry_pending_responses()

    def scan_channel(self, channel_id):
        with self._lock:
            channel = self._channels.get(str(channel_id or ""))
        if channel is None:
            return 0
        count = self._scan_channel(channel, closing=not channel.active)
        self.retry_pending_responses(channel_id=channel.channel_id)
        return count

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

    def _record_tamper(self, channel: ProgramRequestChannel, message: str, *, entry_name: str = "<channel>"):
        with self._lock:
            already = channel.tamper_error is not None
            channel.tamper_error = message
            channel.active = False
            key = (channel.channel_id, entry_name)
            entry = {
                "request_id": Path(entry_name).stem if entry_name != "<channel>" else channel.channel_id,
                "file": entry_name,
                "call_id": channel.call_id,
                "project_root": channel.project_root,
                "room_id": channel.room_id,
                "processed_at": _now_iso(),
                "status": REQUEST_REJECTED,
                "ok": False,
                "reused": False,
                "error": message,
                "response_saved": False,
                "response_save_error": message,
            }
            self._upsert_history_locked(key, entry)
        self._notify()
        if not already:
            self._report_error(message)

    def _attempt_save_response(self, pending: _PendingResponse) -> bool:
        channel = pending.channel
        settings = channel.settings
        try:
            _verify_channel_path(channel, channel.responses_dir, settings)
        except ValueError as err:
            error_text = _sanitize_error(err)
            pending.attempts += 1
            pending.last_error = error_text
            pending.blocked = True
            pending.response["response_saved"] = False
            pending.response["response_save_attempts"] = pending.attempts
            pending.response["response_save_error"] = error_text
            with self._lock:
                already = channel.tamper_error is not None
                channel.tamper_error = channel.tamper_error or error_text
                channel.active = False
                self._upsert_history_locked(pending.key, pending.response)
            self._notify()
            if not already and not pending.notified:
                pending.notified = True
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
            pending.attempts += 1
            pending.last_error = error_text
            pending.blocked = True
            pending.response["response_saved"] = False
            pending.response["response_save_attempts"] = pending.attempts
            pending.response["response_save_error"] = error_text
            with self._lock:
                self._upsert_history_locked(pending.key, pending.response)
            self._notify()
            if not pending.notified:
                pending.notified = True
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
            pending.attempts += 1
            pending.last_error = error_text
            pending.next_retry_at = time.monotonic() + self._save_retry_seconds
            pending.response["response_saved"] = False
            pending.response["response_save_attempts"] = pending.attempts
            pending.response["response_save_error"] = error_text
            exhausted = pending.attempts >= self._max_save_attempts
            pending.exhausted = exhausted
            with self._lock:
                self._pending_responses[pending.key] = pending
                self._upsert_history_locked(pending.key, pending.response)
                if not exhausted and not self._stopped:
                    self._ensure_thread_locked()
            self._notify()
            if exhausted and not pending.notified:
                pending.notified = True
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
            if self._attempt_save_response(item):
                saved += 1
        return saved

    def _record_response(self, channel: ProgramRequestChannel, entry_name: str, response: dict):
        pending = _PendingResponse(
            key=(channel.channel_id, entry_name),
            channel=channel,
            entry_name=entry_name,
            response=dict(response),
        )
        self._attempt_save_response(pending)

    def _base_response(self, channel: ProgramRequestChannel, file_name: str, request_id: str | None):
        return {
            "request_id": request_id or Path(file_name).stem,
            "file": file_name,
            "call_id": channel.call_id,
            "project_root": channel.project_root,
            "room_id": channel.room_id,
            "processed_at": _now_iso(),
        }

    def _scan_channel(self, channel: ProgramRequestChannel, *, closing: bool) -> int:
        with channel.scan_lock:
            return self._scan_channel_locked(channel, closing=closing)

    def _scan_channel_locked(self, channel: ProgramRequestChannel, *, closing: bool) -> int:
        try:
            _verify_channel_path(channel, channel.requests_dir, channel.settings)
            _verify_channel_path(channel, channel.responses_dir, channel.settings)
        except ValueError as err:
            self._record_tamper(channel, _sanitize_error(err))
            return 0
        requests_dir = channel.requests_dir
        if not requests_dir.is_dir():
            return 0
        try:
            entries = sorted(requests_dir.iterdir(), key=lambda p: p.name)
        except OSError:
            return 0
        processed = 0
        for entry in entries:
            if entry.suffix.lower() != ".json":
                continue
            name = entry.name
            with self._lock:
                if name in channel.seen_files:
                    continue
                channel.seen_files.add(name)
            try:
                _verify_channel_path(channel, channel.requests_dir, channel.settings)
                _verify_channel_path(channel, channel.responses_dir, channel.settings)
            except ValueError as err:
                self._record_tamper(channel, _sanitize_error(err), entry_name=name)
                return processed
            resp_file = _response_path(channel.responses_dir, name)
            if resp_file.exists():
                continue
            processed += 1
            response = self._process_entry(channel, entry, closing=closing)
            self._record_response(channel, name, response)
        return processed

    def _process_entry(self, channel: ProgramRequestChannel, entry: Path, *, closing: bool) -> dict:
        settings = channel.settings
        base = self._base_response(channel, entry.name, None)
        try:
            _verify_channel_path(channel, channel.requests_dir, settings)
            _verify_channel_path(channel, channel.responses_dir, settings)
        except ValueError as err:
            message = _sanitize_error(err)
            with self._lock:
                already = channel.tamper_error is not None
                channel.tamper_error = channel.tamper_error or message
                channel.active = False
            if not already:
                self._report_error(message)
            return dict(base, status=REQUEST_REJECTED, ok=False, reused=False, error=message)
        if fileio.is_link(entry):
            return dict(base, status=REQUEST_REJECTED, ok=False, reused=False,
                        error=server_text(settings, "managed_program_request_link_forbidden"))
        try:
            resolved_dir = channel.requests_dir.resolve()
            resolved_entry = entry.resolve()
        except OSError:
            return dict(base, status=REQUEST_INVALID, ok=False, reused=False,
                        error=server_text(settings, "managed_program_request_invalid_json"))
        if not resolved_entry.is_relative_to(resolved_dir):
            return dict(base, status=REQUEST_REJECTED, ok=False, reused=False,
                        error=server_text(settings, "managed_program_request_path_outside"))
        if not resolved_entry.is_file():
            return dict(base, status=REQUEST_INVALID, ok=False, reused=False,
                        error=server_text(settings, "managed_program_request_invalid_json"))
        try:
            stat_info = resolved_entry.stat()
        except OSError:
            return dict(base, status=REQUEST_INVALID, ok=False, reused=False,
                        error=server_text(settings, "managed_program_request_invalid_json"))
        if stat_info.st_size > MAX_REQUEST_BYTES:
            return dict(base, status=REQUEST_INVALID, ok=False, reused=False,
                        error=server_text(settings, "managed_program_request_too_large"))
        try:
            raw_bytes = resolved_entry.read_bytes()
            text = raw_bytes.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            return dict(base, status=REQUEST_INVALID, ok=False, reused=False,
                        error=server_text(settings, "managed_program_request_invalid_encoding"))
        except OSError:
            return dict(base, status=REQUEST_INVALID, ok=False, reused=False,
                        error=server_text(settings, "managed_program_request_invalid_json"))
        try:
            data = json.loads(text)
        except ValueError:
            return dict(base, status=REQUEST_INVALID, ok=False, reused=False,
                        error=server_text(settings, "managed_program_request_invalid_json"))

        try:
            parsed = _validate_request_payload(data, settings)
        except ValueError as err:
            if len(err.args) == 2:
                return dict(base, status=err.args[0], ok=False, reused=False, error=_sanitize_error(err.args[1]))
            return dict(base, status=REQUEST_INVALID, ok=False, reused=False, error=_sanitize_error(err))

        request_id = parsed["request_id"] or Path(entry.name).stem
        base["request_id"] = request_id
        base["purpose"] = parsed["purpose"]
        if parsed["name"]:
            base["name"] = parsed["name"]
        with self._lock:
            if request_id in channel.seen_request_ids:
                return dict(base, status=REQUEST_DUPLICATE, ok=False, reused=True,
                            error=server_text(settings, "managed_program_request_duplicate_id", request_id=request_id))
            channel.seen_request_ids.add(request_id)

        if closing or not channel.active:
            return dict(base, status=REQUEST_EXPIRED, ok=False, reused=False,
                        error=server_text(settings, "managed_program_request_channel_closed"))

        now_ts = float(self._clock())
        created_ts = parsed["created_ts"]
        if created_ts is not None:
            if created_ts < channel.created_at_utc - DEFAULT_CLOCK_SKEW_SECONDS or now_ts - created_ts > channel.stale_seconds:
                return dict(base, status=REQUEST_EXPIRED, ok=False, reused=False,
                            error=server_text(settings, "managed_program_request_expired"))
        elif stat_info.st_mtime < channel.created_at_utc - DEFAULT_CLOCK_SKEW_SECONDS or now_ts - stat_info.st_mtime > channel.stale_seconds:
            return dict(base, status=REQUEST_EXPIRED, ok=False, reused=False,
                        error=server_text(settings, "managed_program_request_expired"))

        project_path = Path(channel.project_root).resolve()
        try:
            raw_exe, resolved_exe = _resolve_request_executable(parsed["executable"], project_path, settings)
            cwd_mode, resolved_cwd = _resolve_request_cwd(parsed["cwd"], parsed["cwd_mode"], resolved_exe, project_path, settings)
        except ValueError as err:
            if len(err.args) == 2:
                return dict(base, status=err.args[0], ok=False, reused=False, error=_sanitize_error(err.args[1]))
            return dict(base, status=REQUEST_INVALID, ok=False, reused=False, error=_sanitize_error(err))

        base.update(
            executable=resolved_exe,
            args=list(parsed["args"]),
            cwd=resolved_cwd,
            cwd_mode=cwd_mode,
        )

        if not channel.active or self.manager.closing:
            return dict(base, status=REQUEST_CANCELLED, ok=False, reused=False,
                        error=server_text(settings, "managed_program_request_channel_closed"))

        try:
            _verify_channel_path(channel, channel.requests_dir, settings)
            _verify_channel_path(channel, channel.responses_dir, settings)
        except ValueError as err:
            message = _sanitize_error(err)
            with self._lock:
                already = channel.tamper_error is not None
                channel.tamper_error = channel.tamper_error or message
                channel.active = False
            if not already:
                self._report_error(message)
            return dict(base, status=REQUEST_REJECTED, ok=False, reused=False, error=message)

        try:
            _revalidate_target(raw_exe, resolved_exe, resolved_cwd, cwd_mode, project_path, settings)
        except ValueError as err:
            status = err.args[0] if len(err.args) == 2 else REQUEST_CANCELLED
            message = err.args[1] if len(err.args) == 2 else str(err)
            return dict(base, status=status, ok=False, reused=False, error=_sanitize_error(message))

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
