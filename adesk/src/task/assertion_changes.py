from __future__ import annotations

import errno
import re

from ..git import host_commit
from ...scripts import verify_report
from ..texts import server_text


JUDGE_MESSAGES = {key: server_text({"ui_language": "ko"}, "task_judge_" + key)
                  for key in ("received", "accepted", "rejected", "completion_received",
                              "completion_accepted", "completion_rejected")}


def changed_assertions(diff, path, pre_existing=False):
    return [dict(row, pre_existing=pre_existing) for row in verify_report.changed_assertions(diff, path)]


_DIFF = ("diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--unified=0", "--cached")


def _batch_diffs(root, paths):
    headers = {f"diff --git a/{path} b/{path}": path for path in paths}
    try:
        output = host_commit.git_checked(root, "-c", "core.quotePath=false", *_DIFF,
                                         "--no-color", "--src-prefix=a/", "--dst-prefix=b/", "--", *paths)
    except host_commit.GitError as error:
        cause = error.__cause__
        if isinstance(cause, OSError) and (cause.errno == errno.E2BIG or getattr(cause, "winerror", None) == 206):
            return None
        raise
    diffs = {}
    for block in re.split(r"(?m)(?=^diff --git )", output):
        if not block:
            continue
        path = headers.get(block.partition("\n")[0])
        if path is None or path in diffs:
            return None
        diffs[path] = block
    return diffs


def collect(root, baseline, changed):
    result = dict(assertion_changes=[], assertion_changes_truncated=0, assertion_check_error=None)
    if not baseline or not baseline.get("head"):
        return result
    total = 0
    try:
        paths = sorted(path for path in changed if verify_report.TEST_PATH.search(path))
        diffs = _batch_diffs(root, paths) if len(paths) > 1 else None
        for path in paths:
            diff = diffs.get(path, "") if diffs is not None else host_commit.git_checked(root, *_DIFF, "--", path)
            rows = changed_assertions(diff, path, path in baseline["changes"])
            total += len(rows)
            result["assertion_changes"].extend(rows[:max(0, verify_report.ASSERTION_LIMIT - len(result["assertion_changes"]))])
    except host_commit.GitError as err:
        result["assertion_check_error"] = " ".join(str(err).split())
    result["assertion_changes_truncated"] = max(0, total - verify_report.ASSERTION_LIMIT)
    return result
