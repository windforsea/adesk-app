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


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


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
        record_path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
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
        ids = [value for value in saved.get("session_ids") or [] if isinstance(value, str)]
    except (OSError, ValueError, AttributeError):
        ids = []
    if session_id not in ids:
        path.write_text(json.dumps(dict(cli=cli, session_ids=[*ids, session_id])), encoding="utf-8")
