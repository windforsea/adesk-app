from __future__ import annotations

from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import json
import logging
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import threading
import time
import uuid
import zipfile

if __package__:
    from .texts.release_messages import release_text
else:
    sys.path.append(str(Path(__file__).resolve().parent / "storage"))
    sys.path.append(str(Path(__file__).resolve().parent / "texts"))
    from release_messages import release_text

RUNTIME_VERSION = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", re.ASCII)
PACKAGE_VERSION = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-([1-9][0-9]*))?", re.ASCII)
REQUIRED = ("adesk/runtime/python.exe", "adesk/ADesk.exe", "adesk/scripts/update_release.py",
            "adesk/scripts/install_release.py", "adesk/src/app_update.py")
logger = logging.getLogger(__name__)


def numeric_version(value) -> tuple[int, int, int] | None:
    if not isinstance(value, str) or not RUNTIME_VERSION.fullmatch(value):
        return None
    return tuple(map(int, value.split(".")))


def package_version(value) -> tuple[int, int, int, int] | None:
    if not isinstance(value, str):
        return None
    match = PACKAGE_VERSION.fullmatch(value)
    if match is None:
        return None
    major, minor, patch, patch_level = match.groups()
    return int(major), int(minor), int(patch), int(patch_level or 0)


def _installer():
    if __package__:
        from ..scripts import install_release
    else:
        import install_release
    return install_release


def _uninstaller():
    if __package__:
        from ..scripts import uninstall_release
    else:
        import uninstall_release
    return uninstall_release


def verify_archive(source: Path, version: str) -> None:
    if numeric_version(version) is None:
        raise ValueError(release_text("update_version_invalid"))
    installer = _installer()
    with zipfile.ZipFile(source) as archive:
        metadata = installer.read_release(archive)
        if metadata.get("tag") != version:
            raise ValueError(release_text("update_version_mismatch"))
        installer.validate_members(archive, version)
        if not set(REQUIRED).issubset(archive.namelist()):
            raise ValueError(release_text("update_archive_missing"))
        if archive.testzip() is not None:
            raise ValueError(release_text("update_archive_damaged"))


def write_json(path: Path, value: dict) -> None:
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, prefix=".update-", suffix=".tmp",
                                     encoding="utf-8", errors="replace", delete=False) as stream:
        temporary = Path(stream.name)
        json.dump(value, stream, ensure_ascii=False)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def read_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    if path.is_symlink() or path.stat().st_size > 65536:
        raise ValueError(release_text("update_request_invalid"))
    value = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    if not isinstance(value, dict):
        raise ValueError(release_text("update_request_object"))
    return value


def write_request(directory: Path, value: dict) -> None:
    for attempt in range(20):
        try:
            write_json(directory / "request.json", value)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(.05)


def read_response(directory: Path) -> dict | None:
    try:
        return read_json(directory / "response.json")
    except PermissionError:
        return None


@contextmanager
def lock_file(path: Path, *, busy_key: str | None = None):
    if path.is_symlink():
        raise ValueError(release_text("update_lock_link"))
    with path.open("a+b") as stream:
        if stream.tell() == 0:
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            if busy_key is None:
                raise
            raise ValueError(release_text(busy_key)) from error
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def installed_version(product: Path) -> str | None:
    marker = Path(product) / ".adesk-installed"
    try:
        if not marker.is_file():
            return None
        value = marker.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None
    return value if package_version(value) else None


def check_worker_python(product: Path, message_key: str) -> None:
    if Path(sys.executable).resolve().is_relative_to(Path(product).resolve()):
        raise ValueError(release_text(message_key))


class ProcessHandle:

    def __init__(self, pid: int, started: int | None = None):
        if type(pid) is not int or pid <= 0:
            raise ValueError(release_text("update_process_owner_unknown"))
        self.api = ctypes.WinDLL("kernel32", use_last_error=True)
        self.api.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        self.api.OpenProcess.restype = wintypes.HANDLE
        self.api.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
        self.api.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        self.api.CloseHandle.argtypes = [wintypes.HANDLE]
        self.handle = self.api.OpenProcess(0x100000 | 0x1000, False, pid)
        if not self.handle:
            error = ctypes.get_last_error()
            if error == 87:
                raise ProcessLookupError(pid)
            raise ctypes.WinError(error)
        try:
            stamps = [wintypes.FILETIME() for _ in range(4)]
            if not self.api.GetProcessTimes(self.handle, *(ctypes.byref(item) for item in stamps)):
                raise ctypes.WinError(ctypes.get_last_error())
            self.started = (stamps[0].dwHighDateTime << 32) | stamps[0].dwLowDateTime
            if started is not None and (type(started) is not int or self.started != started):
                raise ValueError(release_text("update_process_changed"))
        except BaseException:
            self.close()
            raise

    def exited(self) -> bool:
        result = self.api.WaitForSingleObject(self.handle, 0)
        if result not in (0, 258):
            raise ctypes.WinError(ctypes.get_last_error())
        return result == 0

    def close(self):
        if self.handle:
            self.api.CloseHandle(self.handle)
            self.handle = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def process_owner() -> dict:
    if sys.platform != "win32":
        return dict(pid=os.getpid(), started=0)
    with ProcessHandle(os.getpid()) as process:
        return dict(pid=os.getpid(), started=process.started)


def open_owner(owner: dict):
    if type(owner.get("started")) is not int or owner["started"] <= 0:
        raise ValueError(release_text("update_process_time_unknown"))
    return ProcessHandle(owner.get("pid"), owner["started"])


def runtime_directory(target: Path) -> Path:
    target = Path(target).absolute()
    if target.is_symlink() or target.is_junction():
        raise ValueError(release_text("update_install_link"))
    directory = target / "records" / "update"
    for path in (target / "records", directory):
        if path.is_symlink() or path.is_junction() or not path.resolve().is_relative_to(target.resolve()):
            raise ValueError(release_text("update_log_outside"))
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def update_result_path(product: Path) -> Path:
    return Path(product) / "records" / "update" / "result.json"


def read_release(product: Path) -> dict | None:
    path = Path(product) / "release.json"
    if not path.is_file():
        return None
    value = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    return value if isinstance(value, dict) else {}


def package_platform(product: Path) -> str | None:
    return (read_release(product) or {}).get("platform")


def runtime_version(product: Path) -> str:
    value = read_release(product)
    if value is None:
        raise ValueError(release_text("update_manifest_missing"))
    version = value.get("runtime")
    if not isinstance(version, str) or not RUNTIME_VERSION.fullmatch(version):
        raise ValueError(release_text("update_runtime_version_invalid"))
    return version


def ensure_updater(product: Path) -> Path:
    product = Path(product).resolve()
    version = runtime_version(product)
    location = os.environ.get("LOCALAPPDATA")
    if not location:
        raise ValueError(release_text("update_local_app_data_missing"))
    base = Path(location) / "ADesk" / "updater"
    target = base / version
    if not (target / "pythonw.exe").is_file():
        source = product / "runtime"
        if not (source / "pythonw.exe").is_file():
            raise ValueError(release_text("update_runtime_missing"))
        base.mkdir(parents=True, exist_ok=True)
        temporary = base / f".copy-{uuid.uuid4().hex}"
        try:
            shutil.copytree(source, temporary)
            try:
                temporary.rename(target)
            except OSError:
                if not (target / "pythonw.exe").is_file():
                    raise
        finally:
            shutil.rmtree(temporary, ignore_errors=True)
    for path in base.iterdir():
        if path.name != version and RUNTIME_VERSION.fullmatch(path.name) and path.is_dir():
            try:
                path = path.rename(base / f".remove-{uuid.uuid4().hex}")
            except OSError:
                continue
        if path.name.startswith(".remove-"):
            shutil.rmtree(path, ignore_errors=True)
    return target / "pythonw.exe"


class AppUpdate:
    def __init__(self, target: Path, *, report_error=logger.error):
        self.target = target
        self.report_error = report_error
        self.directory = None
        self.session = None
        self.stopped = threading.Event()
        self.thread = None

    def __enter__(self):
        if not (self.target / ".adesk-installed").is_file():
            return self
        self.directory = runtime_directory(self.target)
        try:
            with lock_file(self.directory / "transition.lock"):
                self.session = lock_file(self.directory / "session.lock")
                self.session.__enter__()
                try:
                    write_json(self.directory / "owner.json", process_owner())
                except BaseException:
                    self.session.__exit__(None, None, None)
                    self.session = None
                    raise
        except OSError as error:
            raise RuntimeError(release_text("update_app_busy")) from error
        try:
            _uninstaller().register(self.target)
        except Exception as error:
            self.report_error(f"설치본 제거 정보 등록 실패. {type(error).__name__}: {error}")
        return self

    def serve(self, close, on_result=None):
        if self.directory is None:
            return

        def watch():
            handled = None
            while not self.stopped.wait(.1):
                if on_result is not None and update_result_path(self.target).is_file():
                    try:
                        on_result(self.target)
                    except Exception as error:
                        self.report_error(f"업데이트 결과 콜백 실패. {type(error).__name__}: {error}")
                try:
                    request = read_json(self.directory / "request.json")
                except (OSError, ValueError):
                    continue
                try:
                    if (not request or request.get("state") != "pending"
                            or not isinstance(request.get("token"), str) or request["token"] == handled):
                        continue
                    handled = request["token"]
                    with open_owner(request) as updater:
                        def cancelled():
                            current = read_json(self.directory / "request.json")
                            return (self.stopped.is_set() or updater.exited() or not current
                                    or current.get("token") != handled or current.get("state") != "pending")

                        close(cancelled)
                    result = dict(token=handled, state="closed")
                except Exception as error:
                    result = dict(token=handled, state="failed", error=str(error))
                for _ in range(20):
                    try:
                        write_json(self.directory / "response.json", result)
                        break
                    except PermissionError:
                        if self.stopped.wait(.05):
                            return
                    except OSError:
                        return
                else:
                    return

        self.thread = threading.Thread(target=watch, daemon=True, name="app-update")
        self.thread.start()

    def __exit__(self, *args):
        self.stopped.set()
        if self.thread is not None:
            self.thread.join(timeout=2)
        if self.session is not None:
            self.session.__exit__(*args)


@contextmanager
def stopped_app(directory: Path, *, timeout=1800):
    owner = read_json(directory / "owner.json")
    process = None
    request = None
    session = None
    acquired = False
    try:
        if owner:
            try:
                process = open_owner(owner)
            except ProcessLookupError:
                pass
        if process is not None and not process.exited():
            request = dict(token=uuid.uuid4().hex, state="pending", **process_owner())
            write_request(directory, request)
            deadline = time.monotonic() + timeout
            while True:
                response = read_response(directory)
                if response and response.get("token") == request["token"]:
                    if response.get("state") != "closed":
                        raise RuntimeError(response.get("error") or release_text("update_close_cancelled"))
                    if process.exited():
                        break
                if process.exited():
                    response = read_response(directory)
                    if response and response.get("token") == request["token"] and response.get("state") == "closed":
                        break
                    raise RuntimeError(release_text("update_close_unconfirmed"))
                if time.monotonic() >= deadline:
                    raise TimeoutError(release_text("update_close_timeout"))
                time.sleep(.1)
        session = lock_file(directory / "session.lock")
        try:
            session.__enter__()
        except OSError as error:
            raise RuntimeError(release_text("update_lock_active")) from error
        acquired = True
        with lock_file(directory.parent / "app.lock"):
            yield
    finally:
        try:
            if request is not None:
                write_request(directory, {**request, "state": "cancelled"})
        finally:
            try:
                if acquired:
                    session.__exit__(None, None, None)
            finally:
                if process is not None:
                    process.close()
