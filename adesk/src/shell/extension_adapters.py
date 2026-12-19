from __future__ import annotations

import re
import unicodedata
from typing import Any, Optional
from urllib.parse import parse_qsl, unquote, urlsplit

from . import extension_claude, extension_muse

URL_MAX_LENGTH = 2048

_REGISTERED_ADAPTERS = (
    extension_muse,
    extension_claude,
)

_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_LONG_HEX_RE = re.compile(r"^[0-9a-f]{16,}$")
_JWT_RE = re.compile(r"^[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}$")
_SAFE_QUERY_VALUE_RE = re.compile(r"^[A-Za-z0-9._-]{0,40}$")
_SAFE_FRAGMENT_RE = re.compile(r"^/?[A-Za-z0-9_-]{1,32}(?:/[A-Za-z0-9_-]{1,32})?$")
_OPAQUE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,}$")

_AD_TRACKER_HOSTS = frozenset({
    "doubleclick.net",
    "googlesyndication.com",
    "googleadservices.com",
    "googletagmanager.com",
    "google-analytics.com",
    "sentry.io",
    "datadoghq.com",
    "segment.io",
    "mixpanel.com",
    "hotjar.com",
    "clarity.ms",
    "adnxs.com",
    "criteo.com",
    "taboola.com",
    "outbrain.com",
    "connect.facebook.net",
})

_AD_TRACKER_HOST_LABELS = frozenset({
    "ad",
    "ads",
    "adservice",
    "adserver",
    "advert",
    "analytics",
    "metrics",
    "telemetry",
    "track",
    "tracker",
    "tracking",
    "pixel",
    "beacon",
})

_AD_TRACKER_PATH_SEGMENTS = frozenset({
    "ad",
    "ads",
    "adframe",
    "adserver",
    "advert",
    "advertisement",
    "doubleclick",
    "analytics",
    "telemetry",
    "metrics",
    "pixel",
    "beacon",
    "track",
    "tracking",
    "collect",
    "gtm",
})

_AUTH_HOST_PREFIXES = frozenset({
    "auth",
    "login",
    "signin",
    "sso",
    "accounts",
    "account",
    "id",
    "identity",
    "idp",
    "authorize",
})

_AUTH_REDIRECT_PATH_SEGMENTS = frozenset({
    "login",
    "signin",
    "sign-in",
    "sign_in",
    "log-in",
    "log_in",
    "logout",
    "signout",
    "sign-out",
    "auth",
    "authorize",
    "sso",
    "saml",
    "oidc",
    "callback",
    "auth-callback",
    "login-callback",
    "cb",
    "consent",
    "verify",
    "mfa",
    "2fa",
    "challenge",
    "captcha",
    "checkpoint",
    "redirect",
    "redir",
    "bounce",
    "handoff",
    "interstitial",
    "loading",
    "splash",
})

_ITEM_CONTAINER_SEGMENTS = frozenset({
    "c",
    "chat",
    "chats",
    "conversation",
    "conversations",
    "thread",
    "threads",
    "session",
    "sessions",
    "room",
    "rooms",
    "message",
    "messages",
    "msg",
    "user",
    "users",
    "u",
    "p",
    "project",
    "projects",
    "doc",
    "docs",
    "share",
    "s",
    "g",
    "run",
    "runs",
    "task",
    "tasks",
})

_AUTH_QUERY_KEYS = frozenset({
    "code",
    "state",
    "nonce",
    "redirect",
    "redirect_uri",
    "return_to",
    "returnto",
    "next",
    "continue",
    "callback",
    "goto",
    "login_hint",
})

_SENSITIVE_QUERY_SUBSTRINGS = (
    "token",
    "secret",
    "sig",
    "auth",
    "session",
    "cookie",
    "jwt",
    "key",
    "pass",
    "pwd",
    "cred",
    "csrf",
    "xsrf",
    "ticket",
    "chat",
    "conv",
    "thread",
    "room",
    "message",
    "msg",
    "user",
    "uid",
    "account",
    "email",
    "sid",
    "ssid",
    "redirect",
    "callback",
    "return",
)

_ALLOWED_PUBLIC_QUERY_KEYS = frozenset({
    "view",
    "mode",
    "panel",
    "layout",
    "tab",
    "page",
    "section",
    "theme",
    "lang",
    "locale",
    "hl",
    "gl",
    "client",
    "embed",
    "embedded",
    "compact",
    "surface",
    "ui",
    "app",
    "type",
    "kind",
    "format",
    "sidepanel",
    "side_panel",
    "source",
    "entry",
    "variant",
    "version",
    "v",
})


def _looks_like_opaque_token(value: str, *, after_container: bool = False) -> bool:
    low = value.lower()
    if not value:
        return False
    if _UUID_RE.fullmatch(low) or _LONG_HEX_RE.fullmatch(low) or _JWT_RE.fullmatch(value):
        return True
    has_digit = any(ch.isdigit() for ch in value)
    has_alpha = any(ch.isalpha() for ch in value)
    has_upper = any(ch.isupper() for ch in value)
    has_lower = any(ch.islower() for ch in value)
    if len(value) >= 24 and has_digit and has_alpha:
        return True
    if len(value) >= 16 and has_digit and has_upper and has_lower:
        return True
    if after_container:
        if value.isdigit() and len(value) >= 4:
            return True
        if _OPAQUE_ID_RE.fullmatch(value) and has_digit and has_alpha:
            return True
    return False


def _host_matches_ad_or_tracker(host: str) -> bool:
    for blocked in _AD_TRACKER_HOSTS:
        if host == blocked or host.endswith("." + blocked):
            return True
    labels = host.split(".")
    return any(label in _AD_TRACKER_HOST_LABELS for label in labels[:-1])


def _is_auth_token_segment(segment: str) -> bool:
    if segment in _AUTH_REDIRECT_PATH_SEGMENTS:
        return True
    if segment.endswith(("auth", "auth2")) and len(segment) <= 6:
        return True
    return segment.endswith(("-callback", "_callback")) and "auth" in segment


def _host_matches_auth(host: str) -> bool:
    labels = host.split(".")
    if len(labels) < 2:
        return False
    first = labels[0]
    return first in _AUTH_HOST_PREFIXES or (first.endswith(("auth", "auth2")) and len(first) <= 6)


def _validate_url_segments(segments: list[str], *, check_at: bool, check_auth_token: bool) -> Optional[str]:
    for idx, seg in enumerate(segments):
        low_seg = seg.lower()
        if check_at and "@" in seg:
            return "unsafe_url"
        if low_seg in _AD_TRACKER_PATH_SEGMENTS:
            return "ad_or_tracker"
        if _is_auth_token_segment(low_seg) if check_auth_token else low_seg in _AUTH_REDIRECT_PATH_SEGMENTS:
            return "auth_redirect"
        after_container = idx > 0 and segments[idx - 1].lower() in _ITEM_CONTAINER_SEGMENTS
        if _looks_like_opaque_token(seg, after_container=after_container):
            return "unsafe_url"
    return None


def validate_candidate_url(raw_url: Any) -> tuple[bool, Optional[str], str]:
    if not isinstance(raw_url, str):
        return False, None, "unsafe_url"
    cleaned = raw_url.strip()
    if not cleaned or len(cleaned) > URL_MAX_LENGTH:
        return False, None, "unsafe_url"
    if any(ch.isspace() or unicodedata.category(ch) in ("Cc", "Cf") for ch in cleaned):
        return False, None, "unsafe_url"
    try:
        parsed = urlsplit(cleaned)
        _ = parsed.port
    except ValueError:
        return False, None, "unsafe_url"
    scheme = parsed.scheme.lower()
    if scheme in ("chrome-extension", "extension", "moz-extension"):
        return False, None, "extension_url"
    if scheme != "https":
        return False, None, "not_https"
    if parsed.username is not None or parsed.password is not None:
        return False, None, "userinfo_url"
    host = (parsed.hostname or "").lower()
    if not host or ".." in host or host.startswith(".") or host.endswith("."):
        return False, None, "unsafe_url"
    if _host_matches_ad_or_tracker(host):
        return False, None, "ad_or_tracker"
    if _host_matches_auth(host):
        return False, None, "auth_redirect"

    raw_segments = [unquote(seg) for seg in parsed.path.split("/") if seg]
    reason = _validate_url_segments(raw_segments, check_at=True, check_auth_token=True)
    if reason:
        return False, None, reason

    if parsed.query:
        pairs = parse_qsl(parsed.query, keep_blank_values=True, strict_parsing=False)
        if not pairs:
            return False, None, "unsafe_url"
        for key, val in pairs:
            key_low = key.strip().lower()
            if key_low in _AUTH_QUERY_KEYS:
                return False, None, "auth_redirect"
            if any(sub in key_low for sub in _SENSITIVE_QUERY_SUBSTRINGS):
                return False, None, "unsafe_url"
            if key_low not in _ALLOWED_PUBLIC_QUERY_KEYS:
                return False, None, "unsafe_url"
            if not _SAFE_QUERY_VALUE_RE.fullmatch(val) or _looks_like_opaque_token(val):
                return False, None, "unsafe_url"

    if parsed.fragment:
        frag = unquote(parsed.fragment)
        if "=" in frag or "&" in frag or "@" in frag:
            return False, None, "unsafe_url"
        if not _SAFE_FRAGMENT_RE.fullmatch(frag):
            return False, None, "unsafe_url"
        frag_segments = [seg for seg in frag.split("/") if seg]
        reason = _validate_url_segments(frag_segments, check_at=False, check_auth_token=False)
        if reason:
            return False, None, reason

    return True, cleaned, ""


def resolve_direct_web_url(extension_id: Any, *, expected_id: Any = None) -> tuple[Optional[str], str]:
    if not isinstance(extension_id, str):
        return None, ""
    ext_id = extension_id.strip().lower()
    if not ext_id:
        return None, ""
    if isinstance(expected_id, str):
        exp_id = expected_id.strip().lower()
        if exp_id and exp_id != ext_id:
            return None, ""
    for adapter in _REGISTERED_ADAPTERS:
        if str(getattr(adapter, "EXTENSION_ID", "") or "").strip().lower() == ext_id:
            raw_url = getattr(adapter, "DIRECT_WEB_URL", "")
            ok, safe_url, reason = validate_candidate_url(raw_url)
            if ok and safe_url:
                return safe_url, ""
            return None, reason or "unsafe_url"
    return None, ""
