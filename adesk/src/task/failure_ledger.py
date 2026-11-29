import json
import re
from datetime import datetime, timezone
from pathlib import Path


def _timestamp(value):
    stamp = datetime.fromisoformat(value)
    return stamp.replace(tzinfo=timezone.utc) if stamp.tzinfo is None else stamp


def classify(root, request):
    unavailable = dict(status="unavailable", known={}, new={})
    try:
        records = json.loads((Path(root) / "adk/chat/test-failures.json").read_text(
            encoding="utf-8", errors="replace"))
        if not isinstance(records, dict):
            return unavailable
        task = request["proposal_id"]
        started = _timestamp(request["created_at"])
        known, new = {}, {}
        for test_id, record in records.items():
            if not isinstance(record, dict) or not all(isinstance(record.get(key), str) and record[key]
                    for key in ("first_task", "first_at", "last_task", "last_at", "message")):
                return unavailable
            first_at = _timestamp(record["first_at"])
            if record["last_task"] != task:
                continue
            target = known if record["first_task"] != task and first_at < started else new
            target[test_id] = record
        return dict(status="available", known=known, new=new)
    except (OSError, ValueError, TypeError, KeyError):
        return unavailable


def covers_checks(ledger, checks):
    if ledger["status"] != "available" or ledger["new"] or not ledger["known"] or not checks:
        return False
    names = {name for test_id in ledger["known"]
             for name in (test_id, test_id.split("::", 1)[-1], test_id.rsplit("::", 1)[-1].split("[", 1)[0])}
    return all(any(re.search(r"(?<![\w])" + re.escape(name) + r"(?![\w])",
                            str(check.get("name", "")) + "\n" + str(check.get("detail", "")))
                   for name in names) for check in checks)
