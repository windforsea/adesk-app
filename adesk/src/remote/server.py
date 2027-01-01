from __future__ import annotations

import gzip
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
import secrets
import socket
import threading
import time
from urllib.parse import parse_qs, unquote, urlsplit
import zlib

from ..texts import server_text
from . import artifacts, viewer_assets
from .allowed import LOCAL_ONLY_METHODS, SELECTION_METHODS
from .devices import clean_name, valid_identity
from .notices import NoticeBoard
from .stream import EventStreams, partial_state
from .peer_messages import LIMIT, LARGE

HOST = "127.0.0.1"
COOKIE = "adesk_device"
BODY_LIMIT = 1024 * 1024
CALL_BODY_LIMIT = 32 * 1024 * 1024
KEEPALIVE_SECONDS = 15
NOTICE_KEEPALIVE_SECONDS = 60
SOCKET_SECONDS = 60
COOKIE_SECONDS = 365 * 24 * 3600
TICKET_SECONDS = 30

logger = logging.getLogger(__name__)


def _json_bytes(value):
    text = json.dumps(value, ensure_ascii=False, default=str)
    try:
        return text.encode("utf-8")
    except UnicodeEncodeError:
        return json.dumps(value, ensure_ascii=True, default=str).encode("ascii")


def _cookie(token):
    return f"{COOKIE}={token}; Path=/; Max-Age={COOKIE_SECONDS}; HttpOnly; SameSite=Strict"


class Tickets:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._issued = {}

    def issue(self, token):
        ticket = secrets.token_urlsafe(32)
        with self._lock:
            now = self._clock()
            self._issued = {key: row for key, row in self._issued.items() if row[1] > now}
            self._issued[ticket] = token, now + TICKET_SECONDS
        return ticket

    def redeem(self, ticket):
        with self._lock:
            token, expires = self._issued.pop(ticket, (None, 0))
            return token if self._clock() < expires else None


class _HttpServer(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False

    def __init__(self, owner):
        self.owner = owner
        self.connections = set()
        self.connections_lock = threading.Lock()
        super().__init__((HOST, 0), _Handler)

    def process_request(self, request, client_address):
        with self.connections_lock:
            self.connections.add(request)
        super().process_request(request, client_address)

    def shutdown_request(self, request):
        with self.connections_lock:
            self.connections.discard(request)
        super().shutdown_request(request)

    def drop_connections(self):
        with self.connections_lock:
            connections = list(self.connections)
        for connection in connections:
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def handle_error(self, request, client_address):
        logger.debug("remote connection closed", exc_info=True)


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = SOCKET_SECONDS

    def log_message(self, format, *args):
        pass

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path.startswith(artifacts.PREFIX):
            self._artifact(path)
            return
        if not self._same_origin():
            return
        if path == "/enter":
            self._enter()
            return
        device = self._device()
        if device is None:
            return
        if path == "/":
            _, render = self._surface(device)
            self._reply(HTTPStatus.OK, render().encode("utf-8", errors="replace"), "text/html; charset=utf-8")
        elif path == "/events":
            self._events(device)
        elif path == "/notices":
            self._notices(device)
        elif path == "/device":
            self._device_name(device)
        elif path.startswith(viewer_assets.PREFIX):
            self._viewer_asset(path)
        else:
            self._error(HTTPStatus.NOT_FOUND, "remote_not_found")

    def do_HEAD(self):
        path = self.path.split("?", 1)[0]
        if path.startswith(artifacts.PREFIX):
            self._artifact(path)
        else:
            self._error(HTTPStatus.NOT_FOUND, "remote_not_found")

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if not self._same_origin():
            return
        device = None
        if path != "/pair":
            device = self._device()
            if device is None:
                return
        limit = CALL_BODY_LIMIT if path == "/call" else BODY_LIMIT
        body = self._body(LIMIT if path == "/peer" else limit)
        if body is None:
            return
        if path == "/pair":
            self._pair(body)
        elif path == "/peer":
            owner = self.server.owner
            if self._kind(device) != "pc" or owner.peers is None:
                self._error(HTTPStatus.FORBIDDEN, "remote_forbidden_method")
                return
            result = owner.peers.handle(device, body, self.connection)
            data = _json_bytes(result)
            self._reply(HTTPStatus.OK, data if len(data) <= LIMIT else _json_bytes(LARGE), "application/json")
        elif path == "/call":
            self._call(device, body)
        elif path == "/device":
            self._rename(device, body)
        elif path == "/artifact":
            self._issue_artifact(device, body)
        elif path == "/ticket":
            ticket = self.server.owner.tickets.issue(self._token())
            self._reply(HTTPStatus.OK, _json_bytes(dict(ok=True, ticket=ticket)), "application/json")
        else:
            self._error(HTTPStatus.NOT_FOUND, "remote_not_found")

    def _same_origin(self, *, opaque=False):
        host = self.headers.get("Host", "")
        name, separator, port = host.partition(":")
        origin = self.headers.get("Origin")
        allowed = (None, f"http://{host}", "null") if opaque else (None, f"http://{host}")
        if name != HOST or (separator and not port.isdigit()) or origin not in allowed:
            self._error(HTTPStatus.FORBIDDEN, "remote_forbidden_origin")
            return False
        return True

    def _device(self):
        self._device_kind = "phone"
        try:
            morsel = SimpleCookie(self.headers.get("Cookie", "")).get(COOKIE)
        except CookieError:
            morsel = None
        found = self.server.owner.devices.verify_device(morsel.value if morsel else None)
        if found is None:
            self._error(HTTPStatus.UNAUTHORIZED, "remote_unauthorized")
            return None
        device, kind = found
        self._device_kind = kind if kind == "pc" else "phone"
        return device

    def _kind(self, _device):
        return self._device_kind

    def _surface(self, device):
        return self.server.owner.surfaces[self._kind(device)]

    def _body(self, limit):
        length = self.headers.get("Content-Length", "")
        if not length.isdigit() or self.headers.get("Transfer-Encoding"):
            self._error(HTTPStatus.LENGTH_REQUIRED, "remote_bad_request")
            return None
        if int(length) > limit:
            self._error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "remote_too_large")
            return None
        try:
            value = json.loads(self.rfile.read(int(length)).decode("utf-8"))
        except ValueError:
            value = None
        if not isinstance(value, dict):
            self._error(HTTPStatus.BAD_REQUEST, "remote_bad_request")
            return None
        return value

    def _enter(self):
        given = parse_qs(urlsplit(self.path).query).get("ticket", [""])[0]
        token = self.server.owner.tickets.redeem(given)
        if self.server.owner.devices.verify(token) is None:
            self._error(HTTPStatus.UNAUTHORIZED, "remote_unauthorized")
            return
        self._reply(HTTPStatus.SEE_OTHER, b"", "text/plain; charset=utf-8",
                    {"Location": "/", "Set-Cookie": _cookie(token)})

    def _device_name(self, device):
        owner = self.server.owner
        value = dict(ok=True, name=owner.devices.name_of(device), host=owner.host_name(), host_id=owner.host_id(),
                     version=owner.app_version())
        self._reply(HTTPStatus.OK, _json_bytes(value), "application/json")

    def _rename(self, device, body):
        name = body.get("name")
        if not clean_name(name) or not self.server.owner.devices.rename(device, name):
            self._error(HTTPStatus.BAD_REQUEST, "remote_bad_request")
            return
        self._device_name(device)

    def _pair(self, body):
        identity = body.get("device_id"), body.get("kind"), body.get("name")
        if not valid_identity(*identity):
            self._error(HTTPStatus.BAD_REQUEST, "remote_bad_request")
            return
        device_id, kind, name = identity
        paired = self.server.owner.devices.pair(body.get("code"), name, device_id, kind)
        if paired is None:
            self._error(HTTPStatus.FORBIDDEN, "remote_invalid_code")
            return
        token, device = paired
        self.server.owner.close_device(device)
        value = dict(ok=True, token=token, device_id=device, host=self.server.owner.host_name(),
                     host_id=self.server.owner.host_id())
        self._reply(HTTPStatus.OK, _json_bytes(value), "application/json", {"Set-Cookie": _cookie(token)})

    def _call(self, device, body):
        method, args = body.get("method"), body.get("args", [])
        api, _ = self._surface(device)
        if not isinstance(method, str) or method in LOCAL_ONLY_METHODS or method not in api:
            self._error(HTTPStatus.FORBIDDEN, "remote_forbidden_method")
            return
        if not isinstance(args, list):
            self._error(HTTPStatus.BAD_REQUEST, "remote_bad_request")
            return
        selecting = method in SELECTION_METHODS
        subscriber = None
        if selecting or method == "get_state":
            subscriber = self.server.owner.streams.find(device)
            if subscriber is not None and not subscriber.hold(selecting):
                subscriber = None
        state = None
        try:
            result = api[method](*args)
            partial = partial_state(result, body.get("have")) if method == "get_state" else None
            data = _json_bytes(dict(result=result) if partial is None else dict(partial=partial))
            if not selecting:
                state = result
            elif isinstance(result, dict):
                state = result.get("state")
        except Exception as exc:
            self._failed(exc)
            return
        finally:
            if subscriber is not None:
                subscriber.release(state, replace=selecting)
        self._reply(HTTPStatus.OK, data, "application/json")

    def _failed(self, exc):
        self._reply(HTTPStatus.INTERNAL_SERVER_ERROR, _json_bytes(dict(error=str(exc))), "application/json")

    def _issue_artifact(self, device, body):
        owner = self.server.owner
        api, _ = self._surface(device)
        if "resolve_artifact" not in api:
            self._error(HTTPStatus.FORBIDDEN, "remote_forbidden_method")
            return
        try:
            result = api["resolve_artifact"](body)
            url = owner.artifacts.issue(self._token(), device, result["target"], body.get("project_root"))
        except Exception as exc:
            self._failed(exc)
            return
        value = dict(result, url=url) if url else result
        self._reply(HTTPStatus.OK, _json_bytes(value), "application/json")

    def _viewer_asset(self, path):
        found = viewer_assets.read(unquote(path[len(viewer_assets.PREFIX):]))
        if found is None:
            self._error(HTTPStatus.NOT_FOUND, "remote_not_found")
            return
        data, kind = found
        self._reply(HTTPStatus.OK, data, kind, {"X-Content-Type-Options": "nosniff"})

    def _artifact(self, path):
        if not self._same_origin(opaque=True):
            return
        ticket, _, relative = path[len(artifacts.PREFIX):].partition("/")
        owner = self.server.owner
        entry = owner.artifacts.find(ticket)
        if entry is None or owner.devices.verify(entry.token) != entry.device:
            self._error(HTTPStatus.UNAUTHORIZED, "remote_unauthorized")
            return
        found = artifacts.find_file(entry, unquote(relative))
        try:
            stream = found.open("rb") if found else None
        except OSError:
            stream = None
        if stream is None:
            self._error(HTTPStatus.NOT_FOUND, "remote_not_found")
            return
        with stream:
            try:
                self._send_file(stream, found)
            except OSError:
                self.close_connection = True

    def _send_file(self, stream, path):
        size = os.fstat(stream.fileno()).st_size
        headers = artifacts.response_headers(path)
        status, start, length = HTTPStatus.OK, 0, size
        try:
            wanted = artifacts.byte_range(self.headers.get("Range"), size)
        except ValueError:
            status, length = HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE, 0
            headers["Content-Range"] = f"bytes */{size}"
        else:
            if wanted:
                start, end = wanted
                status, length = HTTPStatus.PARTIAL_CONTENT, end - start + 1
                headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(length))
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD" and not artifacts.copy_range(stream, self.wfile.write, start, length):
            self.close_connection = True

    def _accepts_gzip(self):
        return "gzip" in self.headers.get("Accept-Encoding", "")

    def _reply(self, status, data, kind, headers=None):
        compressed = self._accepts_gzip()
        if compressed:
            data = gzip.compress(data, compresslevel=5)
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if compressed:
            self.send_header("Content-Encoding", "gzip")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _error(self, status, key):
        self.close_connection = True
        self._reply(status, _json_bytes(dict(error=server_text(None, key))), "application/json")

    def _events(self, device):
        owner = self.server.owner
        api, _ = self._surface(device)
        have = None
        raw_have = parse_qs(urlsplit(self.path).query).get("have", [""])[0]
        if raw_have and len(raw_have) <= BODY_LIMIT:
            try:
                parsed = json.loads(raw_have)
                if isinstance(parsed, dict):
                    have = parsed
            except ValueError:
                pass
        subscriber = owner.streams.connect(device, self.connection)

        def send_batch(write, batch):
            write(b"data: " + _json_bytes(batch) + b"\n\n")

        self._stream(owner.streams, subscriber, owner.keepalive, "retry: 2000\n", send_batch,
                     get_state=api.get("get_state"), have=have)

    def _state_event(self, get_state, have, subscriber):
        if not subscriber.hold(True):
            return None
        state = None
        event = None
        try:
            state = get_state()
            partial = partial_state(state, have) if have is not None else None
            if partial is not None:
                event = {"type": "STATE_CHANGED", **partial}
            elif isinstance(state, dict):
                event = {"type": "STATE_CHANGED", "state": state}
        except Exception:
            logger.warning("Failed to read state for remote stream", exc_info=True)
            return False
        finally:
            subscriber.release(state, replace=True)
        return event

    def _notices(self, device):
        owner = self.server.owner
        after = parse_qs(urlsplit(self.path).query).get("after", [""])[0]
        subscriber, cursor = owner.notices.connect(device, self.connection,
                                                   self.headers.get("Last-Event-ID") or after)

        def send_batch(write, batch):
            for notice in batch:
                write(f"id: {notice['id']}\n".encode("ascii") + b"data: " + _json_bytes(notice) + b"\n\n")

        self._stream(owner.notices.streams, subscriber, owner.notice_keepalive,
                     f"retry: 2000\nid: {cursor}\n", send_batch)

    def _stream(self, streams, subscriber, keepalive, opening, send_batch, *, get_state=None, have=None):
        compressor = zlib.compressobj(5, zlib.DEFLATED, 31) if self._accepts_gzip() else None

        def write(text):
            data = text if isinstance(text, bytes) else text.encode("ascii")
            if compressor is not None:
                data = compressor.compress(data) + compressor.flush(zlib.Z_SYNC_FLUSH)
            self.wfile.write(data)
            self.wfile.flush()

        self.close_connection = True
        try:
            if self.server.owner.devices.verify(self._token()) is None:
                return
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            if compressor is not None:
                self.send_header("Content-Encoding", "gzip")
            self.end_headers()
            write(opening + "event: ping\ndata: {}\n\n")
            if get_state is not None:
                initial = self._state_event(get_state, have, subscriber)
                if initial is False or subscriber.closed:
                    return
                if initial is not None:
                    send_batch(write, [initial])
            while True:
                if get_state is not None and subscriber.take_needs_state():
                    refreshed = self._state_event(get_state, None, subscriber)
                    if refreshed is False or subscriber.closed:
                        return
                    if refreshed is not None:
                        send_batch(write, [refreshed])
                    continue
                batches = subscriber.take(keepalive)
                if batches is None:
                    return
                if not batches:
                    if get_state is not None and subscriber.needs_state():
                        continue
                    write("event: ping\ndata: {}\n\n")
                for batch in batches:
                    send_batch(write, batch)
        except OSError:
            pass
        finally:
            streams.disconnect(subscriber)

    def _token(self):
        morsel = SimpleCookie(self.headers.get("Cookie", "")).get(COOKIE)
        return morsel.value if morsel else None


class RemoteServer:
    def __init__(self, devices, surfaces, keepalive=KEEPALIVE_SECONDS, *, host_name=lambda: "",
                 host_id=lambda: "", app_version=lambda: "", clock=time.monotonic,
                 notice_keepalive=NOTICE_KEEPALIVE_SECONDS, peers=None):
        self.peers = peers
        self.app_version = app_version
        self.host_name = host_name
        self.host_id = host_id
        self.tickets = Tickets(clock)
        self.artifacts = artifacts.ArtifactTickets(clock)
        self.devices = devices
        self.surfaces = surfaces
        self.keepalive = keepalive
        self.streams = EventStreams()
        self.notices = NoticeBoard(clock)
        self.notice_keepalive = notice_keepalive
        self._http = None

    @property
    def port(self):
        return self._http.server_address[1] if self._http else None

    def start(self):
        if self._http is not None:
            return
        self._http = _HttpServer(self)
        threading.Thread(target=self._http.serve_forever, kwargs=dict(poll_interval=0.1),
                         daemon=True, name="remote-server").start()

    def close_device(self, device_id):
        if self.peers:
            self.peers.inbox.close(device_id)
        self.streams.close_device(device_id)
        self.notices.streams.close_device(device_id)

    def close_streams(self):
        if self.peers:
            self.peers.inbox.close()
        self.streams.close_all()
        self.notices.streams.close_all()

    def stop(self):
        http, self._http = self._http, None
        if http is None:
            return
        self.close_streams()
        http.shutdown()
        http.server_close()
        http.drop_connections()
