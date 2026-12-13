from __future__ import annotations

import re

from .host_commit import GitError, PUSH_TIMEOUT, git_checked, run_git
from ..texts import server_text

_HEADS = "refs/heads/"
_PULL = re.compile(r"refs/pull/([1-9][0-9]{0,9})/head")
_AUTH = ("authentication failed", "could not read username", "could not read password",
         "permission denied", "terminal prompts disabled", "http 401", "error: 401", "http 403", "error: 403")
_MISSING = ("couldn't find remote ref", "could not find remote ref", "no such ref", "not our ref",
            "unadvertised object")
_UNREACHABLE = ("could not resolve host", "unable to access", "connection timed out", "connection refused",
                "repository not found", "does not appear to be a git repository", "could not read from remote",
                "network is unreachable", "failed to connect")


class ReviewRefError(GitError):
    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind


def _error(kind, key, **values):
    return ReviewRefError(kind, server_text(None, key, **values))


def classify(detail):
    text = (detail or "").lower()
    if any(marker in text for marker in _AUTH):
        return "auth"
    if any(marker in text for marker in _MISSING):
        return "missing"
    if any(marker in text for marker in _UNREACHABLE):
        return "unreachable"
    return "failed"


def _raise_remote(result, remote, ref=""):
    kind = classify(result.stderr or result.stdout)
    key = dict(auth="review_ref_auth", missing="review_ref_missing", unreachable="review_ref_unreachable").get(
        kind, "review_ref_failed")
    values = dict(remote=remote)
    if key in ("review_ref_missing", "review_ref_failed"):
        values["ref"] = ref
    raise _error(kind, key, **values)


def remotes(root):
    return [name for name in git_checked(root, "remote").splitlines() if name]


def check_remote(root, remote):
    if not isinstance(remote, str) or remote not in remotes(root):
        raise _error("missing", "review_remote_unknown", remote=str(remote))
    return remote


def check_ref(root, ref):
    if not isinstance(ref, str) or not ref.startswith("refs/") or ref.startswith("-") or ".." in ref:
        raise _error("invalid", "review_ref_invalid", ref=str(ref))
    if run_git(root, "check-ref-format", ref).returncode != 0:
        raise _error("invalid", "review_ref_invalid", ref=ref)
    return ref


def branch_ref(root, branch):
    if not isinstance(branch, str) or not branch or branch.startswith("-"):
        raise _error("invalid", "review_ref_invalid", ref=str(branch))
    return check_ref(root, _HEADS + branch)


def pull_ref(number):
    if isinstance(number, bool) or not isinstance(number, int) or not 0 < number < 10 ** 10:
        raise _error("invalid", "review_ref_invalid", ref=str(number))
    return f"refs/pull/{number}/head"


def _ls_remote(root, remote, *patterns):
    check_remote(root, remote)
    result = run_git(root, "ls-remote", "--", remote, *patterns, timeout=PUSH_TIMEOUT)
    if result.returncode != 0:
        _raise_remote(result, remote, " ".join(patterns))
    rows = []
    for line in result.stdout.splitlines():
        commit, _, name = line.partition("\t")
        if commit and name:
            rows.append((name, commit))
    return rows


def remote_branches(root, remote):
    return [dict(name=name[len(_HEADS):], ref=name, commit=commit)
            for name, commit in _ls_remote(root, remote, _HEADS + "*") if name.startswith(_HEADS)]


def pull_heads(root, remote):
    items = []
    for name, commit in _ls_remote(root, remote, "refs/pull/*/head"):
        match = _PULL.fullmatch(name)
        if match:
            items.append(dict(number=int(match.group(1)), ref=name, commit=commit))
    return sorted(items, key=lambda item: -item["number"])


def fetch_ref(root, remote, ref):
    check_remote(root, remote)
    check_ref(root, ref)
    result = run_git(root, "fetch", "--quiet", "--no-tags", "--no-recurse-submodules", "--", remote, ref,
                     timeout=PUSH_TIMEOUT)
    if result.returncode != 0:
        _raise_remote(result, remote, ref)
    commit = run_git(root, "rev-parse", "--verify", "--quiet", "FETCH_HEAD^{commit}")
    if commit.returncode != 0 or not commit.stdout.strip():
        raise _error("missing", "review_ref_missing", remote=remote, ref=ref)
    return commit.stdout.strip()
