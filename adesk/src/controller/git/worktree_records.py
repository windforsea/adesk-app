from __future__ import annotations

import os
from pathlib import Path
import shutil

from ...fileio import is_link


def undo_partial_move(copy, source):
    try:
        _copy_missing(Path(copy), Path(source))
    except OSError:
        return False
    shutil.rmtree(copy, ignore_errors=True)
    return True


def _copy_missing(copy, source):
    source.mkdir(parents=True, exist_ok=True)
    for item in copy.iterdir():
        target = source / item.name
        if is_link(item):
            if not os.path.lexists(target):
                os.symlink(os.readlink(item), target, target_is_directory=item.is_dir())
        elif item.is_dir():
            _copy_missing(item, target)
        elif not os.path.lexists(target):
            try:
                shutil.copy2(item, target)
            except OSError:
                target.unlink(missing_ok=True)
                raise
