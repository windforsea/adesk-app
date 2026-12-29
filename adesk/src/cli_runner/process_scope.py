from __future__ import annotations

import os

from . import posix_scope, winjob


def new_scope(*, kill_on_close=True, track_escapes=True):
    if os.name != "nt":
        return posix_scope.PosixScope(kill_on_close=kill_on_close, track_escapes=track_escapes)
    options = {}
    if not kill_on_close:
        options["kill_on_close"] = False
    if not track_escapes:
        options["track_escapes"] = False
    return winjob.WindowsJob(**options)


def host_identity():
    return {} if os.name == "nt" else posix_scope.host_identity()


def reclaim_abandoned(owner):
    return os.name != "nt" and posix_scope.reclaim_abandoned(owner)
