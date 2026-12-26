from __future__ import annotations

from http import HTTPStatus
import http.client
import json
from urllib.parse import quote

from .server import COOKIE, HOST

TIMEOUT_SECONDS = 12
REPLY_LIMIT = 64 * 1024
KIND = "pc"


def _send(port, path, *, token=None, body=None):
    connection = http.client.HTTPConnection(HOST, port, timeout=TIMEOUT_SECONDS)
    headers = {}
    if token:
        headers["Cookie"] = f"{COOKIE}={token}"
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("ascii")
    try:
        connection.request("GET" if body is None else "POST", path, data, headers)
        response = connection.getresponse()
        content = response.read(REPLY_LIMIT)
        if response.status == HTTPStatus.UNAUTHORIZED:
            return "revoked", {}
        if response.status == HTTPStatus.FORBIDDEN:
            return "refused", {}
        value = json.loads(content.decode("utf-8")) if response.status == HTTPStatus.OK else None
        return ("ok", value) if isinstance(value, dict) else ("failed", {})
    except (OSError, http.client.HTTPException):
        return "unreachable", {}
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


def screen_origin(port):
    return f"http://{HOST}:{port}"


def enter_url(port, value):
    return f"{screen_origin(port)}/enter?ticket={quote(value, safe='')}"
