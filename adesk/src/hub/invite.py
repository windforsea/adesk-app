import re
import secrets
import string

from ..texts import server_text

TAILCAT_ADDRESS = re.compile(r"\btc[A-Za-z0-9+/=_-]{20,}")
_PREFIX = "adesk-hub"
_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
_UPPERCASE = str.maketrans(string.ascii_lowercase, string.ascii_uppercase)


def new_code() -> str:
    return "".join(secrets.choice(_CODE_ALPHABET) for _ in range(8))


def normalize_code(code: str) -> str:
    normalized = "".join(char for char in code if char != "-" and not char.isspace())
    normalized = normalized.translate(_UPPERCASE)
    if len(normalized) != 8 or any(char not in _CODE_ALPHABET for char in normalized):
        raise ValueError(server_text(None, "hub_invalid_invite"))
    return normalized


def format_invite(address: str, port: int, code: str) -> str:
    if not TAILCAT_ADDRESS.fullmatch(address) or type(port) is not int or not 1 <= port <= 65535:
        raise ValueError(server_text(None, "hub_invalid_invite"))
    normalized = normalize_code(code)
    return f"{_PREFIX}:{address}:{port}:{normalized[:4]}-{normalized[4:]}"


def parse_invite(invite: str) -> tuple[str, int, str]:
    parts = invite.strip().split(":")
    if len(parts) != 4:
        raise ValueError(server_text(None, "hub_invalid_invite"))
    prefix, address, port_text, code = parts
    if (prefix != _PREFIX or not TAILCAT_ADDRESS.fullmatch(address)
            or not re.fullmatch(r"[0-9]{1,5}", port_text)):
        raise ValueError(server_text(None, "hub_invalid_invite"))
    port = int(port_text)
    if not 1 <= port <= 65535:
        raise ValueError(server_text(None, "hub_invalid_invite"))
    return address, port, normalize_code(code)
