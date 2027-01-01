from __future__ import annotations

from contextlib import suppress
from datetime import datetime, timezone
import math
from pathlib import Path
import threading

from .. import fileio
from . import process, process_scope


def _valid_owner(owner):
    if not isinstance(owner, dict) or "scope_evidence" in owner:
        return False
    for key in ("pid", "host_pid"):
        value = owner.get(key)
        if type(value) is not int or not 0 < value <= 2147483647:
            return False
    for key in ("created_at", "host_created_at"):
        value = owner.get(key)
        if type(value) not in (int, float) or not 0 < value < math.inf:
            return False
    return (
        isinstance(owner.get("scope_id"), str) and bool(owner["scope_id"])
        and all(owner.get(key) is None or isinstance(owner[key], str) for key in ("start_id", "host_start_id"))
    )


class ProgramOwners:
    def __init__(self, data_dir):
        self.path = Path(data_dir) / "program-owners.json"
        self.lock = self.path.with_suffix(".lock")
        self.log = self.path.parent / "logs" / "program-owners.log"

    def _error(self, message):
        with suppress(OSError):
            fileio.append_line(self.log, f"{datetime.now(timezone.utc).isoformat()} {message}")

    def _read(self):
        try:
            rows = fileio.load_json(self.path)
            if isinstance(rows, dict):
                return rows
        except FileNotFoundError:
            return {}
        except (ValueError, RecursionError):
            pass
        self._error("상주 프로그램 소유 기록 파일이 손상되었습니다.")
        fileio.atomic_json(self.path, {})
        return {}

    def _update(self, *, add=None, remove=None, forget=None):
        try:
            with fileio.file_mutex(self.lock):
                rows = self._read()
                if forget is not None:
                    if forget not in rows:
                        return rows
                    del rows[forget]
                if add:
                    rows.update(add)
                if remove:
                    for key, expected in remove.items():
                        if key in rows and rows[key] == expected:
                            del rows[key]
                if add or remove or forget is not None:
                    fileio.atomic_json(self.path, rows)
                return rows
        except (OSError, ValueError, RecursionError, TypeError) as err:
            self._error(f"상주 프로그램 소유 기록 처리 실패 ({type(err).__name__})")
            return {}

    def save(self, key, scope):
        owner = dict(pid=scope["root_pid"], created_at=scope["root_created_at"],
                     start_id=scope.get("root_start_id"), scope_id=scope["scope_id"],
                     **process_scope.host_identity())
        self._update(add={key: owner})

    def forget(self, key):
        self._update(forget=key)

    def recover(self):
        if not self.path.exists():
            return
        remove = {}
        for key, owner in self._update().items():
            try:
                result = process_scope.reclaim_abandoned(owner) if _valid_owner(owner) else None
                if result is True:
                    remove[key] = owner
                elif result is False:
                    if not process.process_alive(owner["host_pid"], owner["host_created_at"], owner.get("host_start_id")):
                        self._error(f"상주 프로그램 회수 실패 (PID {owner['pid']})")
                else:
                    self._error("상주 프로그램 소유 정보가 손상되었습니다.")
                    remove[key] = owner
            except Exception as err:
                self._error(f"상주 프로그램 회수 오류 ({type(err).__name__})")
        if remove:
            self._update(remove=remove)

    def start_recovery(self):
        threading.Thread(target=self.recover, name="managed-programs-recover", daemon=True).start()
