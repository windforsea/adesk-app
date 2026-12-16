from __future__ import annotations

import os
import re
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path


def agy_root() -> Path:
    return Path.home() / ".gemini" / "antigravity-cli"


def _valid_id(conversation_id) -> bool:
    return isinstance(conversation_id, str) and re.fullmatch(r"[0-9A-Za-z_-]{8,128}", conversation_id) is not None


def conversation_exists(conversation_id, root=None) -> bool:
    if not _valid_id(conversation_id):
        return False
    try:
        base = Path(root) if root is not None else agy_root()
        path = base / "conversations" / f"{conversation_id}.db"
        return path.resolve().is_relative_to(base.resolve()) and path.is_file()
    except OSError:
        return False


def _varint(data, pos):
    value = 0
    for shift in range(0, 70, 7):
        if pos >= len(data):
            raise ValueError("잘린 varint")
        byte = data[pos]
        pos += 1
        if shift == 63 and byte > 1:
            raise ValueError("varint 범위 초과")
        value |= (byte & 127) << shift
        if not byte & 128:
            return value, pos
    raise ValueError("varint 범위 초과")


def _field(data, pos):
    key, pos = _varint(data, pos)
    if key >> 3 == 0:
        raise ValueError("잘못된 field 번호")
    wire = key & 7
    if wire == 0:
        _, end = _varint(data, pos)
    elif wire in (1, 5):
        end = pos + (8 if wire == 1 else 4)
    elif wire == 2:
        length, pos = _varint(data, pos)
        end = pos + length
    else:
        raise ValueError("지원하지 않는 wire type")
    if end > len(data):
        raise ValueError("잘린 field")
    return key, pos, end


def _without_id(data, conversation_id):
    kept = []
    pos = 0
    removed = False
    while pos < len(data):
        start = pos
        key, body_start, pos = _field(data, pos)
        if key != 10:
            raise ValueError("최상위 field 형식 변경")
        body = data[body_start:pos]
        key, id_start, id_end = _field(body, 0)
        if key != 10:
            raise ValueError("대화 ID field 형식 변경")
        entry_id = body[id_start:id_end].decode("utf-8")
        tail = id_end
        while tail < len(body):
            _, _, tail = _field(body, tail)
        if entry_id == conversation_id:
            removed = True
        else:
            kept.append(data[start:pos])
    return b"".join(kept) if removed else None


def _inside(path, base):
    if not path.resolve().is_relative_to(base):
        raise ValueError("대화 경로가 저장 폴더 밖입니다")


def _replace_proto(path, data):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix="agy-summary-", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def delete_conversation(conversation_id, root=None) -> str | None:
    if not _valid_id(conversation_id):
        return "대화 ID가 올바르지 않아 Antigravity 대화를 정리하지 않았습니다."
    warning = None
    try:
        base = (Path(root) if root is not None else agy_root()).resolve()
        paths = [base / "conversations" / f"{conversation_id}.db", base / "brain" / conversation_id,
                 base / "annotations" / f"{conversation_id}.pbtxt", base / "presence" / f"{conversation_id}.lock"]
        for path in paths:
            try:
                _inside(path, base)
                if path.is_symlink():
                    path.unlink()
                elif path.is_dir() and path == paths[1]:
                    shutil.rmtree(path)
                else:
                    path.unlink(missing_ok=True)
            except (OSError, ValueError) as err:
                warning = f"Antigravity 대화 파일을 정리하지 못했습니다: {err}"
        proto = base / "jetbox_summaries_proto.pb"
        _inside(proto, base)
        if proto.exists():
            try:
                updated = _without_id(proto.read_bytes(), conversation_id)
            except ValueError:
                warning = "Antigravity 목록 proto 형식이 달라 proto를 정리하지 못했습니다."
            else:
                if updated is not None:
                    try:
                        _replace_proto(proto, updated)
                    except OSError as err:
                        warning = f"Antigravity 목록 proto를 교체하지 못했습니다: {err}"
        database = base / "conversation_summaries.db"
        _inside(database, base)
        if database.exists():
            with closing(sqlite3.connect(database, timeout=10)) as connection, connection:
                connection.execute("DELETE FROM conversation_summaries WHERE conversation_id = ? "
                                   "AND app_data_dir = 'antigravity-cli'", (conversation_id,))
        return warning
    except (OSError, sqlite3.Error, ValueError) as err:
        return f"Antigravity 대화 목록을 정리하지 못했습니다: {err}"
