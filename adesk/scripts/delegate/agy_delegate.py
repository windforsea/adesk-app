#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from acp_delegate import DelegateHooks, new_state, run_and_report, run_session  # noqa: E402
from adesk.src.cli_runner.cli_paths import cli_environment, find_cli_executable  # noqa: E402
from adesk.src.cli_runner.agy_conversations import delete_conversation  # noqa: E402
from adesk.src.cli_runner.agy_plugin_mcp import with_plugin_mcp  # noqa: E402
from adesk.src.cli_runner.call_usage import _collect_call_usage  # noqa: E402
from adesk.src.cli_runner.codex_app_server import CodexAppServerClient  # noqa: E402

DEFAULT_MODEL = "gemini-helium-high"
DEFAULT_EFFORT = "high"


def build_command(agy, add_dirs=()):
    command = [str(agy), "acp", "--dangerously-skip-permissions"]
    for directory in add_dirs:
        command += ["--add-dir", directory]
    return command


class _Agy(DelegateHooks):
    cli = "agy"

    async def session_params(self, args):
        return await asyncio.to_thread(
            with_plugin_mcp, dict(cwd=str(args.cwd.resolve()), additionalDirectories=args.add_dir))

    def protocol_error(self):
        return RuntimeError("Antigravity ACP 프로토콜 버전이 지원되지 않습니다. agy를 업데이트하세요.")

    def mismatch_error(self):
        return RuntimeError("Antigravity ACP가 다른 대화 ID로 재개했습니다.")

    def missing_id_error(self):
        return RuntimeError("Antigravity ACP가 대화 ID를 반환하지 않았습니다.")

    async def select_model(self, client, args, session_id):
        for config_id, value in (("model", args.model), ("thought_level", args.effort), ("mode", "accept-edits")):
            await client.request("session/set_config_option",
                                 dict(sessionId=session_id, configId=config_id, value=value))

    def complete(self, client, state, session_id, result, line, text, received):
        state["usage"] = _collect_call_usage("Antigravity", [line], {})
        state["text"] = text
        if result.get("stopReason") != "end_turn":
            state["error"] = f"Antigravity ACP 턴이 완료되지 않았습니다 (stopReason={result.get('stopReason')})."


async def run(command, args, instruction, events):
    client = CodexAppServerClient(command, cwd=args.cwd, env=cli_environment("Antigravity"))
    return await run_session(client, _Agy(), args, instruction, events, new_state())


def main(argv=None):
    parser = argparse.ArgumentParser(description="agy 위임을 ACP로 실행한다")
    parser.add_argument("--instruction", required=True, type=Path, help="위임 지시문 파일(UTF-8)")
    parser.add_argument("--cwd", required=True, type=Path, help="agy 작업 폴더")
    parser.add_argument("--add-dir", action="append", default=[], help="읽거나 고칠 경로(반복 가능)")
    parser.add_argument("--out", required=True, type=Path, help="최종 답 텍스트 파일")
    parser.add_argument("--events", required=True, type=Path, help="ACP 알림 원본 파일(stderr는 같은 이름 + .stderr)")
    parser.add_argument("--agy", help="agy 실행 파일(기본: PATH와 설치 폴더에서 탐색)")
    parser.add_argument("--task", default="-")
    parser.add_argument("--delegator", default="-")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="실행 모델 (기본: gemini-helium-high)")
    parser.add_argument("--effort", default=DEFAULT_EFFORT, help="사고 강도 (기본: high)")
    parser.add_argument("--keep-session", action="store_true", help="종료 뒤 대화를 지우지 않고 ID를 결과에 남긴다")
    parser.add_argument("--resume", help="이어 쓸 기존 대화 ID")
    args = parser.parse_args(argv)

    agy = args.agy or find_cli_executable("agy")
    try:
        if not agy:
            raise ValueError("agy executable not found")
        instruction = args.instruction.read_text(encoding="utf-8")
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2

    return run_and_report(
        args, cli="agy", model=args.model.removesuffix("-high"), delete=delete_conversation,
        execute=lambda events: asyncio.run(run(build_command(agy, args.add_dir), args, instruction, events)))


if __name__ == "__main__":
    sys.exit(main())
