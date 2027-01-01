from __future__ import annotations

import os

from . import posix_scope, winjob


def new_scope(**options):
    cls = posix_scope.PosixScope if os.name != "nt" else winjob.WindowsJob
    return cls(**options)


def host_identity():
    return {} if os.name == "nt" else posix_scope.host_identity()


def reclaim_abandoned(owner):
    if os.name == "nt":
        return None
    return posix_scope.reclaim_abandoned(owner)
