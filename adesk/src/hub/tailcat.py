from __future__ import annotations

from collections import deque
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from http.client import HTTPException, HTTPSConnection
import ipaddress
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import platform
import re
import shutil
import socket
import stat
import subprocess
from tempfile import TemporaryDirectory
import threading
import time
import zipfile
import zlib

import psutil

from ..cli_runner import process_scope
from ..shell.app_startup import MB_ICONINFORMATION, MB_ICONWARNING, show_message_box
from ..shell.release_check import open_download, save_download
from ..texts import server_text
from .invite import TAILCAT_ADDRESS

VERSION = "0.8.0"
DOWNLOAD_BASE = f"https://github.com/tailscale/tailcat/releases/download/v{VERSION}"
_RELEASES = {
    ("Windows", "amd64"): ("zip", "55d8c33f474fb2ecac31bc433ab9d713844e2bf80605737b1de9448ada747243"),
    ("Windows", "arm64"): ("zip", "1bb88a250ba02a12b4d07cdd372cb8465991ef7dc85f2af1b5b3f649956344eb"),
    ("Linux", "amd64"): ("tar.gz", "46a243659c28249f42702ecad4af136a388d5c8f7a77a7eaaa77f98495d5ba61"),
    ("Linux", "arm64"): ("tar.gz", "15146751ae42730c93fa13ebf609c462c8d167bcfda0b67f8f9c337eb4981e99"),
    ("Linux", "armv7"): ("tar.gz", "9800b51d054fca66aacf9d44ea48f42a7adb88707648fa2ace1260391f1bef26"),
}
_ARCH = {"x86_64": "amd64", "aarch64": "arm64", "armv7l": "armv7"}
_CONNECT_TIMEOUT = 30
_DOWNLOAD_TIMEOUT = 300
_START_TIMEOUT = 30
_STOP_TIMEOUT = 5
_LOOPBACK = "127.0.0.1"
_KEY_LOCK = threading.Lock()
_DERP_MAP_URL = "https://tailcat.dev/derpmap.json"
_REGION_PROBE_TIMEOUT = 2
_ERROR_VIRUS_INFECTED = 225


class TailcatError(RuntimeError):
    pass


class TailcatBlockedError(TailcatError):
    pass


def show_notice(title, message, *, warning=False):
    if platform.system() != "Windows":
        return
    icon = MB_ICONWARNING if warning else MB_ICONINFORMATION
    threading.Thread(
        target=show_message_box, args=(title, message, icon),
        name="adesk-tailcat-notice", daemon=True,
    ).start()


def _download(url, archive, progress):
    percent = -1
    deadline = time.monotonic() + _DOWNLOAD_TIMEOUT
    with open_download(url, _CONNECT_TIMEOUT) as response, archive.open("wb") as output:
        total = int(response.headers.get("Content-Length") or 0)

        def report(received):
            nonlocal percent
            current = min(99, received * 100 // total)
            if current != percent:
                progress(current)
                percent = current

        _, digest = save_download(response, output, deadline=deadline,
                                  progress=report if progress is not None and total > 0 else None)
    return digest


def _member_name(name):
    path = PurePosixPath(name.replace("\\", "/"))
    if path.is_absolute() or ".." in path.parts or PureWindowsPath(name).drive:
        raise ValueError
    return path.name


def _extract_binary(archive, output, name, extension):
    if extension == "zip":
        with zipfile.ZipFile(archive) as packed:
            matches = [entry for entry in packed.infolist() if _member_name(entry.filename) == name]
            member, = matches
            kind = stat.S_IFMT(member.external_attr >> 16)
            if member.is_dir() or kind not in (0, stat.S_IFREG):
                raise ValueError
            with packed.open(member) as source, output.open("wb") as target:
                shutil.copyfileobj(source, target)
    else:
        import tarfile
        try:
            with tarfile.open(archive, "r:gz") as packed:
                matches = [entry for entry in packed if _member_name(entry.name) == name]
                member, = matches
                if not member.isfile():
                    raise ValueError
                with packed.extractfile(member) as source, output.open("wb") as target:
                    shutil.copyfileobj(source, target)
        except tarfile.TarError as exc:
            raise ValueError from exc
        output.chmod(0o755)


def _first_install(target, downloaded, first_run):
    marker = target.parent / ".installed"
    try:
        marker.touch(exist_ok=False)
    except FileExistsError:
        return
    if downloaded and first_run is not None:
        first_run()


def _prune_versions(current):
    try:
        versions = list(current.parent.iterdir())
    except OSError:
        return
    for version in versions:
        if version != current and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][\w.+-]+)?", version.name):
            shutil.rmtree(version, ignore_errors=True)


def ensure_binary(tools_dir, progress=None, *, first_run=None, download_base=DOWNLOAD_BASE) -> Path:
    system = platform.system()
    machine = platform.machine().lower()
    arch = _ARCH.get(machine, machine)
    release = _RELEASES.get((system, arch))
    if release is None:
        binary = shutil.which("tailcat")
        if binary:
            return Path(binary)
        raise TailcatError(server_text(None, "hub_tailcat_missing"))

    extension, expected = release
    name = "tailcat.exe" if system == "Windows" else "tailcat"
    target = Path(tools_dir) / "tailcat" / VERSION / name
    downloaded = not target.is_file()
    if downloaded:
        _install_binary(target, system, arch, extension, expected, download_base, progress)
    if system == "Windows":
        _first_install(target, downloaded, first_run)
    _prune_versions(target.parent)
    if downloaded and progress is not None:
        progress(100)
    return target


def _install_binary(target, system, arch, extension, expected, download_base, progress):
    filename = f"tailcat_{VERSION}_{system.lower()}_{arch}.{extension}"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".download-", dir=target.parent) as temporary:
            archive = Path(temporary) / filename
            binary = Path(temporary) / target.name
            if _download(f"{download_base.rstrip('/')}/{filename}", archive, progress) != expected:
                raise TailcatError(server_text(None, "hub_tailcat_hash"))
            _extract_binary(archive, binary, target.name, extension)
            try:
                binary.replace(target)
            except PermissionError:
                if not target.is_file():
                    raise
    except (OSError, ValueError, EOFError, HTTPException, zipfile.BadZipFile, zlib.error) as exc:
        raise TailcatError(server_text(None, "hub_tailcat_download_failed")) from exc


def _launch(binary, command_prefix, args, stdout):
    command = [*map(os.fspath, command_prefix), os.fspath(binary), *args]
    streams = dict(stdin=subprocess.DEVNULL, stdout=stdout, stderr=subprocess.PIPE)
    job = process_scope.new_scope(track_escapes=False)
    try:
        return job.launch(command, cwd=Path.cwd(), env=None, **streams), job
    except BaseException:
        job.close()
        raise


def _stop_process(process):
    if process.poll() is None:
        process.terminate()
    try:
        process.wait(timeout=_STOP_TIMEOUT)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=_STOP_TIMEOUT)


def _close_job(job):
    members = []
    for pid in job.process_ids():
        try:
            members.append(psutil.Process(pid))
        except psutil.Error:
            pass
    job.close()
    psutil.wait_procs(members, timeout=_STOP_TIMEOUT)


def _decode(output):
    return output.decode("utf-8", errors="replace")


def _run(binary, command_prefix, *args, timeout=_START_TIMEOUT):
    process, job = _launch(binary, command_prefix, args, subprocess.PIPE)
    try:
        stdout, stderr = process.communicate(timeout=timeout)
        return process.returncode, _decode(stdout), _decode(stderr)
    except subprocess.TimeoutExpired:
        _stop_process(process)
        process.communicate(timeout=_STOP_TIMEOUT)
        raise
    finally:
        job.close()


def _start_error(binary, lines, cause=None):
    if platform.system() == "Windows":
        virus_blocked = isinstance(cause, OSError) and getattr(cause, "winerror", None) == _ERROR_VIRUS_INFECTED
        if virus_blocked or not Path(binary).exists():
            return TailcatBlockedError(server_text(None, "hub_tailcat_blocked"))
    last = lines[-1] if lines else server_text(None, "hub_tailcat_no_output")
    return TailcatError(server_text(None, "hub_tailcat_start_failed", detail=last))


class TailcatProcess:
    def __init__(self, process, job, *, address="", local_port=None):
        self.address = address
        self.local_port = local_port
        self._process = process
        self._job = job
        self._lines = deque(maxlen=20)
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self._listening = False
        self._reader = threading.Thread(target=self._read_stderr, daemon=True, name="tailcat-stderr")
        self._reader.start()

    @property
    def last_lines(self):
        with self._lock:
            return list(self._lines)

    def _read_stderr(self):
        try:
            with self._process.stderr as stream:
                for raw in stream:
                    line = _decode(raw).strip()
                    if not line:
                        continue
                    with self._lock:
                        self._lines.append(line)
                    if self.local_port is None and not self.address:
                        match = TAILCAT_ADDRESS.search(line)
                        if match:
                            self.address = match.group()
                            self._ready.set()
                    elif self.local_port is not None and line.startswith(
                            f"# forwarding {_LOOPBACK}:{self.local_port} -> remote "):
                        self._listening = True
                        self._ready.set()
        finally:
            self._ready.set()

    def alive(self):
        return self._process.poll() is None

    @property
    def exit_code(self):
        return self._process.poll()

    def wait(self, timeout=None):
        try:
            self._process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            return False
        return True

    def stop(self):
        try:
            _stop_process(self._process)
        finally:
            _close_job(self._job)
            self._reader.join(timeout=_STOP_TIMEOUT)


def _start(binary, command_prefix, args, **endpoint):
    try:
        process, job = _launch(binary, command_prefix, args, subprocess.DEVNULL)
    except OSError as exc:
        raise _start_error(binary, [str(exc)], exc) from exc
    try:
        return TailcatProcess(process, job, **endpoint)
    except BaseException:
        try:
            _stop_process(process)
        finally:
            process.stderr.close()
            job.close()
        raise


def list_regions(binary, *, command_prefix=(), timeout=_START_TIMEOUT):
    message = server_text(None, "hub_tailcat_region_lookup_failed")
    try:
        status, _, stderr = _run(binary, command_prefix, "genkey", "--region=list", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise TailcatError(message) from exc
    regions = []
    if not status:
        for line in stderr.splitlines():
            match = re.fullmatch(r"\s*([0-9]+)\s+(\S+)\s+(.+?)\s*", line)
            if match:
                region_id, code, name = match.groups()
                regions.append({"id": int(region_id), "code": code, "name": name})
    if not regions:
        raise TailcatError(message)
    return regions


def parse_region(binary, address, *, command_prefix=(), timeout=_START_TIMEOUT):
    message = server_text(None, "hub_tailcat_region_lookup_failed")
    if not TAILCAT_ADDRESS.fullmatch(address):
        raise TailcatError(message)
    try:
        status, stdout, _ = _run(binary, command_prefix, "parse", address, timeout=timeout)
        region_id = json.loads(stdout)["RegionID"] if not status else None
    except (OSError, subprocess.TimeoutExpired, ValueError, TypeError, KeyError) as exc:
        raise TailcatError(message) from exc
    if type(region_id) is not int:
        raise TailcatError(message)
    return region_id


def _measure_region_node(node, *, connection_factory, clock):
    samples = []
    for _ in range(3):
        connection = connection_factory(node["HostName"], node.get("DERPPort") or 443,
                                        timeout=_REGION_PROBE_TIMEOUT)
        start = clock()
        try:
            connection.request("GET", "/derp/latency")
            if 200 <= connection.getresponse().status < 300:
                samples.append(clock() - start)
        except (OSError, HTTPException):
            pass
        finally:
            connection.close()
    return samples


def select_best_region(*, open_url=open_download, connection_factory=HTTPSConnection, clock=time.monotonic):
    from statistics import median

    try:
        with open_url(_DERP_MAP_URL, timeout=_REGION_PROBE_TIMEOUT) as response:
            regions = json.load(response)["Regions"]
    except (OSError, HTTPException, ValueError, TypeError, KeyError):
        return None
    if not isinstance(regions, dict):
        return None
    nodes = [
        (region["RegionCode"], node)
        for region in regions.values()
        if isinstance(region, dict) and isinstance(region.get("RegionCode"), str)
        for node in region.get("Nodes") or []
        if isinstance(node, dict) and node.get("HostName") and not node.get("STUNOnly")
    ]
    samples = {}
    measure = partial(_measure_region_node, connection_factory=connection_factory, clock=clock)
    with ThreadPoolExecutor(max_workers=16) as pool:
        measurements = pool.map(measure, (node for _, node in nodes))
        for (code, _), values in zip(nodes, measurements):
            if values:
                samples.setdefault(code, []).extend(values)
    return min(samples, key=lambda code: median(samples[code]), default=None)


def _generate_key(binary, command_prefix, key_name, region, force_key, timeout, *, region_selector):
    selected = region if region and region != "auto" else region_selector()
    args = ["genkey", f"--key={key_name}", f"--region={selected}" if selected else "--fixed-region"]
    if force_key:
        args.append("--force")
    status, stdout, stderr = _run(binary, command_prefix, *args, timeout=timeout)
    if status:
        raise _start_error(binary, stderr.splitlines())
    return stdout.strip()


def _ensure_key(binary, command_prefix, key_name, timeout, region, force_key, *, region_selector):
    if not force_key:
        status, stdout, stderr = _run(binary, command_prefix, "genkey", "--list", timeout=timeout)
        if status:
            raise _start_error(binary, stderr.splitlines())
        if key_name in stdout.splitlines():
            return
    _generate_key(binary, command_prefix, key_name, region, force_key, timeout, region_selector=region_selector)


def set_region_key(binary, key_name, region=None, *, command_prefix=(), timeout=_START_TIMEOUT,
                   region_selector=select_best_region):
    message = server_text(None, "hub_tailcat_region_change_failed")
    with _KEY_LOCK:
        try:
            regions = list_regions(binary, command_prefix=command_prefix, timeout=timeout)
            address = _generate_key(binary, command_prefix, key_name, region, True, timeout,
                                    region_selector=region_selector)
            region_id = parse_region(binary, address, command_prefix=command_prefix, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired, TailcatError) as exc:
            raise TailcatError(message) from exc
    for entry in regions:
        if entry["id"] == region_id:
            return entry["code"]
    raise TailcatError(message)


def start_server(binary, port, key_name, *, region=None, force_key=False,
                 command_prefix=(), timeout=_START_TIMEOUT, region_selector=select_best_region) -> TailcatProcess:
    try:
        with _KEY_LOCK:
            _ensure_key(binary, command_prefix, key_name, timeout, region, force_key,
                        region_selector=region_selector)
    except (OSError, subprocess.TimeoutExpired) as exc:
        output = getattr(exc, "stderr", None)
        lines = _decode(output).splitlines() if output else [str(exc)]
        raise _start_error(binary, lines, exc) from exc
    server = _start(binary, command_prefix, ("serve", f"--key={key_name}", str(port)))
    try:
        if server._ready.wait(timeout) and server.address and server.alive():
            return server
    except BaseException:
        server.stop()
        raise
    server.stop()
    raise _start_error(binary, server.last_lines)


def start_forward(binary, address, remote_port, *, command_prefix=(), timeout=_START_TIMEOUT) -> TailcatProcess:
    if not TAILCAT_ADDRESS.fullmatch(address):
        raise ValueError(server_text(None, "hub_invalid_invite"))
    with socket.socket() as listener:
        listener.bind((_LOOPBACK, 0))
        local_port = listener.getsockname()[1]
    forward = _start(binary, command_prefix, ("forward", address, f"{local_port}:{remote_port}"),
                     address=address, local_port=local_port)
    deadline = time.monotonic() + timeout
    try:
        if forward._ready.wait(timeout) and forward._listening:
            while forward.alive() and (remaining := deadline - time.monotonic()) > 0:
                try:
                    with socket.create_connection((_LOOPBACK, local_port), min(0.2, remaining)):
                        return forward
                except OSError:
                    time.sleep(min(0.05, remaining))
    except BaseException:
        forward.stop()
        raise
    forward.stop()
    raise _start_error(binary, forward.last_lines)


def probe_path(binary, address, *, command_prefix=()) -> str:
    if not TAILCAT_ADDRESS.fullmatch(address):
        return "unknown"
    try:
        status, stdout, stderr = _run(binary, command_prefix, "ping", address)
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    if status:
        return "unknown"
    for line in (*stdout.splitlines(), *stderr.splitlines()):
        match = re.fullmatch(r"pong in \S+ via (\S+)", line.strip())
        if not match:
            continue
        endpoint = match[1]
        if endpoint.startswith("DERP(") and endpoint.endswith(")"):
            return "relay"
        host, _, port = endpoint.rpartition(":")
        if port.isascii() and port.isdecimal():
            try:
                ipaddress.ip_address(host.strip("[]"))
            except ValueError:
                continue
            return "direct"
    return "unknown"
