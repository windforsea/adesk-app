from __future__ import annotations

from datetime import datetime
import os
from pathlib import Path
import re
import shutil
import threading

from ... import fileio
from ...cli_runner.managed_programs import call_quietly, has_control_chars, has_secret_arg
from ...texts import server_text
from .request_channels import (
    DEFAULT_KIND,
    REQUEST_FAILED,
    REQUEST_INVALID,
    REQUEST_REJECTED,
    RequestChannel,
    RequestChannelCoordinator,
    RequestItem,
    fail_response,
    has_link_between,
    has_link_in_chain,
    sanitize_request_error,
)


REQUEST_STARTED = "started"
REQUEST_DUPLICATE = "duplicate"
REQUEST_CANCELLED = "cancelled"
REQUEST_EXPIRED = "expired"

CWD_MODE_PROJECT = "project"
CWD_MODE_EXECUTABLE_DIR = "executable_dir"
CWD_MODES = frozenset((CWD_MODE_PROJECT, CWD_MODE_EXECUTABLE_DIR))

DEFAULT_CLOCK_SKEW_SECONDS = 5.0
MAX_PURPOSE_CHARS = 240
MAX_NAME_CHARS = 120
MAX_HISTORY_ITEMS = 100

REQUEST_ALLOWED_KEYS = frozenset((
    "kind", "executable", "args", "cwd", "cwd_mode", "purpose", "name", "request_id", "created_at",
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


def _fail_from_error(base: dict, err: ValueError, default_status: str = REQUEST_INVALID) -> dict:
    if len(err.args) == 2:
        return fail_response(base, err.args[0], sanitize_request_error(err.args[1]))
    return fail_response(base, default_status, sanitize_request_error(err))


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
    if os.name == "nt":
        abs_candidate = Path(os.path.abspath(candidate))
        try:
            linked = fileio.is_link(candidate) or (
                abs_candidate.is_relative_to(project_root) and has_link_between(project_root, abs_candidate)
            )
        except OSError as err:
            raise ValueError(REQUEST_REJECTED, server_text(settings, "managed_program_request_executable_link", path=raw)) from err
        if linked:
            raise ValueError(REQUEST_REJECTED, server_text(settings, "managed_program_request_executable_link", path=raw))
    try:
        resolved = candidate.resolve()
    except OSError as err:
        raise ValueError(REQUEST_FAILED, server_text(settings, "managed_program_executable_missing", path=raw)) from err
    launch = resolved if os.name == "nt" else candidate.absolute()
    for path in (launch, resolved):
        name = path.name.lower()
        if name in _SHELL_EXECUTABLES or (os.name != "nt" and name in {"dash", "ash", "ksh", "fish", "csh", "tcsh"}):
            raise ValueError(REQUEST_REJECTED, server_text(settings, "managed_program_request_shell_forbidden", path=str(path)))
    if not resolved.exists() or not resolved.is_file():
        raise ValueError(REQUEST_FAILED, server_text(settings, "managed_program_executable_missing", path=raw))
    return str(launch), str(resolved)


def _resolve_request_cwd(raw_cwd, raw_mode, resolved_exe: str, project_root: Path, settings):
    if raw_mode is None:
        mode = CWD_MODE_PROJECT
    elif isinstance(raw_mode, str) and raw_mode in CWD_MODES:
        mode = raw_mode
    else:
        raise ValueError(REQUEST_INVALID, server_text(settings, "managed_program_request_cwd_mode_invalid"))

    install_dir = Path(resolved_exe).parent
    if mode == CWD_MODE_EXECUTABLE_DIR:
        if os.name != "nt" and has_link_in_chain(install_dir):
            raise ValueError(REQUEST_REJECTED, server_text(settings, "managed_program_request_cwd_link", path=str(install_dir)))
        if raw_cwd is None or (isinstance(raw_cwd, str) and not raw_cwd.strip()):
            if not install_dir.exists() or not install_dir.is_dir():
                raise ValueError(REQUEST_INVALID, server_text(settings, "managed_program_cwd_invalid", path=str(install_dir)))
            return mode, str(install_dir.resolve())
        if not isinstance(raw_cwd, str) or "\x00" in raw_cwd or has_control_chars(raw_cwd):
            raise ValueError(REQUEST_INVALID, server_text(settings, "managed_program_cwd_invalid", path=repr(raw_cwd)))
        candidate = Path(raw_cwd.strip())
        if not candidate.is_absolute():
            candidate = project_root / candidate
        if has_link_in_chain(candidate):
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
        if raw_join.is_relative_to(project_root) and has_link_between(project_root, raw_join):
            raise ValueError(REQUEST_REJECTED, server_text(settings, "managed_program_request_cwd_link", path=raw))
        candidate = abs_candidate
    elif has_link_in_chain(candidate):
        raise ValueError(REQUEST_REJECTED, server_text(settings, "managed_program_request_cwd_link", path=raw))
    try:
        resolved = candidate.resolve()
    except OSError as err:
        raise ValueError(REQUEST_INVALID, server_text(settings, "managed_program_cwd_invalid", path=raw)) from err
    if resolved.is_relative_to(project_root):
        if has_link_between(project_root, resolved):
            raise ValueError(REQUEST_REJECTED, server_text(settings, "managed_program_request_cwd_link", path=raw))
    elif _norm_path(resolved) != _norm_path(install_dir):
        raise ValueError(REQUEST_REJECTED, server_text(settings, "managed_program_request_cwd_outside", path=raw))
    if not resolved.exists() or not resolved.is_dir():
        raise ValueError(REQUEST_INVALID, server_text(settings, "managed_program_cwd_invalid", path=raw))
    return mode, str(resolved)


def _revalidate_target(raw_executable, launch_exe, checked_exe, resolved_cwd, cwd_mode, project_root, settings):
    fresh_exe, fresh_target = _resolve_request_executable(raw_executable, project_root, settings)
    if Path(fresh_target) != Path(checked_exe) or Path(fresh_exe) != Path(launch_exe):
        raise ValueError(REQUEST_CANCELLED, server_text(settings, "managed_program_request_target_changed"))
    cwd_path = Path(resolved_cwd)
    if has_link_in_chain(cwd_path):
        raise ValueError(REQUEST_CANCELLED, server_text(settings, "managed_program_request_target_changed"))
    try:
        fresh_cwd = cwd_path.resolve()
    except OSError as err:
        raise ValueError(REQUEST_CANCELLED, server_text(settings, "managed_program_request_target_changed")) from err
    if os.path.normcase(str(fresh_cwd)) != os.path.normcase(resolved_cwd) or not fresh_cwd.exists() or not fresh_cwd.is_dir():
        raise ValueError(REQUEST_CANCELLED, server_text(settings, "managed_program_request_target_changed"))
    install_dir = Path(fresh_exe).parent.resolve()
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

    kind = data.get("kind")
    if kind is not None and (not isinstance(kind, str) or kind.strip() != DEFAULT_KIND):
        raise ValueError(REQUEST_INVALID, server_text(settings, "managed_program_request_unknown_field", field="kind"))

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


class ProgramRequestCoordinator:
    def __init__(
        self,
        manager,
        *,
        channels: RequestChannelCoordinator,
        on_change=None,
    ):
        self.manager = manager
        self.channels = channels
        self._on_change = on_change
        self._lock = threading.Lock()
        self._history: list[dict] = []
        self._history_by_key: dict[tuple[str, str], dict] = {}
        self.channels.register_handler(
            DEFAULT_KIND,
            self._handle_request,
            on_update=self._record_history,
            on_tamper=self._record_history,
        )

    def _notify(self):
        call_quietly(self._on_change)

    def _record_history(self, key: tuple[str, str], item: dict):
        with self._lock:
            self._upsert_history_locked(key, item)
        self._notify()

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

    def list_requests(self) -> list[dict]:
        with self._lock:
            return [dict(item) for item in self._history]

    def list_programs(self) -> list[dict]:
        return self.manager.list_programs()

    def stop_program(self, program_id, *, timeout=5.0, settings=None) -> dict:
        result = self.manager.stop(program_id, timeout=timeout, settings=settings)
        self._notify()
        return result

    def _validate_target_and_timing(
        self,
        channel: RequestChannel,
        parsed: dict,
        stat_info,
        base: dict,
        settings,
        *,
        closing: bool,
    ):
        if closing or not channel.active:
            return None, fail_response(base, REQUEST_EXPIRED, server_text(settings, "managed_program_request_channel_closed"))

        now_ts = self.channels.now()
        created_ts = parsed["created_ts"]
        if created_ts is not None:
            if created_ts < channel.created_at_utc - DEFAULT_CLOCK_SKEW_SECONDS or now_ts - created_ts > channel.stale_seconds:
                return None, fail_response(base, REQUEST_EXPIRED, server_text(settings, "managed_program_request_expired"))
        elif stat_info.st_mtime < channel.created_at_utc - DEFAULT_CLOCK_SKEW_SECONDS or now_ts - stat_info.st_mtime > channel.stale_seconds:
            return None, fail_response(base, REQUEST_EXPIRED, server_text(settings, "managed_program_request_expired"))

        project_path = Path(channel.project_root).resolve()
        try:
            launch_exe, checked_exe = _resolve_request_executable(parsed["executable"], project_path, settings)
            cwd_mode, resolved_cwd = _resolve_request_cwd(parsed["cwd"], parsed["cwd_mode"], launch_exe, project_path, settings)
            _validate_batch_safety(parsed["executable"].strip(), launch_exe, parsed["args"], settings)
        except ValueError as err:
            return None, _fail_from_error(base, err)

        base.update(
            executable=launch_exe,
            args=list(parsed["args"]),
            cwd=resolved_cwd,
            cwd_mode=cwd_mode,
        )
        return (project_path, launch_exe, checked_exe, cwd_mode, resolved_cwd), None

    def _handle_request(self, item: RequestItem) -> dict:
        channel = item.channel
        settings = channel.settings
        base = item.base

        try:
            parsed = _validate_request_payload(item.data, settings)
        except ValueError as err:
            return _fail_from_error(base, err)

        request_id = parsed["request_id"] or Path(item.entry.name).stem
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
            channel, parsed, item.stat_info, base, settings, closing=item.closing,
        )
        if target_error is not None:
            return target_error
        project_path, launch_exe, checked_exe, cwd_mode, resolved_cwd = target

        if not channel.active or self.manager.closing:
            return fail_response(base, REQUEST_CANCELLED, server_text(settings, "managed_program_request_channel_closed"))

        tamper_error = self.channels.verify_channel(channel)
        if tamper_error is not None:
            return fail_response(base, REQUEST_REJECTED, tamper_error)

        try:
            raw_exe = parsed["executable"].strip()
            fresh_exe = _revalidate_target(raw_exe, launch_exe, checked_exe, resolved_cwd, cwd_mode, project_path, settings)
            _validate_batch_safety(raw_exe, fresh_exe, parsed["args"], settings)
        except ValueError as err:
            return _fail_from_error(base, err, default_status=REQUEST_CANCELLED)

        result = self.manager.start(
            fresh_exe,
            parsed["args"],
            checked_exe=checked_exe,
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
            error=sanitize_request_error(result.get("error")),
            **({"program": result["program"]} if result.get("program") else {}),
        )
