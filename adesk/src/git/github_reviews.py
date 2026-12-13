from __future__ import annotations

import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from .host_commit import GitError, run_git
from ..texts import server_text

API = "https://api.github.com"
PER_PAGE = 30
TIMEOUT = 20
_SCP = re.compile(r"^(?:[^@/\s]+@)?github\.com:(?P<path>[^\s]+)$", re.IGNORECASE)
_PART = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
_NEXT = re.compile(r'<([^>]+)>;\s*rel="next"')


class GithubError(GitError):
    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind


def _error(kind):
    return GithubError(kind, server_text(None, "github_reviews_" + kind))


def github_repo(url):
    if not isinstance(url, str):
        return None
    match = _SCP.match(url.strip())
    if match:
        path = match.group("path")
    else:
        parts = urlsplit(url.strip())
        if parts.scheme.lower() not in ("https", "http", "ssh", "git") or (parts.hostname or "").lower() != "github.com":
            return None
        path = parts.path
    pieces = path.strip("/").removesuffix(".git").split("/")
    if len(pieces) != 2 or not all(_PART.match(piece) and piece not in (".", "..") for piece in pieces):
        return None
    return tuple(pieces)


def remote_repo(root, remote):
    result = run_git(root, "remote", "get-url", "--", remote)
    if result.returncode != 0:
        return None
    return github_repo(result.stdout.strip())


def _git_token(root):
    result = run_git(root, "credential", "fill", input_text="protocol=https\nhost=github.com\n\n",
                     extra_env={"GIT_ASKPASS": "", "SSH_ASKPASS": ""})
    if result.returncode != 0:
        return None
    for line in result.stdout.splitlines():
        key, _, value = line.partition("=")
        if key == "password" and value:
            return value
    return None


def default_token(root):
    for name in ("GH_TOKEN", "GITHUB_TOKEN"):
        if os.environ.get(name):
            return os.environ[name]
    return _git_token(root)


def _get(url, token, opener):
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
               "User-Agent": "ADesk"}
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        with opener(Request(url, headers=headers), timeout=TIMEOUT) as response:
            return json.loads(response.read().decode("utf-8")), response.headers.get("Link") or ""
    except HTTPError as err:
        remaining = err.headers.get("X-RateLimit-Remaining") if err.headers else None
        if err.code == 429 or (err.code == 403 and remaining == "0"):
            raise _error("rate_limited") from None
        if err.code in (401, 403):
            raise _error("auth") from None
        if err.code == 404:
            raise _error("not_found") from None
        raise _error("unavailable") from None
    except (URLError, TimeoutError, OSError, ValueError):
        raise _error("unavailable") from None


def _item(raw, owner, repo):
    head = raw.get("head") or {}
    base = raw.get("base") or {}
    head_repo = (head.get("repo") or {}).get("full_name")
    number = raw.get("number")
    commit = head.get("sha")
    if (not isinstance(number, int) or isinstance(number, bool) or number <= 0
            or not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}([0-9a-f]{24})?", commit)):
        return None
    return dict(number=number, title=str(raw.get("title") or "")[:300], commit=commit,
                author=str((raw.get("user") or {}).get("login") or ""),
                head=str(head.get("ref") or ""), base=str(base.get("ref") or ""),
                head_repo=str(head_repo or ""), same_repo=head_repo == f"{owner}/{repo}",
                draft=raw.get("draft") is True, ref=f"refs/pull/{number}/head")


def open_pulls(owner, repo, *, page=1, token=None, opener=urlopen, token_source=None):
    if not (_PART.match(str(owner)) and _PART.match(str(repo))):
        raise _error("not_found")
    if isinstance(page, bool) or not isinstance(page, int) or page < 1:
        page = 1
    url = f"{API}/repos/{owner}/{repo}/pulls?state=open&per_page={PER_PAGE}&page={page}"
    try:
        data, link = _get(url, token, opener)
    except GithubError as err:
        retry = token is None and token_source is not None and err.kind in ("not_found", "auth", "rate_limited")
        fallback = token_source() if retry else None
        if not fallback:
            raise
        data, link = _get(url, fallback, opener)
    if not isinstance(data, list):
        raise _error("unavailable")
    items = [item for item in (_item(raw, owner, repo) for raw in data if isinstance(raw, dict)) if item]
    return dict(items=items, page=page, next_page=page + 1 if _NEXT.search(link) else None)


def remote_pulls(root, remote, *, page=1, opener=urlopen):
    repo = remote_repo(root, remote)
    if repo is None:
        raise _error("not_github")
    return dict(open_pulls(*repo, page=page, opener=opener, token_source=lambda: default_token(root)),
                remote=remote)
