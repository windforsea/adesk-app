
import argparse
import json
import math
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from functools import lru_cache, partial
from pathlib import Path

import psutil

if __package__:
    from . import test_gate, verify_report
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import test_gate, verify_report


MEMORY_CHECK_SECONDS = 0.5
PROGRESS_SECONDS = test_gate.PROGRESS_SECONDS


class StepProgress:
    def __init__(self, name, parser):
        self.name = name
        self.parser = parser
        self.start = time.monotonic()
        self.next_report = self.start + PROGRESS_SECONDS
        self.passed = self.failed = self.skipped = 0
        self.percent = ""
        self.failures = set()

    def observe(self, line):
        line = line.strip()
        if self.parser == "pytest":
            match = re.fullmatch(r"([.FEsxX]+)(?:\s*\[\s*(\d+%)\])?", line)
            if match:
                marks, percent = match.groups()
                self.percent = percent or ""
                self.passed += marks.count(".")
                self.skipped += marks.count("s")
                failures = marks.count("F") + marks.count("E")
                self.failed += failures
                if failures:
                    print(f"[진행] {self.name} 실패·오류 누계 {self.failed}", flush=True)
                return
            if not line.startswith(("FAILED ", "ERROR ")):
                return
            line = line.split(" - ", 1)[0]
        elif self.parser == "node":
            match = re.fullmatch(r"([✔✖﹣])\s+(.+?)\s+\([\d.]+ms\)", line)
            if not match:
                return
            mark, line = match.groups()
            self.passed += mark == "✔"
            self.skipped += mark == "﹣"
            if mark != "✖":
                return
            self.failed += 1
        else:
            return
        if line not in self.failures and len(self.failures) < 20:
            self.failures.add(line)
            print(f"[실패 확인] {self.name} {line[:240]}", flush=True)

    def report(self):
        now = time.monotonic()
        if now < self.next_report:
            return
        self.next_report = now + PROGRESS_SECONDS
        parts = [f"[진행] {self.name}"]
        if self.percent:
            parts.append(self.percent)
        if self.passed or self.failed or self.skipped:
            parts.extend([f"통과 {self.passed}", f"실패·오류 {self.failed}", f"건너뜀 {self.skipped}"])
        parts.append(f"{int(now - self.start)}초 경과")
        print(" · ".join(parts), flush=True)


class ConfigError(ValueError):
    pass


def terminate_tree(process):
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       shell=False, encoding="utf-8", errors="replace")
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def largest_rss_mb(pid):
    try:
        root = psutil.Process(pid)
        processes = [root, *root.children(recursive=True)]
    except psutil.Error:
        return 0
    largest = 0
    for process in processes:
        try:
            largest = max(largest, process.memory_info().rss)
        except psutil.Error:
            pass
    return largest / (1024 * 1024)


def run_command(args: list[str], cwd: Path, timeout: float, temp_dir=None,
                memory_mb=verify_report.MEMORY_MB, progress=None, *, exclusive=False) -> tuple[int, str, str | bool]:
    command = list(args)
    candidate = cwd / command[0]
    if not Path(command[0]).is_absolute() and candidate.is_file():
        command[0] = str(candidate.absolute())
    env = dict(os.environ)
    if env.pop(test_gate.SCOPE_ENV, None) or exclusive:
        env.pop(test_gate.WORKERS_ENV, None)
    if temp_dir is not None:
        env.update({key: str(temp_dir) for key in ("TEMP", "TMP", "TMPDIR")})
    for key in ("ADESK_DELEGATION_DIR", "ADESK_DELEGATION_PLAN"):
        env.pop(key, None)
    process = subprocess.Popen(
        command, cwd=cwd, shell=False, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
        start_new_session=os.name != "nt",
        env=env,
    )
    try:
        return _collect(process, timeout, memory_mb, progress)
    except (InterruptedError, KeyboardInterrupt):
        terminate_tree(process)
        process.wait()
        raise
    finally:
        process.stdout.close()


def _collect(process, timeout, memory_mb, progress):
    chunks = []
    reader = threading.Thread(target=chunks.extend, args=(process.stdout,), daemon=True)
    reader.start()
    observed = 0
    deadline = time.monotonic() + timeout
    stopped = False
    while True:
        reader.join(min(MEMORY_CHECK_SECONDS, max(0, deadline - time.monotonic())))
        running = reader.is_alive()
        if progress:
            end = len(chunks)
            for line in chunks[observed:end]:
                progress.observe(line)
            observed = end
        if not running:
            break
        if progress:
            progress.report()
        if time.monotonic() >= deadline:
            stopped = "timeout"
        elif process.poll() is None and largest_rss_mb(process.pid) > memory_mb:
            stopped = "memory"
        if stopped:
            terminate_tree(process)
            reader.join()
            break
    process.wait()
    return process.returncode, "".join(chunks), stopped


def normalize_failure_message(message, root, log_root):
    message = message.replace("\\", "/")
    message = re.sub(re.escape(log_root.as_posix()) + r"(?:/[^\s\"'<>]*)?",
                     "<temp>", message, flags=re.IGNORECASE)
    message = re.sub(re.escape(root.as_posix()), "<root>", message, flags=re.IGNORECASE)
    temporary = {tempfile.gettempdir()}
    temporary.update(os.environ[key] for key in ("TEMP", "TMP", "TMPDIR") if os.environ.get(key))
    for path in sorted(temporary, key=len, reverse=True):
        prefix = re.escape(str(Path(path).resolve()).replace("\\", "/").rstrip("/"))
        message = re.sub(prefix + r"(?:/[^\s\"'<>]*)?", "<temp>", message, flags=re.IGNORECASE)
    return message.strip()


def update_failure_records(result_path, root, log_root, step, task):
    if not result_path.is_file():
        return
    try:
        document = ET.parse(result_path).getroot()
        if document.tag not in ("testsuite", "testsuites"):
            raise ValueError("JUnit 루트 요소 오류")
        path = root / "adk/chat/test-failures.json"
        records = json.loads(path.read_text(encoding="utf-8", errors="replace")) if path.exists() else {}
        if not isinstance(records, dict):
            raise ValueError("실패 기록 객체 오류")
        now = datetime.now(timezone.utc).isoformat()
        for case in document.iter("testcase"):
            if case.find("skipped") is not None:
                continue
            name = case.get("name")
            if not name:
                raise ValueError("JUnit 테스트 이름 없음")
            test_id = "::".join(part for part in (case.get("classname"), name) if part)
            key = f"{step}::{test_id}"
            failures = [child for child in case if child.tag in ("failure", "error")]
            if not failures:
                records.pop(key, None)
                continue
            message = normalize_failure_message("\n".join(
                "\n".join(part for part in (child.get("message"), child.text) if part)
                for child in failures), root, log_root)
            previous = records.get(key)
            if not isinstance(previous, dict) or previous.get("message") != message:
                previous = dict(message=message, first_task=task, first_at=now)
            records[key] = dict(previous, last_task=task, last_at=now)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", errors="replace",
                                             dir=path.parent, suffix=".tmp", delete=False) as stream:
                temporary_path = Path(stream.name)
                json.dump(records, stream, ensure_ascii=False, indent=2)
            os.replace(temporary_path, path)
        finally:
            if temporary_path is not None and temporary_path.exists():
                temporary_path.unlink()
    except (OSError, ValueError, ET.ParseError) as error:
        print(f"[안내] 실패 기록 갱신 못 함: {error}")


def parse_git_status(output):
    result = []
    records = iter(output.split("\0"))
    for record in records:
        if not record:
            continue
        status, path = record[:2], record[3:]
        if "R" in status or "C" in status:
            next(records, None)
        result.append((verify_report.normalize_path(path), "D" in status))
    return list(dict.fromkeys(result))


@lru_cache(maxsize=None)
def _glob_regex(pattern):
    pattern = verify_report.normalize_path(pattern)
    expression = ""
    i = 0
    while i < len(pattern):
        if pattern[i:i + 2] == "**":
            i += 2
            if i < len(pattern) and pattern[i] == "/":
                expression += "(?:.*/)?"
                i += 1
            else:
                expression += ".*"
        elif pattern[i] == "*":
            expression += "[^/]*"
            i += 1
        elif pattern[i] == "?":
            expression += "[^/]"
            i += 1
        else:
            expression += re.escape(pattern[i])
            i += 1
    return re.compile(expression)


def glob_matches(path, pattern):
    return _glob_regex(pattern).fullmatch(verify_report.normalize_path(path)) is not None


def string_list(value, label, nonempty=False):
    if not isinstance(value, list) or any(not isinstance(x, str) for x in value):
        raise ConfigError(f"{label}: 문자열 배열 필요")
    if nonempty and (not value or not value[0]):
        raise ConfigError(f"{label}: 명령 필요")


def read_config(path):
    try:
        config = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError) as error:
        raise ConfigError(f"{path}: {error}") from error
    if not isinstance(config, dict) or set(config) - {"version", "log_dir", "steps"}:
        raise ConfigError("설정 키 오류")
    if type(config.get("version")) is not int or config["version"] != 1:
        raise ConfigError("version은 1이어야 함")
    if not isinstance(config.get("log_dir", "adk/chat/runtime/{task}/verify"), str):
        raise ConfigError("log_dir: 문자열 필요")
    if not isinstance(config.get("steps"), list):
        raise ConfigError("steps: 배열 필요")
    names = set()
    keys = {"name", "command", "when", "per_file", "parser", "optional", "delegate", "timeout", "memory_mb", "quick_command"}
    for step in config["steps"]:
        if not isinstance(step, dict) or set(step) - keys:
            raise ConfigError("단계 키 오류")
        name = step.get("name")
        if not isinstance(name, str) or not name or name in names:
            raise ConfigError("단계 name 누락 또는 중복")
        if any(c in name for c in '/\\\0') or name in {".", ".."}:
            raise ConfigError("단계 name은 로그 파일 이름이어야 함")
        names.add(name)
        string_list(step.get("command"), name + ".command", True)
        string_list(step.get("when", []), name + ".when")
        if "quick_command" in step:
            string_list(step["quick_command"], name + ".quick_command", True)
        for key in ("per_file", "optional", "delegate"):
            if type(step.get(key, False)) is not bool:
                raise ConfigError(f"{name}.{key}: bool 필요")
        if step.get("parser", "exit") not in ("exit", "pytest", "node"):
            raise ConfigError(f"{name}.parser 오류")
        for key, default in (("timeout", 600), ("memory_mb", verify_report.MEMORY_MB)):
            value = step.get(key, default)
            if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
                raise ConfigError(f"{name}.{key}: 양수 필요")
    return config


def select_steps(steps, only, with_names, delegate, files, *, quick=False):
    names = {s["name"] for s in steps}
    unknown = (set(only or []) | set(with_names)) - names
    if unknown:
        raise ConfigError("없는 단계: " + ", ".join(sorted(unknown)))
    selected = []
    for step in steps:
        name = step["name"]
        if only is not None and name not in only:
            continue
        patterns = step.get("when", [])
        triggered = [p for p, _deleted in files if not patterns or any(glob_matches(p, pat) for pat in patterns)]
        matched = [p for p, deleted in files if not deleted and
                   (not patterns or any(glob_matches(p, pat) for pat in patterns))]
        command = step.get("quick_command", step["command"]) if quick else step["command"]
        uses_files = step.get("per_file", False) or any(arg == "{files}" or "{file}" in arg for arg in command)
        if (patterns and not triggered) or (uses_files and not matched):
            action = "skip"
        elif step.get("optional", False) and name not in with_names:
            action = "optional" if triggered else "silent"
        elif delegate and not step.get("delegate", False):
            action = "delegate"
        else:
            action = "run"
        selected.append((step, matched, action))
    return selected


def substitute(command, root, task, log_dir, files, file=None):
    result = []
    for arg in command:
        if arg == "{files}" and file is None:
            result.extend(files)
            continue
        for key, value in (("root", root.as_posix()), ("task", task), ("log_dir", log_dir), ("python", sys.executable)):
            arg = arg.replace("{" + key + "}", value)
        if file is not None:
            arg = arg.replace("{file}", file)
        result.append(arg)
    return result


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", required=True)
    parser.add_argument("--scope", default=os.environ.get(test_gate.SCOPE_ENV))
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--config", type=Path)
    parser.add_argument("--allow", type=Path)
    parser.add_argument("--files", nargs="+")
    parser.add_argument("--only", nargs="+")
    parser.add_argument("--with", dest="with_names", nargs="+", default=[])
    for flag in ("quick", "fail-fast", "delegate"):
        parser.add_argument("--" + flag, action="store_true")
    options = parser.parse_args(argv)
    if not options.scope:
        return _verify(options, run_command)
    try:
        with test_gate.acquire(options.scope, exclusive=True):
            return _verify(options, partial(run_command, exclusive=True))
    except (InterruptedError, KeyboardInterrupt):
        print(test_gate.gate_text("test_gate_cancelled"), file=sys.stderr)
        return 130
    except (ValueError, OSError) as error:
        print(test_gate.gate_text("test_gate_error", error=error), file=sys.stderr)
        return 3


def _verify(options, execute):
    root = options.root.resolve()
    code_failures = env_failures = 0
    try:
        config_path = options.config or root / ".adesk" / "verify.json"
        if options.config is None and not config_path.exists():
            config_path = Path(__file__).resolve().parents[1] / "data" / "verify_syntax.json"
            print("[안내] 프로젝트 검증 설정이 없어 제품의 기본 구문 검사만 실행합니다. 다른 언어·동작 검증은 별도 확인하세요.")
        config = read_config(config_path)
        select_steps(config["steps"], options.only, options.with_names, options.delegate, [])
        log_dir = verify_report.normalize_path(config.get("log_dir", "adk/chat/runtime/{task}/verify").replace("{task}", options.task))
        log_root = (root / log_dir).resolve()
        if not log_root.is_relative_to(root):
            raise ConfigError("log_dir은 저장소 안의 상대 경로이어야 함")
        log_dir = log_root.relative_to(root).as_posix()
        if not log_root.is_relative_to((root / "adk/chat/runtime").resolve()):
            print("[안내] log_dir이 adk/chat/runtime 밖이므로 앱이 정리하지 않습니다.")
        if options.files is not None:
            files = []
            for p in dict.fromkeys(verify_report.normalize_path(p) for p in options.files):
                deleted = not (root / p).exists()
                files.append((p, deleted))
                if deleted:
                    print(f"[안내] 파일 없음(지운 파일로 처리): {p}")
        else:
            try:
                rc, output, timed_out = execute(["git", "status", "--porcelain", "--untracked-files=all", "-z"], root, 600)
            except FileNotFoundError:
                print("[환경 오류] git 실행 파일 없음: git\n결과: 환경 오류 1단계")
                return 3
            if rc or timed_out:
                reason = verify_report.classify_environment(rc, output, timed_out, 600) or output.strip() or f"종료 코드 {rc}"
                print(f"[환경 오류] git {reason}\n결과: 환경 오류 1단계")
                return 3
            files = parse_git_status(output)
        print(verify_report.change_summary(files))
        if options.files is None and files:
            print("[안내] --files 없이 작업 트리 전체 변경을 검사합니다. 다른 작업이 진행 중이면 --files로 이번 작업 파일만 넘기세요.")
        if options.allow:
            lines, failed = verify_report.check_scope(files, options.allow)
            print("\n".join(lines))
            code_failures += int(failed)
            if failed and options.fail_fast:
                print("결과: 실패 1단계")
                return 1
        report = verify_report.assertion_report(files, root, execute)
        if report:
            print("\n".join(report))
        steps = select_steps(config["steps"], options.only, options.with_names, options.delegate, files, quick=options.quick)
        total = sum(action == "run" for _, _, action in steps)
        index = 0
        for step, matched, action in steps:
            name = step["name"]
            notices = {"skip": f"[건너뜀] {name} (변경 없음)",
                       "optional": f"[안내] {name} 미실행 (--with {name})",
                       "delegate": f"[위임자 단계] {name}"}
            if action != "run":
                if action in notices:
                    print(notices[action])
                continue
            per_file = step.get("per_file", False)
            index += 1
            print(f"[검증 {index}/{total}] {name} 시작", flush=True)
            progress = StepProgress(name, step.get("parser", "exit"))
            command = step.get("quick_command", step["command"]) if options.quick else step["command"]
            results = []
            timeout = step.get("timeout", 600)
            memory_mb = step.get("memory_mb", verify_report.MEMORY_MB)
            log_root.mkdir(parents=True, exist_ok=True)
            temp_dir = log_root / "tmp"
            temp_dir.mkdir(exist_ok=True)
            result_path = log_root / (name + ".junit.xml")
            record_results = True
            try:
                result_path.unlink(missing_ok=True)
            except OSError as error:
                record_results = False
                print(f"[안내] 지난 JUnit 결과 제거 못 함: {error}")
            for file in matched if per_file else [None]:
                progress.report()
                stopped = False
                args = substitute(command, root, options.task, log_dir, matched, file)
                try:
                    rc, output, stopped = execute(args, root, timeout, temp_dir, memory_mb, progress)
                    if rc == 4 and step.get("parser") == "pytest" and "unrecognized arguments:" in output:
                        print(test_gate.gate_text("test_gate_plugin"))
                    env = verify_report.classify_environment(rc, output, stopped, timeout, step.get("parser", "exit"), memory_mb)
                except FileNotFoundError:
                    rc, output, env = 0, "", f"실행 파일 없음: {args[0]}"
                    record_results = False
                if stopped:
                    record_results = False
                results.append((rc, output, env))
                if options.fail_fast and (rc or env):
                    break
            if record_results:
                update_failure_records(result_path, root, log_root, name, options.task)
            log_file = log_root / (name + ".log")
            log_file.write_text("\n".join(out or env or "" for _, out, env in results), encoding="utf-8", errors="replace")
            lines, failed, env_failed = verify_report.format_step(name, step.get("parser", "exit"), results, log_file.relative_to(root).as_posix(), per_file)
            print("\n".join(lines), flush=True)
            code_failures += int(failed)
            env_failures += int(env_failed)
            if options.fail_fast and (failed or env_failed):
                break
    except (ConfigError, OSError) as error:
        print(f"[설정 오류] {error}")
        return 2
    if code_failures:
        print(f"결과: 실패 {code_failures + env_failures}단계")
        return 1
    if env_failures:
        print(f"결과: 환경 오류 {env_failures}단계")
        return 3
    print("결과: 통과")
    return 0


if __name__ == "__main__":
    sys.exit(main())
