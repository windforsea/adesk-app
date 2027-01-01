# -*- coding: utf-8 -*-
from __future__ import annotations

from ..texts import server_text
from datetime import datetime
from . import claude_api_billing
from .call_usage import json_output_event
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
                                                    "5-hour third-party usage limit reached",
                                                    "individual quota reached",
                                                    "third-party quota reached")}
AGY_NOTICE_PREFIX = "⚠ "
AGY_EXECUTOR_ERROR = "⚠ agent executor error:"
AGY_PROVIDER_CUT = "unspecified provider stop reason"


def agy_executor_error(text):
    start = ("\n" + text).find("\n" + AGY_EXECUTOR_ERROR) if isinstance(text, str) else -1
    return text[start:].strip() if start >= 0 else None


def agy_exhausted_answer(text):
    last = text.strip().rpartition("\n\n")[2] if isinstance(text, str) else ""
    notice = last.removeprefix(AGY_NOTICE_PREFIX)
    return notice if notice != last and notice.casefold().startswith(EXHAUSTION_MARKERS["Antigravity"]) else None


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


def exhaustion_result(kind, limit_type=None, reset=None):
    return dict(kind=kind, five_hour_resets_at=reset if limit_type == "five_hour" else None,
                limit_type=limit_type, resets_at=reset)


def task_exhaustion(engine, returncode, stdout_lines, stderr_lines, billing=None):
    if returncode == 0:
        return None
    if engine == "Claude" and billing == "api" and claude_api_billing.credit_exhausted(stdout_lines):
        return exhaustion_result("api_credit")
    last_error, rate, codex_info, answer = "", None, None, []
    for line in stdout_lines:
        event = json_output_event(line)
        if event is None:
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
        elif engine == "Antigravity" and event.get("method") == "session/update":
            params = event.get("params")
            update = params.get("update") if isinstance(params, dict) else None
            kind = update.get("sessionUpdate") if isinstance(update, dict) else None
            content = update.get("content") if kind == "agent_message_chunk" else None
            if kind == "tool_call":
                answer = []
            elif isinstance(content, dict) and isinstance(content.get("text"), str):
                answer.append(content["text"])
        elif engine == "Antigravity" and isinstance(event.get("result"), dict) and "stopReason" in event["result"]:
            last_error, answer = agy_exhausted_answer("".join(answer)) or "", []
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
    return exhaustion_result("exhausted", limit_type, reset)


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
_COMMAND_SEGMENT = re.compile(r"'(?:''|[^'])*'|\"(?:`\"|\\\"|[^\"])*\"|\|\|?|&&|;|[\r\n]+|[^\s|&;'\"]+")
_PYTHON_RUNNER = re.compile(r"(?:python(?:\d+(?:\.\d+)*)?w?|py)(?:\.exe)?", re.IGNORECASE)
_PYTHON_VALUE_FLAGS = {"-x", "-w", "-check-hash-based-pycs"}
_PYTHON_STOP_FLAGS = {"-c", "-m"}
_AI_MESSAGE_ACTIONS = {
    "send": "cli_tool_ai_message_send",
    "list": "cli_tool_ai_message_find",
    "active": "cli_tool_ai_message_find",
    "search": "cli_tool_ai_message_find",
}


def _strip_quotes(token: str) -> str:
    if len(token) >= 2 and token[0] == token[-1] and token[0] in ("'", '"'):
        return token[1:-1]
    return token


def _command_segments(command: str) -> List[List[str]]:
    segments: List[List[str]] = []
    current: List[str] = []
    for match in _COMMAND_SEGMENT.finditer(command):
        token = match.group(0)
        if token in ("|", "||", "&&", ";") or token[0] in "\r\n":
            if current:
                segments.append(current)
                current = []
        else:
            current.append(token)
    if current:
        segments.append(current)
    return segments


def _ai_message_activity(command: str) -> Optional[str]:
    for tokens in _command_segments(command):
        index = 1 if tokens[0] == "&" else 0
        if index >= len(tokens):
            continue
        runner = _strip_quotes(tokens[index]).replace("\\", "/").rsplit("/", 1)[-1]
        if not _PYTHON_RUNNER.fullmatch(runner):
            continue
        index += 1
        stopped = False
        while index < len(tokens):
            flag = _strip_quotes(tokens[index])
            if not flag.startswith("-") or flag == "-":
                break
            lowered = flag.casefold()
            if lowered in _PYTHON_STOP_FLAGS:
                stopped = True
                break
            index += 2 if lowered in _PYTHON_VALUE_FLAGS else 1
        if stopped or index + 2 >= len(tokens):
            continue
        script = _strip_quotes(tokens[index]).replace("\\", "/").rsplit("/", 1)[-1].casefold()
        action = _strip_quotes(tokens[index + 2]).casefold()
        if script == "ai_message.py" and action in _AI_MESSAGE_ACTIONS:
            return server_text(None, _AI_MESSAGE_ACTIONS[action])
    return None


def _command_activity(command: str) -> str:
    command = _core_command(command)
    ai_message = _ai_message_activity(command)
    if ai_message:
        return ai_message
    for start in (0, *(match.end() for match in _COMMAND_JOIN.finditer(command))):
        words = command[start:].split()
        if words and words[0].strip("\"'(").casefold() in ("rg", "grep", "select-string", "findstr"):
            return server_text(None, "cli_tool_search") + ": " + command[start:].strip()
    first = command.split()[0].strip("\"'").casefold()
    label = server_text(None, "cli_tool_reading") if first in ("cat", "type", "get-content", "sed", "head", "tail") else server_text(None, "cli_tool_run")
    return f"{label}: {command}"


_CLAUDE_FIELDS = {
    "Read": ("cli_tool_reading", "file_path"),
    "Grep": ("cli_tool_search", "pattern"),
    "Glob": ("cli_tool_finding", "pattern"),
    "Edit": ("cli_tool_edit", "file_path"),
    "MultiEdit": ("cli_tool_edit", "file_path"),
    "Write": ("cli_tool_edit", "file_path"),
    "NotebookEdit": ("cli_tool_edit", "notebook_path"),
    "Bash": ("cli_tool_run", "command"),
    "PowerShell": ("cli_tool_run", "command"),
    "WebSearch": ("cli_tool_web_search", "query"),
    "WebFetch": ("cli_tool_web_read", "url"),
    "Agent": ("cli_tool_subtask", "description"),
    "Task": ("cli_tool_subtask", "description"),
    "Skill": ("cli_tool_skill", "skill"),
    "ToolSearch": ("cli_tool_tool_search", "query"),
}


def _tool_fallback(name: str) -> str:
    return _activity_line(server_text(None, "cli_activity_tool", name=name))


def _claude_activity(tool: dict, project_root: Any) -> str:
    name = tool.get("name")
    name = name if isinstance(name, str) and name.strip() else server_text(None, "cli_tool_unknown")
    if name == "TodoWrite":
        return server_text(None, "cli_tool_todo")
    inputs = tool.get("input")
    if not isinstance(inputs, dict) or name not in _CLAUDE_FIELDS:
        return _tool_fallback(name)
    key, field = _CLAUDE_FIELDS[name]
    value = inputs.get(field)
    if not isinstance(value, str) or not value.strip():
        return _tool_fallback(name)
    if field == "url":
        try:
            value = urlsplit(value.strip()).hostname
        except ValueError:
            value = None
        if not value:
            return _tool_fallback(name)
    label = server_text(None, key)
    if field in ("file_path", "notebook_path"):
        return _activity_line(f"{label}: {_activity_path(value, project_root)}", keep_tail=True)
    if field == "command":
        ai_message = _ai_message_activity(_core_command(value))
        if ai_message:
            return _activity_line(ai_message)
        return _activity_line(f"{label}: {_core_command(value)}")
    return _activity_line(f"{label}: {value}")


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
            value = json_output_event(text)
            if value is not None and isinstance(value.get("text"), str):
                text = value["text"].strip()
                if not text:
                    return
        text = text.strip()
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


_AGY_FIELDS = {
    "read_file": ("cli_tool_reading", "Path"),
    "write_file": ("cli_tool_edit", "Path"),
    "edit_file": ("cli_tool_edit", "Path"),
    "run_command": ("cli_tool_run", "CommandLine"),
    "search_web": ("cli_tool_web_search", "query"),
}


def _agy_activity(update: dict, project_root: Any) -> str:
    title = update.get("title")
    title = title if isinstance(title, str) and title.strip() else server_text(None, "cli_tool_unknown")
    params = update.get("rawInput")
    kind = update.get("kind")
    names = {"read": "read_file", "edit": "edit_file", "execute": "run_command"}
    name = names.get(kind, title) if isinstance(kind, str) else title
    if kind == "search" and title.endswith('" on Web'):
        name = "search_web"
    if not isinstance(params, dict) or name not in _AGY_FIELDS:
        return _tool_fallback(title)
    key, field = _AGY_FIELDS[name]
    value = params.get(field)
    if not isinstance(value, str) or not value.strip():
        return _tool_fallback(title)
    if name == "run_command":
        return _activity_line(_command_activity(value))
    label = server_text(None, key)
    if field == "Path":
        return _activity_line(f"{label}: {_activity_path(value, project_root)}", keep_tail=True)
    return _activity_line(f"{label}: {value}")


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
