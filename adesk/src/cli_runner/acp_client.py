from __future__ import annotations

import base64
import json


def image_block(path, item):
    return dict(type="image", mimeType=item.get("mime", "image/png"),
                data=base64.b64encode(path.read_bytes()).decode("ascii"))


def permission_option(params, kind):
    options = params.get("options") if isinstance(params, dict) else None
    for option in options if isinstance(options, list) else []:
        if isinstance(option, dict) and option.get("kind") == kind and option.get("optionId"):
            return option["optionId"]
    return None


def permission_reply(option_id):
    outcome = dict(outcome="selected", optionId=option_id) if option_id else dict(outcome="cancelled")
    return dict(result=dict(outcome=outcome))


def encode_message(message):
    return (json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8")


def request_line(method, params, request_id=None):
    message = dict(jsonrpc="2.0", method=method, params=params)
    if request_id is not None:
        message["id"] = request_id
    return encode_message(message)


def initialize_params():
    return dict(protocolVersion=1, clientCapabilities={}, clientInfo=dict(name="ADesk", version="1"))


class AcpClient:
    def __init__(self, write):
        self.write = write
        self.sequence = 0
        self.pending = {}

    async def send(self, method, params, *, notification=False):
        request_id = None
        if not notification:
            self.sequence += 1
            request_id = self.sequence
        await self.write(request_line(method, params, request_id))
        if not notification:
            self.pending[request_id] = (method, params)
        return request_id

    async def reply(self, request_id, response):
        await self.write(encode_message(dict(jsonrpc="2.0", id=request_id, **response)))
