import re
from pathlib import Path


MEMORY_MB = 4096
ENV_ERROR_PATTERNS = (
    "WinError 5", "Access is denied", "액세스가 거부",
    "CreateProcessAsUserW", "uv trampoline failed",
)
NO_TESTS = "no tests ran"


def normalize_path(value):
    value = value.replace("\\", "/")
    while value.startswith("./"):
        value = value[2:]
    return value


def unquote_git_path(value):
    if value.startswith('"') and value.endswith('"'):
        data = bytearray()
        i = 1
        while i < len(value) - 1:
            if value[i] == "\\":
                i += 1
                octal = re.match(r"[0-7]{1,3}", value[i:])
                if octal:
                    data.append(int(octal[0], 8))
                    i += len(octal[0])
                    continue
                data.extend({"n": "\n", "t": "\t", "r": "\r"}.get(value[i], value[i]).encode("utf-8"))
            else:
                data.extend(value[i].encode("utf-8"))
            i += 1
        return data.decode("utf-8", errors="replace")
    return value


def parse_pytest_summary(output):
    for line in reversed(output.splitlines()):
        match = re.search(r"(.+?)\s+in\s+(\d+(?:\.\d+)?)s(?:\s+\([^)]*\))?\s*=*\s*$", line)
        if match:
            counts = re.findall(r"(\d+)\s+(passed|failed|errors?|skipped|deselected|warnings?|xfailed|xpassed)\b", match[1])
            if counts or NO_TESTS in match[1]:
                text = ", ".join(f"{n} {kind}" for n, kind in counts) if counts else NO_TESTS
                return f"{text} ({float(match[2]):g}s)"
    return None


def parse_node_summary(output):
    counts = {}
    for line in output.splitlines():
        match = re.fullmatch(r"\s*(?:ℹ\s*)?(tests|pass|fail)\s+(\d+)\s*", line)
        if match:
            counts[match[1]] = int(match[2])
    if not {"tests", "pass", "fail"} <= counts.keys():
        return None
    if counts["tests"] == 0:
        return NO_TESTS
    return f"{counts['pass']} passed" + (f", {counts['fail']} failed" if counts["fail"] else "")


def has_test_failures(parser, output):
    if parser == "pytest":
        return any(line.strip().startswith("FAILED") for line in output.splitlines())
    return parser == "node" and bool(failure_details(parser, output))


def classify_environment(returncode, output, stopped, timeout, parser=None, memory_mb=MEMORY_MB):
    if stopped == "memory":
        return f"메모리 한도 초과({memory_mb:g}MB)"
    if stopped:
        return f"시간 초과({timeout:g}s)"
    if returncode and not has_test_failures(parser, output):
        for line in output.splitlines():
            if any(pattern in line for pattern in ENV_ERROR_PATTERNS):
                return line.strip()
    return None


def failure_details(parser, output):
    lines = output.splitlines()
    if parser == "pytest":
        return [line.strip() for line in lines if line.strip().startswith(("FAILED", "ERROR"))
                or ": error: unrecognized arguments:" in line][:20]
    if parser == "node":
        names = []
        for line in lines:
            match = re.match(r"\s*✖\s+(.+?)(?:\s+\([\d.]+ms\))?\s*$", line)
            if match and match[1] not in names:
                names.append(match[1])
        return names[:20]
    return lines[-5:]


def format_step(name, parser, results, log_path, per_file):
    code_failed = any(rc != 0 and env is None for rc, _, env in results)
    env_failed = any(env is not None for _, _, env in results)
    output = "\n".join(out for _, out, _ in results)
    summary = (parse_pytest_summary(output) if parser == "pytest" else
               parse_node_summary(output) if parser == "node" else "")
    if parser != "exit" and summary is None:
        summary = "요약 실패, 로그 확인"
        code_failed = code_failed or not env_failed
    lines = []
    if code_failed:
        lines.append(f"[실패] {name} {summary or '종료 코드 ' + ', '.join(str(rc) for rc, _, env in results if rc and env is None)}")
        lines.extend("  " + line for line in failure_details(parser, output))
    if env_failed:
        lines.append(f"[환경 오류] {name} " + next(env for _, _, env in results if env is not None))
    if code_failed or env_failed:
        lines.append(f"  로그: {log_path}")
    elif summary.startswith(NO_TESTS):
        lines.append(f"[미실행] {name} 실행한 테스트 0개")
    else:
        suffix = f" {summary}" if summary else (f" {len(results)}파일" if per_file else "")
        lines.append(f"[통과] {name}{suffix}")
    return lines, code_failed, env_failed


def check_scope(files, allow_path):
    allowed = {normalize_path(line.strip()) for line in
               allow_path.read_text(encoding="utf-8", errors="replace").splitlines()
               if line.strip() and not line.strip().startswith("#")}
    outside = [p for p, _ in files if p not in allowed]
    label = "실패" if outside else "통과"
    return [f"[{label}] 범위 {len(files) - len(outside)}/{len(files)} 허용",
            *("  " + p for p in outside)], bool(outside)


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
ASSERTION_LIMIT = 40


def changed_assertions(diff, path=""):
    rows, hunk = [], []
    old = new = 0
    active = False

    def flush():
        if any(row["sign"] == "-" for row in hunk):
            rows.extend(hunk)
        hunk.clear()

    for line in diff.splitlines():
        match = HUNK.match(line)
        if line.startswith("diff --git "):
            flush()
            active = False
        elif match:
            flush()
            old, new = map(int, match.groups())
            active = True
        elif not active:
            if line.startswith(("--- ", "+++ ")):
                target = unquote_git_path(line[4:].rstrip("\t"))
                if target != "/dev/null":
                    path = target[2:] if target[:2] in ("a/", "b/") else target
        elif line.startswith(("-", "+")):
            sign, text = line[0], line[1:]
            if ASSERTION.search(text):
                hunk.append(dict(path=path, sign=sign, line=old if sign == "-" else new, text=text))
            if sign == "-":
                old += 1
            else:
                new += 1
        elif line.startswith(" "):
            old += 1
            new += 1
    flush()
    return rows


def assertion_report(files, root, run_command):
    tests = [p for p, _ in files if TEST_PATH.search(p)]
    if not tests:
        return []
    try:
        rc, output, timed_out = run_command(
            ["git", "-c", "core.longpaths=true", "diff", "--no-color", "--no-ext-diff", "-U0", "HEAD", "--", *tests],
            root, 120)
    except FileNotFoundError:
        return ["[안내] 기존 테스트 단언 확인 못 함: git 실행 파일 없음"]
    if rc or timed_out:
        return ["[안내] 기존 테스트 단언 확인 못 함: git diff 실패"]
    rows = changed_assertions(output)
    if not rows:
        return []
    removed = sum(row["sign"] == "-" for row in rows)
    lines = [f"[안내] 기존 테스트 단언 삭제·변경 {removed}줄 (실패 아님, 계획 근거 확인 필요)"]
    lines.extend(f"  {row['sign']} {row['path']}:{row['line']} {row['text'].strip()[:160]}"
                 for row in rows[:ASSERTION_LIMIT])
    if len(rows) > ASSERTION_LIMIT:
        lines.append(f"  외 {len(rows) - ASSERTION_LIMIT}줄 (git diff로 확인)")
    return lines


def change_summary(files):
    if not files:
        return "변경 0파일"
    counts = dict.fromkeys(("py", "js", "md", "기타"), 0)
    for path, _ in files:
        ext = Path(path).suffix.lstrip(".")
        counts[ext if ext in counts else "기타"] += 1
    return f"변경 {len(files)}파일 (" + ", ".join(f"{key} {n}" for key, n in counts.items() if n) + ")"
