from __future__ import annotations

from ..git import host_commit
from ...scripts import verify_report
from ..texts import server_text


JUDGE_MESSAGES = {key: server_text({"ui_language": "ko"}, "task_judge_" + key)
                  for key in ("received", "accepted", "rejected", "completion_received",
                              "completion_accepted", "completion_rejected")}


def changed_assertions(diff, path, pre_existing=False):
    return [dict(row, pre_existing=pre_existing) for row in verify_report.changed_assertions(diff, path)]


def collect(root, baseline, changed):
    result = dict(assertion_changes=[], assertion_changes_truncated=0, assertion_check_error=None)
    if not baseline or not baseline.get("head"):
        return result
    total = 0
    try:
        for path in sorted(changed):
            if not verify_report.TEST_PATH.search(path):
                continue
            diff = host_commit.git_checked(root, "diff", "--no-ext-diff", "--no-textconv", "--no-renames",
                                       "--unified=0", "--cached", "--", path)
            rows = changed_assertions(diff, path, path in baseline["changes"])
            total += len(rows)
            result["assertion_changes"].extend(rows[:max(0, verify_report.ASSERTION_LIMIT - len(result["assertion_changes"]))])
    except host_commit.GitError as err:
        result["assertion_check_error"] = " ".join(str(err).split())
    result["assertion_changes_truncated"] = max(0, total - verify_report.ASSERTION_LIMIT)
    return result
