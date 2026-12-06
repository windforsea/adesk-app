# -*- coding: utf-8 -*-
from __future__ import annotations

from ..texts import server_text
from datetime import datetime
import json
from . import claude_api_billing
from pathlib import Path
import re
from typing import Any, List, Optional
from urllib.parse import urlsplit


PROGRESS_MAX_COUNT = 50
PROGRESS_MAX_CHARS = 2000
TOOL_ACTIVITY_MAX_CHARS = 36

EXHAUSTION_MARKERS = {"Codex": ("you’ve hit your usage limit.", "you’ve hit your usage limit for "),
                      "Claude": (), "Antigravity": ("you have exhausted your quota on this model",
                                                    "5-hour usage limit reached",
                                                    "5-hour third-party usage limit reached")}
AGY_EXECUTOR_ERROR = "⚠ agent executor error:"
AGY_PROVIDER_CUT = "unspecified provider stop reason"


def agy_executor_error(text):
    start = ("\n" + text).find("\n" + AGY_EXECUTOR_ERROR) if isinstance(text, str) else -1
    return text[start:].strip() if start >= 0 else None


def agy_error_text(error, suffix_key, *, original=True):
    cause = "cli_agy_provider_cut" if AGY_PROVIDER_CUT in error else "cli_agy_executor_error"
    text = server_text(None, cause) + " " + server_text(None, suffix_key)
    return text + server_text(None, "cli_agy_error_original", detail=error) if original else text


def reset_clock(resets_at):
    try:
        at = datetime.fromisoformat(resets_at) if isinstance(resets_at, str) else datetime.fromtimestamp(resets_at)
        return at.astimezone().strftime("%H:%M")
    except (ValueError, TypeError, OverflowError, OSError):
        return None


def task_exhaustion(engine, returncode, stdout_lines, stderr_lines, billing=None):
    if returncode == 0:
        return None
    if engine == "Claude" and billing == "api" and claude_api_billing.credit_exhausted(stdout_lines):
        return dict(kind="api_credit", five_hour_resets_at=None, limit_type=None, resets_at=None)
    last_error, rate, codex_info = "", None, None
    for line in stdout_lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if engine == "Claude" and isinstance(event.get("output"), dict):
            event = event["output"]
        if engine == "Codex" and event.get("method") == "turn/completed":
            turn = event.get("params", {}).get("turn", {})
            if turn.get("status") == "failed":
                event = dict(type="turn.failed", error=turn.get("error"))
        elif engine == "Codex" and event.get("method") == "error":
            error = event.get("params", {}).get("error")
            event = dict(error, type="error") if isinstance(error, dict) else dict(type="error")
        kind = event.get("type") or event.get("event")
        if engine == "Codex" and kind in ("error", "turn.failed"):
            error = event.get("error") if kind == "turn.failed" else event
            last_error = error.get("message", "") if isinstance(error, dict) else ""
            codex_info = error.get("codexErrorInfo") if isinstance(error, dict) else None
        elif engine == "Claude" and kind == "rate_limit_event":
            rate = event.get("rate_limit_info")
        elif engine == "Antigravity" and event.get("jsonrpc") == "2.0" and "error" in event:
            error = event["error"]
            last_error = error.get("message", "") if isinstance(error, dict) else ""
    markers = EXHAUSTION_MARKERS.get(engine, ())
    stderr = next((line.strip() for line in reversed(stderr_lines) if line.strip()), "")
    matched = any(text.casefold().startswith(marker) for text in (last_error, stderr)
                  if isinstance(text, str) for marker in markers)
    rejected = (engine == "Claude" and isinstance(rate, dict) and rate.get("status") == "rejected"
                and rate.get("overageStatus") != "allowed")
    codex_exhausted = engine == "Codex" and (
        codex_info == "usageLimitExceeded" or
        isinstance(codex_info, dict) and "usageLimitExceeded" in codex_info)
    if not matched and not rejected and not codex_exhausted:
        return None
    limit_type, reset = (rate.get("rateLimitType"), rate.get("resetsAt")) if rejected else (None, None)
    return dict(kind="exhausted", five_hour_resets_at=reset if limit_type == "five_hour" else None,
                limit_type=limit_type, resets_at=reset)


def _activity_line(text: str, keep_tail: bool = False) -> str:
    text = " ".join(text.split())
    if len(text) <= TOOL_ACTIVITY_MAX_CHARS:
        return text
    label, sep, value = text.partition(": ")
    if keep_tail and sep and len(label) + len(sep) + 2 < TOOL_ACTIVITY_MAX_CHARS:
        room = TOOL_ACTIVITY_MAX_CHARS - len(label) - len(sep) - 1
        tail = value[-room:]
        cut = min(i for i in (tail.find("/"), tail.find("\\"), len(tail)) if i >= 0)
        if cut < len(tail) - 1:
            tail = tail[cut:]
        return f"{label}{sep}…{tail}"
    return text[:TOOL_ACTIVITY_MAX_CHARS - 1] + "…"


def _activity_path(value: str, project_root: Any) -> str:
    path = Path(value)
    if project_root and path.is_absolute():
        try:
            return path.resolve().relative_to(Path(project_root).resolve()).as_posix()
        except (OSError, ValueError):
            pass
    return value


_COMMAND_PREFIX = re.compile(
    r"^(?:\s*(?:cd|set-location|pushd)\s+(?:\"[^\"]*\"|'[^']*'|\S+)\s*(?:&&|;)\s*)+", re.IGNORECASE)


def _core_command(command: str) -> str:
    core = _COMMAND_PREFIX.sub("", command)
    return core if core.strip() else command


_COMMAND_JOIN = re.compile(r"\|\|?|&&|;")


def _command_activity(command: str) -> str:
    command = _core_command(command)
    for start in (0, *(match.end() for match in _COMMAND_JOIN.finditer(command))):
        words = command[start:].split()
        if words and words[0].strip("\"'(").casefold() in ("rg", "grep", "select-string", "findstr"):
            return server_text(None, "cli_tool_search") + ": " + command[start:].strip()
    first = command.split()[0].strip("\"'").casefold()
    label = server_text(None, "cli_tool_reading") if first in ("cat", "type", "get-content", "sed", "head", "tail") else server_text(None, "cli_tool_run")
    return f"{label}: {command}"


def _claude_activity(tool: dict, project_root: Any) -> str:
    name = tool.get("name")
    name = name if isinstance(name, str) and name.strip() else server_text(None, "cli_tool_unknown")
    fallback = server_text(None, "cli_activity_tool", name=name)
    if name == "TodoWrite":
        return server_text(None, "cli_tool_todo")
    inputs = tool.get("input")
    if not isinstance(inputs, dict):
        return _activity_line(fallback)
    fields = {"Read": (server_text(None, "cli_tool_reading"), "file_path"), "Grep": (server_text(None, "cli_tool_search"), "pattern"),
              "Glob": (server_text(None, "cli_tool_finding"), "pattern"), "Edit": (server_text(None, "cli_tool_edit"), "file_path"),
              "MultiEdit": (server_text(None, "cli_tool_edit"), "file_path"), "Write": (server_text(None, "cli_tool_edit"), "file_path"),
              "NotebookEdit": (server_text(None, "cli_tool_edit"), "notebook_path"), "Bash": (server_text(None, "cli_tool_run"), "command"),
              "PowerShell": (server_text(None, "cli_tool_run"), "command"), "WebSearch": (server_text(None, "cli_tool_web_search"), "query"),
              "WebFetch": (server_text(None, "cli_tool_web_read"), "url"), "Agent": (server_text(None, "cli_tool_subtask"), "description"),
              "Task": (server_text(None, "cli_tool_subtask"), "description"), "Skill": (server_text(None, "cli_tool_skill"), "skill"),
              "ToolSearch": (server_text(None, "cli_tool_tool_search"), "query")}
    if name not in fields:
        return _activity_line(fallback)
    label, field = fields[name]
    value = inputs.get(field)
    if not isinstance(value, str) or not value.strip():
        return _activity_line(fallback)
    if field == "url":
        try:
            value = urlsplit(value.strip()).hostname
        except ValueError:
            value = None
        if not value:
            return _activity_line(fallback)
    if field in ("file_path", "notebook_path"):
        return _activity_line(f"{label}: {_activity_path(value, project_root)}", keep_tail=True)
    return _activity_line(f"{label}: {_core_command(value) if field == 'command' else value}")


def _claude_denials(denials: Any) -> List[str]:
    if not isinstance(denials, list) or not denials:
        return []
    names = [item.get("tool_name") if isinstance(item, dict) else None for item in denials]
    names = [name if isinstance(name, str) and name.strip() else server_text(None, "cli_tool_unknown") for name in names]
    return [_activity_line(server_text(None, "cli_activity_denied", count=len(denials), names=", ".join(dict.fromkeys(names))))]


def _claude_retry(event: dict) -> str:
    attempt, limit, status = (event.get(key) for key in ("attempt", "max_retries", "error_status"))
    text = server_text(None, "cli_activity_api_retry")
    if type(attempt) is int and type(limit) is int:
        text += f" ({attempt}/{limit})"
    if type(status) is int:
        text += server_text(None, "cli_activity_status", status=status)
    return _activity_line(text)


def extract_claude_message(event: Any) -> tuple[str, bool]:
    if not isinstance(event, dict) or event.get("type") != "assistant":
        return "", False
    message = event.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, list):
        return "", False
    texts = [b["text"] for b in content
             if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str)]
    has_tool = any(isinstance(b, dict) and b.get("type") == "tool_use" for b in content)
    return "\n".join(texts).strip(), has_tool


_HANGUL_RE = re.compile(r"[가-힣]")
_ENGLISH_LINE_RE = re.compile(r"^[A-Za-z0-9\s,'\"`()\[\]{}_/.:;!?-]+$")
_ENGLISH_PREFIX_RE = re.compile(
    r"^(?:(?:first\b[^가-힣\n]*?\bkorean\b[^가-힣\n]*?(?:sentence|line|message)\b[.!?:;,\s-]*)"
    r"|(?:wait a second\b[.!?:;,\s-]*)|(?=[A-Za-z\"'(])(?:[A-Za-z0-9,'\"_/-]+\s+)+[A-Za-z0-9,'\"_/-]+[.!?:]+\s+)+",
    re.IGNORECASE,
)


def _strip_english_monologue(text: str) -> str:
    if not _HANGUL_RE.search(text):
        return text
    lines = text.splitlines()
    while len(lines) > 1 and not _HANGUL_RE.search(lines[0]) and (
            not lines[0].strip() or (_ENGLISH_LINE_RE.match(lines[0].strip()) and len(lines[0].split()) >= 2)):
        lines.pop(0)
    cleaned = "\n".join(lines).strip()
    candidate = _ENGLISH_PREFIX_RE.sub("", cleaned).strip() if _HANGUL_RE.search(cleaned) else ""
    return candidate if candidate and _HANGUL_RE.search(candidate) else cleaned


def _codex_activity(item: dict, project_root: Any) -> str:
    kind = item.get("type")
    text = server_text(None, "cli_activity_tool", name=kind)
    if kind == "command_execution":
        command = item.get("command")
        if isinstance(command, str) and command.strip():
            text = _command_activity(command)
    elif kind == "file_change":
        changes = item.get("changes")
        if (isinstance(changes, list) and changes and
                all(isinstance(change, dict) and isinstance(change.get("path"), str)
                    and change["path"].strip() for change in changes)):
            text = server_text(None, "cli_tool_edit") + ": " + _activity_path(changes[0]["path"], project_root)
            if len(changes) > 1:
                text += server_text(None, "cli_activity_more", count=len(changes) - 1)
            return _activity_line(text, keep_tail=True)
    elif kind == "mcp_tool_call":
        name = item.get("tool")
        if isinstance(name, str) and name.strip():
            text = server_text(None, "cli_activity_tool", name=name)
    else:
        text = server_text(None, "cli_tool_web_search")
    return _activity_line(text)


class ClaudeProgressTracker:

    def __init__(self) -> None:
        self._held: Optional[str] = None
        self._count = 0
        self._last_emitted: Optional[str] = None
        self._open_tools: dict = {}
        self._last_activity: Optional[str] = None

    def _activity(self, text: str) -> List[str]:
        if text == self._last_activity:
            return []
        self._last_activity = text
        return [text]

    def _tool_started(self, tool_id: Any, text: str) -> List[str]:
        if isinstance(tool_id, str) and tool_id:
            self._open_tools[tool_id] = text
        return self._activity(text)

    def _tool_ended(self, tool_id: Any, failed: bool) -> List[str]:
        text = self._open_tools.pop(tool_id, None) if isinstance(tool_id, str) else None
        if text is None:
            return []
        if failed:
            is_path = text.startswith(tuple(server_text(None, key) + ": " for key in ("cli_tool_reading", "cli_tool_edit")))
            return self._activity(_activity_line(server_text(None, "cli_activity_failed", activity=text), keep_tail=is_path))
        return self._activity(next(reversed(self._open_tools.values()), server_text(None, "cli_activity_thinking")))

    def _thinking(self) -> List[str]:
        return [] if self._open_tools else self._activity(server_text(None, "cli_activity_thinking"))

    def _turn_ended(self) -> None:
        self._open_tools.clear()
        self._last_activity = None

    def activities(self, event: Any, project_root: Any = None) -> List[str]:
        if not isinstance(event, dict):
            return []
        kind = event.get("type")
        if kind == "result":
            self._turn_ended()
            return _claude_denials(event.get("permission_denials"))
        if kind == "system" and event.get("subtype") == "api_retry":
            return self._activity(_claude_retry(event))
        if kind not in ("assistant", "user") or kind == "user" and event.get("isReplay"):
            return []
        message = event.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, list):
            return []
        blocks = [block for block in content if isinstance(block, dict)]
        out: List[str] = []
        if kind == "user":
            for block in blocks:
                if block.get("type") == "tool_result":
                    out.extend(self._tool_ended(block.get("tool_use_id"), block.get("is_error") is True))
            return out
        tools = [block for block in blocks if block.get("type") == "tool_use"]
        if not tools and any(block.get("type") in ("text", "thinking", "redacted_thinking") for block in blocks):
            return self._thinking()
        for block in tools:
            out.extend(self._tool_started(block.get("id"), _claude_activity(block, project_root)))
        return out

    def _emit(self, out: List[str], text: str) -> None:
        if text.startswith("{"):
            try:
                value = json.loads(text)
            except ValueError:
                value = None
            if isinstance(value, dict) and isinstance(value.get("text"), str):
                text = value["text"].strip()
                if not text:
                    return
        text = _strip_english_monologue(text).strip()
        if not text:
            return
        first, _, rest = text.partition("\n")
        text = first.rstrip() + "…" if rest.strip() else first.rstrip()
        if len(text) > PROGRESS_MAX_CHARS:
            text = text[:PROGRESS_MAX_CHARS - 1] + "…"
        if text == self._last_emitted or self._count >= PROGRESS_MAX_COUNT:
            return
        self._count += 1
        self._last_emitted = text


        out.append(text)

    def feed(self, event: Any) -> List[str]:
        if not isinstance(event, dict):
            return []
        kind = event.get("type")
        if kind in ("control_request", "control_response") or kind == "user" and event.get("isReplay"):
            return []
        if kind == "result":
            self._held = None
            return []
        if kind not in ("assistant", "user"):
            return []
        out: List[str] = []
        if self._held is not None:
            self._emit(out, self._held)
            self._held = None
        text, has_tool = extract_claude_message(event)
        if text:
            if has_tool:
                self._emit(out, text)
            else:
                self._held = text
        return out


class CodexProgressTracker(ClaudeProgressTracker):

    def app_event(self, event):
        method = event.get("method")
        if method not in ("item/started", "item/completed", "turn/completed"):
            return event
        params = event.get("params", {})
        item = dict(params.get("item") or {})
        names = dict(agentMessage="agent_message", commandExecution="command_execution",
                     fileChange="file_change", mcpToolCall="mcp_tool_call", webSearch="web_search")
        item["type"] = names.get(item.get("type"), item.get("type"))
        return dict(type=method.replace("/", "."), item=item)

    def activities(self, event: Any, project_root: Any = None) -> List[str]:
        if isinstance(event, dict):
            event = self.app_event(event)
        if not isinstance(event, dict):
            return []
        kind = event.get("type")
        if kind in ("turn.completed", "turn.failed"):
            self._turn_ended()
            return []
        item = event.get("item")
        if kind not in ("item.started", "item.completed") or not isinstance(item, dict):
            return []
        if item.get("type") in ("agent_message", "reasoning"):
            return self._thinking()
        if item.get("type") not in ("command_execution", "file_change", "mcp_tool_call", "web_search"):
            return []
        if kind == "item.completed":
            return self._tool_ended(item.get("id"), item.get("status") in ("failed", "declined"))
        return self._tool_started(item.get("id"), _codex_activity(item, project_root))

    def feed(self, event: Any) -> List[str]:
        if isinstance(event, dict):
            event = self.app_event(event)
        if not isinstance(event, dict):
            return []
        kind = event.get("type")
        if kind in ("turn.completed", "turn.failed"):
            self._held = None
            return []
        if kind not in ("item.started", "item.completed"):
            return []
        out: List[str] = []
        if self._held is not None:
            self._emit(out, self._held)
            self._held = None
        item = event.get("item")
        if kind == "item.completed" and isinstance(item, dict) and item.get("type") == "agent_message":
            text = item.get("text")
            if isinstance(text, str) and text.strip():
                self._held = text.strip()
        return out


def _agy_activity(update: dict, project_root: Any) -> str:
    title = update.get("title")
    title = title if isinstance(title, str) and title.strip() else server_text(None, "cli_tool_unknown")
    fallback = _activity_line(server_text(None, "cli_activity_tool", name=title))
    params = update.get("rawInput")
    kind = update.get("kind")
    names = {"read": "read_file", "edit": "edit_file", "execute": "run_command"}
    name = names.get(kind, title) if isinstance(kind, str) else title
    if kind == "search" and title.endswith('" on Web'):
        name = "search_web"
    fields = {"read_file": (server_text(None, "cli_tool_reading"), "Path"), "write_file": (server_text(None, "cli_tool_edit"), "Path"), "edit_file": (server_text(None, "cli_tool_edit"), "Path"),
              "run_command": (server_text(None, "cli_tool_run"), "CommandLine"), "search_web": (server_text(None, "cli_tool_web_search"), "query")}
    if not isinstance(params, dict) or name not in fields:
        return fallback
    label, field = fields[name]
    value = params.get(field)
    if not isinstance(value, str) or not value.strip():
        return fallback
    if field == "Path":
        return _activity_line(f"{label}: {_activity_path(value, project_root)}", keep_tail=True)
    return _activity_line(_command_activity(value) if name == "run_command" else f"{label}: {value}")


_AGY_EXIT_RE = re.compile(r"^Command exited with code (-?\d+)\.$", re.MULTILINE)


def _agy_tool_failed(update: dict) -> bool:
    if update.get("status") == "failed":
        return True
    raw = update.get("rawOutput")
    output = raw.get("output") if isinstance(raw, dict) else None
    if not isinstance(output, str):
        return False
    match = _AGY_EXIT_RE.search(output.partition("\nCommand output:")[0])
    return match is not None and match.group(1) != "0"


class AcpProgressTracker(ClaudeProgressTracker):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.tools = set()

    def reset(self):
        self.parts = []
        self.tools.clear()
        self._turn_ended()

    def feed(self, event):
        update = event.get("params", {}).get("update", {})
        kind = update.get("sessionUpdate")
        if kind == "agent_message_chunk":
            content = update.get("content", {})
            if content.get("type") == "text" and isinstance(content.get("text"), str):
                self.parts.append(content["text"])
        elif kind == "tool_call":
            out = []
            self._emit(out, "".join(self.parts).strip())
            self.parts = []
            return out
        return []

    def activities(self, event, project_root=None):
        update = event.get("params", {}).get("update", {})
        kind, call_id = update.get("sessionUpdate"), update.get("toolCallId")
        if kind in ("agent_message_chunk", "agent_thought_chunk"):
            return self._thinking()
        if kind == "tool_call_update" and update.get("status") in ("completed", "failed"):
            return self._tool_ended(call_id, _agy_tool_failed(update))
        if kind != "tool_call" or call_id in self.tools:
            return []
        self.tools.add(call_id)
        return self._tool_started(call_id, _agy_activity(update, project_root))
