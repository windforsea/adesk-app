import os
from pathlib import Path
import re
import shlex
import signal
import subprocess
import sys
import time

if __package__:
    from . import test_gate as gate
    from ..src.cli_runner.process import kill_verified_tree, process_created_at
    from ..src.cli_runner.winjob import WindowsJob
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import test_gate as gate
    from src.cli_runner.process import kill_verified_tree, process_created_at
    from src.cli_runner.winjob import WindowsJob


def _pytest_start(command):
    name = Path(command[0]).stem.lower()
    if name == "pytest":
        return 1
    if re.fullmatch(r"python(?:\d+(?:\.\d+)?)?|py|pypy\d*", name):
        for i in range(1, len(command) - 1):
            if command[i] == "-m":
                return i + 2 if command[i + 1] == "pytest" else None
            if command[i] in ("-c", "--") or not command[i].startswith("-"):
                break
    return None


def _workers(args):
    value = None
    for i, arg in enumerate(args):
        if arg in ("-n", "--numprocesses"):
            value = args[i + 1] if i + 1 < len(args) else ""
        elif arg.startswith("--numprocesses="):
            value = arg.partition("=")[2]
        elif arg.startswith("-n"):
            value = arg[2:].removeprefix("=")
    return value


def _watch_parent(proc, created):
    reader, writer = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(writer)
        try:
            if not os.read(reader, 1):
                kill_verified_tree(proc.pid, created)
        finally:
            os._exit(0)
    os.close(reader)
    return pid, writer


def _finish_job(job):
    if job.evidence()["active_processes"]:
        job.terminate()
    deadline = time.monotonic() + 5
    while job.evidence()["active_processes"]:
        if time.monotonic() >= deadline:
            raise RuntimeError(gate.gate_text("test_gate_cleanup"))
        time.sleep(.05)


def _run(command, env, stopped, *, probe=False):
    if stopped():
        raise InterruptedError(gate.gate_text("test_gate_cancelled"))
    options = dict(cwd=os.getcwd(), env=env, stdin=sys.stdin,
                   stdout=subprocess.PIPE if probe else sys.stdout, stderr=sys.stderr)
    job = WindowsJob() if os.name == "nt" else None
    watcher = None
    try:
        proc = job.launch(command, **options) if job else subprocess.Popen(command, **options)
        try:
            if not job:
                created = process_created_at(proc.pid)
                if created is None and proc.poll() is None:
                    proc.kill()
                    proc.wait()
                    raise RuntimeError(gate.gate_text("test_gate_cleanup"))
                if created is not None:
                    watcher = _watch_parent(proc, created)
            while not stopped():
                try:
                    output, _ = proc.communicate(timeout=.2)
                    return proc.returncode, output
                except subprocess.TimeoutExpired:
                    continue
            raise InterruptedError(gate.gate_text("test_gate_cancelled"))
        finally:
            if job:
                _finish_job(job)
            elif proc.poll() is None:
                result = kill_verified_tree(proc.pid, created)
                if not result["ok"]:
                    raise RuntimeError(result["error"])
            proc.wait(timeout=5)
    finally:
        if job:
            job.close()
        if watcher:
            pid, writer = watcher
            try:
                os.write(writer, b"1")
            finally:
                os.close(writer)
                os.waitpid(pid, 0)


def run(scope, command, stopped):
    env = os.environ.copy()
    env.pop(gate.SCOPE_ENV, None)
    start = _pytest_start(command)
    exclusive = False
    if start:
        env.pop(gate.WORKERS_ENV, None)
        end = command.index("--", start) if "--" in command[start:] else len(command)
        args = shlex.split(env.get("PYTEST_ADDOPTS", "")) + command[start:end]
        workers = _workers(args)
        if workers not in (None, "auto"):
            exclusive = not workers.isdecimal() or int(workers) > gate.auto_test_workers(2)
    with gate.acquire(scope, exclusive=exclusive, cancelled=stopped) as allocation:
        if start:
            probe = command[:start] + ["--help"] + command[start:end]
            code, output = _run(probe, env, stopped, probe=True)
            if code:
                sys.stderr.buffer.write(output)
                return code
            if re.search(rb"(?m)^\s*-n,\s+--numprocesses\b", output) and workers in (None, "auto"):
                env[gate.WORKERS_ENV] = str(allocation)
                if workers is None:
                    command = command[:start] + ["-n", "auto"] + command[start:]
        return _run(command, env, stopped)[0]


def main(argv):
    stop = False

    def cancel(*_):
        nonlocal stop
        stop = True

    for sig in (signal.SIGINT, signal.SIGTERM, getattr(signal, "SIGBREAK", None)):
        if sig is not None:
            signal.signal(sig, cancel)
    try:
        if len(argv) < 4 or argv[0] != "--scope" or argv[2] != "--":
            raise ValueError(gate.gate_text("test_gate_usage"))
        return run(argv[1], argv[3:], lambda: stop)
    except InterruptedError as error:
        print(error, file=sys.stderr)
        return 130
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(gate.gate_text("test_gate_error", error=error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
