# -*- coding: utf-8 -*-
from __future__ import annotations

import re
from pathlib import Path, PurePosixPath
from typing import Any, Dict

from .. import fileio
from ..storage.store_settings import has_control_chars as _has_control_chars


DELEGATION_DIFFICULTIES = ("mechanical", "small", "standard", "complex", "expert")
DELEGATION_CLI_ALIASES = {
    "codex": ("Codex", "codex"),
    "claude": ("Claude", "claude"),
    "antigravity": ("Antigravity", "agy"),
    "agy": ("Antigravity", "agy"),
}
DELEGATION_EFFORTS = {"none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"}
_DELEGATION_KEYS = {"난이도", "수임자", "모델", "사고레벨", "고칠 파일"}


def _installed_cli_keys(context: Dict[str, Any]) -> set[str]:
    if isinstance(context.get("installed_clis"), (list, tuple, set)):
        return {str(c).strip().lower() for c in context["installed_clis"] if isinstance(c, str) and c.strip()}
    agents = context.get("agents")
    if not isinstance(agents, list):
        return set()
    installed = set()
    for agent in agents:
        if not isinstance(agent, dict) or agent.get("installed") is not True:
            continue
        alias = DELEGATION_CLI_ALIASES.get(str(agent.get("name") or "").strip().lower())
        if alias:
            installed.add(alias[1])
    return installed


def _resolve_delegation_file(raw_path: str, project_root: Any) -> tuple[str | None, str | None, str | None]:
    if not isinstance(raw_path, str) or not raw_path.strip() or _has_control_chars(raw_path) or "\n" in raw_path or "\r" in raw_path:
        return None, None, "[위임]에는 프로젝트 기준 상대 경로를 한 줄로 쓰세요."
    raw_path = raw_path.strip()
    if raw_path.startswith(("/", "\\")) or (len(raw_path) > 1 and raw_path[1] == ":") or ":" in raw_path:
        return None, None, f"[위임] 지시서 경로는 프로젝트 기준 상대 경로여야 합니다: {raw_path}"
    rel_path = Path(raw_path)
    if rel_path.is_absolute() or ".." in rel_path.parts:
        return None, None, f"[위임] 프로젝트 밖 경로는 쓸 수 없습니다: {raw_path}"
    if not project_root or not isinstance(project_root, (str, Path)):
        return None, None, f"[위임] 지시서 경로를 확인할 프로젝트 루트가 없습니다: {raw_path}"
    original_root = Path(project_root).absolute()
    if fileio.is_link(original_root) or not original_root.is_dir():
        return None, None, f"[위임] 유효한 프로젝트 루트가 아닙니다: {raw_path}"
    root_path = original_root.resolve()
    try:
        resolved = fileio.resolve_in_root(
            original_root,
            rel_path,
            link_error=f"[위임] 링크 또는 정션 경로는 쓸 수 없습니다: {raw_path}",
            outside_error=f"[위임] 프로젝트 안 파일 경로를 쓰세요: {raw_path}",
        )
    except ValueError as exc:
        return None, None, str(exc)
    except OSError as exc:
        return None, None, f"[위임] 지시서 경로를 확인할 수 없습니다({raw_path}): {exc}"
    if resolved == root_path:
        return None, None, f"[위임] 프로젝트 안 파일 경로를 쓰세요: {raw_path}"
    rel_posix = resolved.relative_to(root_path).as_posix()
    if rel_posix.lower() == ".git" or rel_posix.lower().startswith(".git/"):
        return None, None, f"[위임] 보호 경로(.git/)는 지시서로 쓸 수 없습니다: {raw_path}"
    if not resolved.is_file():
        return None, None, f"[위임] 지시서 파일을 찾을 수 없습니다: {raw_path}"
    try:
        content = resolved.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        return None, None, f"[위임] 지시서 파일을 UTF-8로 읽을 수 없습니다({raw_path}): {exc}"
    return rel_posix, content, None


def _parse_delegation_files(raw_files: str, rel_posix: str) -> tuple[list[str] | None, str | None]:
    if not raw_files:
        return None, f"[위임] ({rel_posix}) '고칠 파일'이 비어 있습니다."
    if raw_files == "없음":
        return [], None
    parts = [p.strip() for p in raw_files.split(",")]
    if any(not p for p in parts):
        return None, f"[위임] ({rel_posix}) '고칠 파일' 목록에 빈 항목이 있습니다."
    if any(p == "없음" for p in parts):
        return None, f"[위임] ({rel_posix}) '고칠 파일'에 '없음'과 파일 경로를 함께 쓸 수 없습니다."
    normalized = []
    for part in parts:
        if part.startswith(("/", "\\")) or ":" in part:
            return None, f"[위임] ({rel_posix}) '고칠 파일' 경로는 프로젝트 안 상대 경로여야 합니다: {part}"
        cleaned = fileio.normalize_rel_path(part)
        if PurePosixPath(cleaned).is_absolute() or ".." in PurePosixPath(cleaned).parts:
            return None, f"[위임] ({rel_posix}) '고칠 파일' 경로는 프로젝트 안 상대 경로여야 합니다: {part}"
        if not cleaned:
            return None, f"[위임] ({rel_posix}) '고칠 파일' 경로가 올바르지 않습니다: {part}"
        normalized.append(cleaned)
    return normalized, None


def parse_delegation_marker(raw_path: str, context: Dict[str, Any]) -> tuple[Dict[str, Any] | None, str | None]:
    rel_posix, content, path_err = _resolve_delegation_file(raw_path, context.get("project_root"))
    if path_err:
        return None, path_err
    lines = content.splitlines()
    sep_idx = next((idx for idx, line in enumerate(lines) if line.strip() == "---"), None)
    if sep_idx is None:
        return None, f"[위임] ({rel_posix}) 지시서에 '---' 구분선과 본문이 필요합니다."
    body = "\n".join(lines[sep_idx + 1:]).strip()
    if not body:
        return None, f"[위임] ({rel_posix}) 지시서 본문이 비어 있습니다."
    meta: Dict[str, str] = {}
    for line in lines[:sep_idx]:
        if not line.strip():
            continue
        match = re.fullmatch(r"\s*-\s+([^:\r\n]+?)\s*:\s*(.*?)\s*", line)
        if not match:
            return None, f"[위임] ({rel_posix}) 지시서 첫 줄들은 '- 키: 값' 형식이어야 합니다: {line.strip()}"
        key = " ".join(match[1].split())
        if key not in _DELEGATION_KEYS:
            return None, f"[위임] ({rel_posix}) 지원하지 않는 지시서 항목입니다: {key}"
        if key in meta:
            return None, f"[위임] ({rel_posix}) '{key}' 항목이 중복되었습니다."
        meta[key] = match[2].strip()
    difficulty = meta.get("난이도", "")
    if difficulty not in DELEGATION_DIFFICULTIES:
        return None, f"[위임] ({rel_posix}) 난이도는 mechanical·small·standard·complex·expert 중 하나여야 합니다."
    cli = None
    if "수임자" in meta:
        assignee = meta["수임자"]
        if not assignee:
            return None, f"[위임] ({rel_posix}) 수임자가 비어 있습니다."
        alias = DELEGATION_CLI_ALIASES.get(assignee.lower())
        if alias is None:
            return None, f"[위임] ({rel_posix}) 지원하지 않는 수임자입니다: {assignee}"
        cli = alias[1]
        if cli not in _installed_cli_keys(context):
            return None, f"[위임] ({rel_posix}) 설치되지 않은 수임자입니다: {assignee}"
    model = None
    if "모델" in meta:
        if cli is None:
            return None, f"[위임] ({rel_posix}) 모델은 수임자를 지정했을 때만 쓸 수 있습니다."
        model = meta["모델"]
        if not model or _has_control_chars(model):
            return None, f"[위임] ({rel_posix}) 모델 값이 올바르지 않습니다."
    effort = None
    if "사고레벨" in meta:
        if cli is None:
            return None, f"[위임] ({rel_posix}) 사고레벨은 수임자를 지정했을 때만 쓸 수 있습니다."
        raw_effort = meta["사고레벨"].lower()
        if raw_effort not in DELEGATION_EFFORTS:
            return None, f"[위임] ({rel_posix}) 사고레벨이 올바르지 않습니다: {meta['사고레벨']}"
        effort = raw_effort
    if "고칠 파일" not in meta:
        return None, f"[위임] ({rel_posix}) '고칠 파일' 항목이 필요합니다."
    files, files_err = _parse_delegation_files(meta["고칠 파일"], rel_posix)
    if files_err:
        return None, files_err
    return dict(
        path=rel_posix,
        difficulty=difficulty,
        cli=cli,
        model=model,
        effort=effort,
        files=files,
        body=body,
    ), None


def delegation_requests(parsed: Dict[str, Any], context: Dict[str, Any] | None = None) -> list[Dict[str, Any]]:
    context = context or {}
    items = []
    for marker in parsed.get("markers", []):
        if marker.get("name") != "위임":
            continue
        item, err = parse_delegation_marker(marker.get("value", ""), context)
        if err:
            return []
        items.append(item)
    return items
