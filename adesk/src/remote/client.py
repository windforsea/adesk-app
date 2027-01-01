from __future__ import annotations

from http import HTTPStatus
import http.client
import json
from urllib.parse import quote

from .peer_messages import LIMIT, LARGE, CLOSED, UNKNOWN, size
from .server import COOKIE, HOST

TIMEOUT_SECONDS = 12
REPLY_LIMIT = LIMIT
KIND = "pc"


def _send(port, path, *, token=None, body=None):
    connection = http.client.HTTPConnection(HOST, port, timeout=TIMEOUT_SECONDS)
    headers = {}
    if token:
        headers["Cookie"] = f"{COOKIE}={token}"
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    try:
        if path == "/peer":
            try:
                connection.connect()
            except OSError:
                return "unreachable", {}
        connection.request("GET" if body is None else "POST", path, data, headers)
        response = connection.getresponse()
        content = response.read(REPLY_LIMIT + 1)
        if len(content) > REPLY_LIMIT:
            return "failed", {}
        if response.status == HTTPStatus.UNAUTHORIZED:
            return "revoked", {}
        if response.status == HTTPStatus.FORBIDDEN:
            return "refused", {}
        value = json.loads(content.decode("utf-8")) if response.status == HTTPStatus.OK else None
        return ("ok", value) if isinstance(value, dict) else ("failed", {})
    except (OSError, http.client.HTTPException):
        return "uncertain" if path == "/peer" else "unreachable", {}
    except ValueError:
        return "failed", {}
    finally:
        connection.close()


def pair(port, code, name, device_id):
    return _send(port, "/pair", body=dict(code=code, name=name, device_id=device_id, kind=KIND))


def device(port, token):
    return _send(port, "/device", token=token)


def rename(port, token, name):
    return _send(port, "/device", token=token, body=dict(name=name))


def ticket(port, token):
    return _send(port, "/ticket", token=token, body={})


def peer(port, token, session, action, **values):
    body = dict(session=session, action=action, **values)
    if size(body) > LIMIT:
        return LARGE
    status, result = _send(port, "/peer", token=token, body=body)
    if status == "ok":
        return result
    return UNKNOWN if status in ("uncertain", "failed") else CLOSED


def screen_origin(port):
    return f"http://{HOST}:{port}"


def enter_url(port, value):
    return f"{screen_origin(port)}/enter?ticket={quote(value, safe='')}"
