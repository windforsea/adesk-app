from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import threading
import time
from typing import Callable
import uuid

from ... import fileio
from ...cli_runner.managed_programs import call_quietly, now_iso, sanitize_error
from ...conversation.prompt_files import render_prompt
from ...storage import runtime_paths
from ...texts import server_text


REQUEST_REJECTED = "rejected"
REQUEST_INVALID = "invalid"
REQUEST_FAILED = "failed"

DEFAULT_KIND = "program"
DEFAULT_POLL_SECONDS = 0.1
IDLE_VERIFY_SECONDS = 1.0
DEFAULT_STALE_SECONDS = 300.0
MAX_REQUEST_BYTES = 64 * 1024
DEFAULT_SAVE_RETRY_SECONDS = 0.2
DEFAULT_MAX_SAVE_ATTEMPTS = 5


def sanitize_request_error(value) -> str:
    return sanitize_error(value, empty_fallback="")


def fail_response(base: dict, status: str, error: str) -> dict:
    return dict(base, status=status, ok=False, reused=False, error=error)


def has_link_in_chain(target: Path, *, stop_at: Path | None = None, exclude_stop: bool = False) -> bool:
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


def has_link_between(base: Path, target: Path) -> bool:
    if not target.is_relative_to(base):
        return False
    return has_link_in_chain(target, stop_at=base, exclude_stop=True)


def _response_path(responses_dir: Path, request_name: str) -> Path:
    stem = Path(request_name).stem
    return responses_dir / f"{stem}.response.json"


def _resolve_request_kind(data) -> tuple[str | None, bool]:
    if not isinstance(data, dict):
        return DEFAULT_KIND, True
    if "kind" not in data or data["kind"] is None:
        return DEFAULT_KIND, True
    raw = data["kind"]
    if not isinstance(raw, str) or not raw.strip():
        return None, False
    return raw.strip(), True


@dataclass
class RequestChannel:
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
class RequestItem:
    channel: RequestChannel
    entry: Path
    data: object
    stat_info: object
    base: dict
    kind: str
    closing: bool
    respond: Callable[[dict], bool]


@dataclass
class RequestHandler:
    handle: Callable[[RequestItem], dict | None]
    on_update: Callable[[tuple[str, str], dict], None] | None = None
    on_tamper: Callable[[tuple[str, str], dict], None] | None = None


@dataclass
class _PendingResponse:
    key: tuple[str, str]
    channel: RequestChannel
    entry_name: str
    response: dict
    kind: str = DEFAULT_KIND
    on_update: Callable[[tuple[str, str], dict], None] | None = None
    attempts: int = 0
    last_error: str = ""
    next_retry_at: float = 0.0
    blocked: bool = False
    exhausted: bool = False
    notified: bool = False


def format_channel_prompt_line(channel: RequestChannel | None) -> str:
    if channel is None or not channel.active:
        return ""
    return render_prompt(
        "2_chat.md",
        "programs_request",
        value_0=channel.requests_dir,
        value_1=channel.responses_dir,
    )


def _verify_channel_dirs(
    channel: RequestChannel,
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
    if has_link_between(project_path, temp_path):
        raise ValueError(server_text(settings, "managed_program_request_folder_tampered", detail=str(temp_path)))
    try:
        resolved_project = project_path.resolve()
        resolved_temp = temp_path.resolve()
        resolved_parent = parent_path.resolve()
        resolved_folder = folder_path.resolve()
        resolved_targets = [target.resolve() for target in target_dirs]
    except OSError as err:
        raise ValueError(server_text(settings, "managed_program_request_folder_tampered", detail=sanitize_request_error(err))) from err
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


def _read_request_data(channel: RequestChannel, entry: Path, base: dict, settings):
    try:
        is_entry_link = fileio.is_link(entry)
    except OSError:
        return None, None, fail_response(base, REQUEST_REJECTED, server_text(settings, "managed_program_request_link_forbidden"))
    if is_entry_link:
        return None, None, fail_response(base, REQUEST_REJECTED, server_text(settings, "managed_program_request_link_forbidden"))
    try:
        resolved_dir = channel.requests_dir.resolve()
        resolved_entry = entry.resolve()
        if not resolved_entry.is_relative_to(resolved_dir):
            return None, None, fail_response(base, REQUEST_REJECTED, server_text(settings, "managed_program_request_path_outside"))
        if not resolved_entry.is_file():
            return None, None, fail_response(base, REQUEST_INVALID, server_text(settings, "managed_program_request_invalid_json"))
        stat_info = resolved_entry.stat()
        if stat_info.st_size > MAX_REQUEST_BYTES:
            return None, None, fail_response(base, REQUEST_INVALID, server_text(settings, "managed_program_request_too_large"))
        raw_bytes = resolved_entry.read_bytes()
        text = raw_bytes.decode("utf-8-sig", errors="strict")
    except UnicodeDecodeError:
        return None, None, fail_response(base, REQUEST_INVALID, server_text(settings, "managed_program_request_invalid_encoding"))
    except OSError:
        return None, None, fail_response(base, REQUEST_INVALID, server_text(settings, "managed_program_request_invalid_json"))
    try:
        data = json.loads(text)
    except ValueError:
        return None, None, fail_response(base, REQUEST_INVALID, server_text(settings, "managed_program_request_invalid_json"))
    return data, stat_info, None


def _note_save_failure(pending: _PendingResponse, error_text: str) -> None:
    pending.attempts += 1
    pending.last_error = error_text
    pending.response["response_saved"] = False
    pending.response["response_save_attempts"] = pending.attempts
    pending.response["response_save_error"] = error_text


class RequestChannelCoordinator:
    def __init__(
        self,
        *,
        on_error=None,
        is_closing=None,
        poll_seconds=DEFAULT_POLL_SECONDS,
        stale_seconds=DEFAULT_STALE_SECONDS,
        save_retry_seconds=DEFAULT_SAVE_RETRY_SECONDS,
        max_save_attempts=DEFAULT_MAX_SAVE_ATTEMPTS,
        clock=None,
    ):
        self._on_error = on_error
        self._is_closing = is_closing
        self._poll_seconds = max(0.02, float(poll_seconds))
        self._stale_seconds = max(1.0, float(stale_seconds))
        self._save_retry_seconds = max(0.02, float(save_retry_seconds))
        self._max_save_attempts = max(1, int(max_save_attempts))
        self._clock = time.time if clock is None else clock
        self._lock = threading.Lock()
        self._channels: dict[str, RequestChannel] = {}
        self._handlers: dict[str, RequestHandler] = {}
        self._pending_responses: dict[tuple[str, str], _PendingResponse] = {}
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._stopped = False

    def now(self) -> float:
        return float(self._clock())

    def register_handler(
        self,
        kind: str,
        handler: Callable[[RequestItem], dict | None],
        *,
        on_update: Callable[[tuple[str, str], dict], None] | None = None,
        on_tamper: Callable[[tuple[str, str], dict], None] | None = None,
    ) -> None:
        name = str(kind or "").strip()
        if not name:
            raise ValueError("kind required")
        with self._lock:
            self._handlers[name] = RequestHandler(
                handle=handler,
                on_update=on_update,
                on_tamper=on_tamper,
            )

    def _get_handler(self, kind: str) -> RequestHandler | None:
        with self._lock:
            return self._handlers.get(kind)

    def _report_error(self, message: str):
        if message:
            call_quietly(self._on_error, message)

    def _closing(self) -> bool:
        return bool(self._is_closing()) if callable(self._is_closing) else False

    def _has_background_work_locked(self) -> bool:
        if any(ch.active for ch in self._channels.values()):
            return True
        return any(not item.blocked and not item.exhausted for item in self._pending_responses.values())

    def _ensure_thread_locked(self):
        if self._thread is not None and self._thread.is_alive():
            return
        thread = threading.Thread(target=self._loop, name="request-channels", daemon=True)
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
                self._report_error(sanitize_request_error(err))
            with self._lock:
                if self._stopped or not self._has_background_work_locked():
                    self._thread = None
                    return
                now = time.monotonic()
                delay = self._poll_seconds
                for channel in self._channels.values():
                    if channel.active and channel.next_verify_at:
                        delay = min(delay, max(0.0, channel.next_verify_at - now))

    def open_channel(self, project_root, room_id, call_id, temp_root, *, settings=None):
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
            active = not self._stopped and not self._closing()
            channel = RequestChannel(
                channel_id=channel_id,
                call_id=str(call_id or ""),
                project_root=str(resolved_project),
                room_id=str(room_id or ""),
                temp_root=resolved_temp,
                requests_parent=parent,
                folder=folder,
                requests_dir=requests_dir,
                responses_dir=responses_dir,
                created_at_utc=self.now(),
                stale_seconds=float(self._stale_seconds),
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
                    self._report_error(sanitize_request_error(err))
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
                    self._report_error(sanitize_request_error(err))
        self.retry_pending_responses(force=True)
        for channel in channels:
            with channel.save_lock:
                with self._lock:
                    channel.closed = True
                    self._release_channel_locked(channel.channel_id)
        with self._lock:
            self._pending_responses.clear()
        self._wake.set()

    def scan_all(self):
        with self._lock:
            channels = [ch for ch in self._channels.values() if ch.active]
        for channel in channels:
            try:
                self._scan_channel(channel, closing=False)
            except Exception as err:
                self._report_error(sanitize_request_error(err))
        try:
            self.retry_pending_responses()
        except Exception as err:
            self._report_error(sanitize_request_error(err))

    def _mark_tampered_locked(self, channel: RequestChannel, message: str, *, overwrite: bool = False) -> bool:
        already = channel.tamper_error is not None
        if overwrite or not already:
            channel.tamper_error = message
        channel.active = False
        return not already

    def verify_channel(self, channel: RequestChannel) -> str | None:
        try:
            _verify_channel_dirs(channel, channel.settings)
        except ValueError as err:
            message = sanitize_request_error(err)
            with self._lock:
                should_report = self._mark_tampered_locked(channel, message, overwrite=False)
            if should_report:
                self._report_error(message)
            return message
        return None

    def _record_tamper(self, channel: RequestChannel, message: str, *, entry_name: str = "<channel>"):
        request_id = Path(entry_name).stem if entry_name != "<channel>" else channel.channel_id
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
        with self._lock:
            should_report = self._mark_tampered_locked(channel, message, overwrite=True)
            tamper_callbacks = [h.on_tamper for h in self._handlers.values() if callable(h.on_tamper)]
        for callback in tamper_callbacks:
            call_quietly(callback, key, dict(entry))
        if should_report:
            self._report_error(message)

    def _attempt_save_response(self, pending: _PendingResponse) -> bool:
        channel = pending.channel
        settings = channel.settings
        with channel.save_lock:
            return self._attempt_save_response_locked(pending, channel, settings)

    def _attempt_save_response_locked(self, pending: _PendingResponse, channel: RequestChannel, settings) -> bool:
        try:
            _verify_channel_dirs(channel, settings, targets=(channel.responses_dir,))
        except ValueError as err:
            error_text = sanitize_request_error(err)
            _note_save_failure(pending, error_text)
            pending.blocked = True
            should_report = False
            with self._lock:
                first_tamper = self._mark_tampered_locked(channel, error_text, overwrite=False)
                self._pending_responses.pop(pending.key, None)
                if first_tamper and not pending.notified:
                    pending.notified = True
                    should_report = True
            if callable(pending.on_update):
                pending.on_update(pending.key, dict(pending.response))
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
            error_text = sanitize_request_error(err)
            _note_save_failure(pending, error_text)
            pending.blocked = True
            should_report = False
            with self._lock:
                self._pending_responses.pop(pending.key, None)
                if not pending.notified:
                    pending.notified = True
                    should_report = True
            if callable(pending.on_update):
                pending.on_update(pending.key, dict(pending.response))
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
            error_text = sanitize_request_error(err)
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
                if not exhausted and not channel.closed and not self._stopped:
                    self._ensure_thread_locked()
                if exhausted and not pending.notified:
                    pending.notified = True
                    should_report = True
            if callable(pending.on_update):
                pending.on_update(pending.key, dict(pending.response))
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
        if callable(pending.on_update):
            pending.on_update(pending.key, dict(pending.response))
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
                self._report_error(sanitize_request_error(err))
        return saved

    def _record_response(
        self,
        channel: RequestChannel,
        entry_name: str,
        response: dict,
        *,
        kind: str = DEFAULT_KIND,
        on_update: Callable[[tuple[str, str], dict], None] | None = None,
    ) -> bool:
        pending = _PendingResponse(
            key=(channel.channel_id, entry_name),
            channel=channel,
            entry_name=entry_name,
            response=dict(response),
            kind=kind,
            on_update=on_update,
        )
        try:
            return self._attempt_save_response(pending)
        except Exception as err:
            error_text = sanitize_request_error(err)
            _note_save_failure(pending, error_text)
            if callable(on_update):
                call_quietly(on_update, pending.key, dict(pending.response))
            self._report_error(error_text)
            return False

    def _base_response(self, channel: RequestChannel, file_name: str, request_id: str | None) -> dict:
        return {
            "request_id": request_id or Path(file_name).stem,
            "file": file_name,
            "call_id": channel.call_id,
            "project_root": channel.project_root,
            "room_id": channel.room_id,
            "processed_at": now_iso(),
        }

    def _scan_channel(self, channel: RequestChannel, *, closing: bool) -> int:
        with channel.scan_lock:
            return self._scan_channel_locked(channel, closing=closing)

    def _scan_channel_locked(self, channel: RequestChannel, *, closing: bool) -> int:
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
            self._record_tamper(channel, sanitize_request_error(err))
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
                self._record_tamper(channel, sanitize_request_error(err), entry_name=name)
                return processed
            try:
                already_responded = _response_path(channel.responses_dir, name).exists()
            except OSError as err:
                base = self._base_response(channel, name, None)
                default_handler = self._get_handler(DEFAULT_KIND)
                self._record_response(
                    channel, name, fail_response(base, REQUEST_FAILED, sanitize_request_error(err)),
                    kind=DEFAULT_KIND,
                    on_update=default_handler.on_update if default_handler else None,
                )
                processed += 1
                continue
            if already_responded:
                continue
            processed += 1
            self._dispatch_entry(channel, entry, closing=closing)
        return processed

    def _dispatch_entry(self, channel: RequestChannel, entry: Path, *, closing: bool) -> None:
        name = entry.name
        settings = channel.settings
        base = self._base_response(channel, name, None)
        default_handler = self._get_handler(DEFAULT_KIND)
        default_update = default_handler.on_update if default_handler else None
        data, stat_info, read_error = _read_request_data(channel, entry, base, settings)
        if read_error is not None:
            self._record_response(channel, name, read_error, kind=DEFAULT_KIND, on_update=default_update)
            return

        resolved_kind, kind_ok = _resolve_request_kind(data)
        if not kind_ok:
            err = fail_response(base, REQUEST_INVALID, server_text(settings, "managed_program_request_unknown_field", field="kind"))
            self._record_response(channel, name, err, kind=DEFAULT_KIND, on_update=default_update)
            return

        handler = self._get_handler(resolved_kind)
        if handler is None:
            err = fail_response(base, REQUEST_INVALID, server_text(settings, "managed_program_request_unknown_field", field="kind"))
            self._record_response(channel, name, err, kind=DEFAULT_KIND, on_update=default_update)
            return

        responded = {"done": False}
        responded_lock = threading.Lock()

        def respond(response: dict) -> bool:
            with responded_lock:
                if responded["done"]:
                    return False
                responded["done"] = True
            payload = response if isinstance(response, dict) else fail_response(base, REQUEST_FAILED, "invalid handler response")
            return self._record_response(channel, name, payload, kind=resolved_kind, on_update=handler.on_update)

        item = RequestItem(
            channel=channel,
            entry=entry,
            data=data,
            stat_info=stat_info,
            base=base,
            kind=resolved_kind,
            closing=closing,
            respond=respond,
        )
        try:
            immediate = handler.handle(item)
        except Exception as err:
            respond(fail_response(base, REQUEST_FAILED, sanitize_request_error(err)))
            return
        if immediate is not None:
            respond(immediate)
