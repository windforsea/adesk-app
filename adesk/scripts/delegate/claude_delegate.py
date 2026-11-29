#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
from pathlib import Path

from delegation_record import save_record, utc_now

NO_WINDOW = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}


def find_claude(explicit=None):
    return explicit or os.environ.get("CLAUDE_EXE") or shutil.which("claude")


def run_process(command, cwd, stdin_bytes, timeout, events_path=None):
    options = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | NO_WINDOW["creationflags"]}
               if os.name == "nt" else {"start_new_session": True})
    stdout_parts, stderr_parts = [], []
    events = open(events_path, "wb") if events_path else None

    def write_stdin(proc):
        try:
            proc.stdin.write(stdin_bytes)
        except OSError:
            pass
        finally:
            try:
                proc.stdin.close()
            except OSError:
                pass

    def read_stdout(proc):
        nonlocal events
        for line in iter(proc.stdout.readline, b""):
            stdout_parts.append(line)
            if events is not None:
                try:
                    events.write(line)
                    events.flush()
                except OSError:
                    events = None

    try:
        with subprocess.Popen(command, cwd=str(cwd), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, **options) as proc:
            threads = [threading.Thread(target=write_stdin, args=(proc,), daemon=True),
                       threading.Thread(target=read_stdout, args=(proc,), daemon=True),
                       threading.Thread(target=lambda: stderr_parts.append(proc.stderr.read()), daemon=True)]
            for thread in threads:
                thread.start()
            timed_out = False
            try:
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
                if os.name == "nt":
                    subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                                   capture_output=True, check=False, **NO_WINDOW)
                    if proc.poll() is None:
                        proc.kill()
                else:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                proc.wait()
            for thread in threads:
                thread.join()
            return (None if timed_out else proc.returncode, b"".join(stdout_parts),
                    b"".join(stderr_parts), timed_out)
    finally:
        if events is not None:
            events.close()


def build_command(claude, model, effort):
    return [str(claude), "-p", "--model", model, "--effort", effort,
            "--output-format", "stream-json", "--verbose", "--permission-mode", "bypassPermissions",
            "--no-session-persistence"]


def parse_events(stdout):
    final, tool_calls = {}, 0
    for line in stdout.splitlines():
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if not isinstance(data, dict):
            continue
        if data.get("type") == "result":
            final = data
        elif data.get("type") == "assistant":
            message = data.get("message")
            content = message.get("content", []) if isinstance(message, dict) else []
            if isinstance(content, list):
                tool_calls += sum(isinstance(block, dict) and block.get("type") == "tool_use"
                                  for block in content)
    raw = final.get("usage")
    usage = {}
    if isinstance(raw, dict):
        inputs = [raw[key] for key in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
                  if type(raw.get(key)) is int]
        if inputs:
            usage["input_tokens"] = sum(inputs)
        for source, target in (("cache_read_input_tokens", "cached_input_tokens"),
                               ("cache_creation_input_tokens", "cache_write_input_tokens"),
                               ("output_tokens", "output_tokens")):
            if type(raw.get(source)) is int:
                usage[target] = raw[source]
    return final, usage, tool_calls


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--instruction", required=True, type=Path)
    parser.add_argument("--cd", required=True, type=Path)
    parser.add_argument("--model", required=True)
    parser.add_argument("--effort", required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--delegator", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--events", required=True, type=Path)
    parser.add_argument("--claude")
    parser.add_argument("--timeout", type=int, default=3600)
    args = parser.parse_args(argv)
    try:
        claude = find_claude(args.claude)
        if not claude:
            raise ValueError("claude executable not found")
        instruction = args.instruction.read_bytes()
        instruction.decode("utf-8")
        if not args.cd.is_dir():
            raise ValueError(f"working directory not found: {args.cd}")
        if args.timeout <= 0:
            raise ValueError("timeout must be positive")
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    command = build_command(claude, args.model, args.effort)
    started_at = utc_now()
    try:
        args.out.unlink(missing_ok=True)
        returncode, stdout_bytes, stderr_bytes, timed_out = run_process(
            command, args.cd, instruction, args.timeout, args.events)
    except OSError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    ended_at = utc_now()
    stdout = stdout_bytes.decode("utf-8", errors="replace")
    stderr = stderr_bytes.decode("utf-8", errors="replace")
    try:
        Path(str(args.events) + ".stderr").write_text(stderr, encoding="utf-8", errors="replace", newline="")
        final, usage, tool_calls = parse_events(stdout)
        text = final.get("result")
        text = text if isinstance(text, str) else ""
        args.out.write_text(text, encoding="utf-8", errors="replace", newline="")
        session_id = final.get("session_id") or None
        ok = not timed_out and returncode == 0 and not final.get("is_error") and bool(text.strip())
        result = "중단" if timed_out else "완료" if ok else "실패"
        record = save_record(args=args, cli="claude", model=args.model, effort=args.effort,
                             started_at=started_at, ended_at=ended_at,
                             exit_code=None if timed_out else returncode, result=result, usage=usage,
                             tool_calls=tool_calls, session_id=session_id)
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(dict(ok=ok, returncode=None if timed_out else returncode, result=result,
                          usage=usage, tool_calls=tool_calls, session_id=session_id,
                          num_turns=final.get("num_turns"), record=record), ensure_ascii=True))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
