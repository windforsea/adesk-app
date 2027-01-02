from __future__ import annotations

import json
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from adesk.src.cli_runner.progress import exhaustion_result, task_exhaustion
from adesk.src.fileio import atomic_text
from adesk.src.identity import CLI_PROVIDERS


def read_event_lines(path):
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []


def rpc_error_message(exc):
    return str(exc).removeprefix(f"{exc.method}: ").removesuffix(f" ({exc.code})")


def delegate_exhaustion(cli, ok, stdout_lines, stderr_lines, *, error_lines=(), error_kind=None):
    if ok:
        return None
    if cli == "grok":
        return exhaustion_result("exhausted") if error_kind == "exhausted" else None
    engine = CLI_PROVIDERS.get(cli)
    if not engine:
        return None
    return (task_exhaustion(engine, 1, stdout_lines, stderr_lines)
            or (task_exhaustion(engine, 1, stdout_lines, error_lines) if error_lines else None))


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def add_session_cli_arguments(parser, executable_flag):
    for name in ("--instruction", "--cd"):
        parser.add_argument(name, required=True, type=Path)
    for name in ("--model", "--effort", "--task", "--delegator"):
        parser.add_argument(name, required=True)
    for name in ("--out", "--events"):
        parser.add_argument(name, required=True, type=Path)
    parser.add_argument(executable_flag)
    parser.add_argument("--keep-session", action="store_true")
    parser.add_argument("--resume")


def save_record(*, args, cli, model, effort, started_at, ended_at,
                exit_code, result, usage, tool_calls, session_id=None):
    record = dict(version=1, delegator=args.delegator,
                  delegate=dict(cli=cli, model=model, effort=effort),
                  task=args.task, started_at=started_at, ended_at=ended_at, exit_code=exit_code,
                  result=result, usage=usage, tool_calls=tool_calls,
                  events_path=str(args.events.resolve()), report_path=str(args.out.resolve()))
    if cli == "claude" or session_id:
        record["session_id"] = session_id
    stamp = started_at.replace("-", "").replace(":", "")
    record["delegation_id"] = f"{stamp}-{cli}-{uuid.uuid4().hex[:8]}"
    directory = os.environ.get("ADESK_DELEGATION_DIR")
    record_path = None
    if directory:
        directory = Path(directory).resolve()
        directory.mkdir(parents=True, exist_ok=True)
        record_path = directory / f"{record['delegation_id']}.json"
        atomic_text(record_path, json.dumps(record, ensure_ascii=False, indent=2) + "\n")
    return str(record_path) if record_path else None


def write_outputs(args, stderr, text):
    Path(str(args.events) + ".stderr").write_text(stderr, encoding="utf-8", errors="replace", newline="")
    args.out.write_text(text, encoding="utf-8", errors="replace", newline="")


def session_path(events):
    return Path(str(events) + ".session")


def save_session(events, cli, session_id):
    if not session_id:
        return
    path = session_path(events)
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = None
    values = saved.get("session_ids") if isinstance(saved, dict) else None
    ids = [value for value in values if isinstance(value, str)] if isinstance(values, list) else []
    if session_id not in ids:
        atomic_text(path, json.dumps(dict(cli=cli, session_ids=[*ids, session_id])))
