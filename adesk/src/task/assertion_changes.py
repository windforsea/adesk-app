from __future__ import annotations

import re

from ..git import host_commit

TEST_PATH = re.compile(
    r"(?:^|/)tests?/|(?:^|/)(?:test_[^/]*|[^/]*_test\.(?:py|go|rs)|"
    r"[^/]*Tests?\.(?:java|kt|cs|php)|[^/]*_spec\.rb|[^/]*\.(?:test|spec)\.[^/.]+)$"
)
ASSERTION = re.compile(
    r"\bassert|\bexpect\s*\(|\braises\b|"
    r"\bt\.(?:Errorf?|Fatalf?)\s*\(|\bAssert\s*\.|"
    r"\bshould(?:[A-Z_]\w*)?\b|\bexpect(?:[A-Z_]\w*)?\b"
)
HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")
LIMIT = 40
from ..texts import server_text


JUDGE_MESSAGES = {key: server_text({"ui_language": "ko"}, "task_judge_" + key)
                  for key in ("received", "accepted", "rejected", "completion_received",
                              "completion_accepted", "completion_rejected")}


def changed_assertions(diff, path, pre_existing=False):
    rows, hunk = [], []
    old = new = 0
    active = False

    def flush():
        if any(row["sign"] == "-" for row in hunk):
            rows.extend(hunk)
        hunk.clear()

    for line in diff.splitlines():
        match = HUNK.match(line)
        if match:
            flush()
            old, new = map(int, match.groups())
            active = True
        elif not active:
            continue
        elif line.startswith(("-", "+")):
            sign, text = line[0], line[1:]
            if ASSERTION.search(text):
                hunk.append(dict(path=path, sign=sign, line=old if sign == "-" else new,
                                 text=text, pre_existing=pre_existing))
            if sign == "-":
                old += 1
            else:
                new += 1
        elif line.startswith(" "):
            old += 1
            new += 1
    flush()
    return rows


def collect(root, baseline, changed):
    result = dict(assertion_changes=[], assertion_changes_truncated=0, assertion_check_error=None)
    if not baseline or not baseline.get("head"):
        return result
    total = 0
    try:
        for path in sorted(changed):
            if not TEST_PATH.search(path):
                continue
            diff = host_commit.git_checked(root, "diff", "--no-ext-diff", "--no-textconv", "--no-renames",
                                       "--unified=0", "--cached", "--", path)
            rows = changed_assertions(diff, path, path in baseline["changes"])
            total += len(rows)
            result["assertion_changes"].extend(rows[:max(0, LIMIT - len(result["assertion_changes"]))])
    except host_commit.GitError as err:
        result["assertion_check_error"] = " ".join(str(err).split())
    result["assertion_changes_truncated"] = max(0, total - LIMIT)
    return result
