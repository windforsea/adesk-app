from __future__ import annotations

from ...texts import server_text
import asyncio
from functools import partial

from ...git import host_commit
from ...cli_runner import SessionResumeError
from ...cli_runner.call_usage import merge_call_usage
from .report import task_scope_ended

async def task_head(root):
    return await asyncio.to_thread(host_commit.read_head, root)


def stop_resume_prompt(controls):
    return "\n\n".join(["사용자가 단계를 중지했습니다.",
                        "중지 뒤 받은 구현지시:\n" + "\n".join(controls),
                        "맡은 단계를 이어서 진행하고 최종 보고는 [작업결과]로 쓰세요."])


def user_stopped(err):
    return getattr(err, "user_stop", False) and isinstance(getattr(err, "task_result", None), dict)


async def wait_stop_instruction(controller, request, head):
    wake = asyncio.Event()
    waiting = controller.task_stop_waiting
    resumed = False
    await controller.parts.task_review.set_task_stop_waiting(request, True)
    waiting[request["id"]] = wake
    try:
        while True:
            await wake.wait()
            wake.clear()
            controls = await controller.parts.task_review.take_task_stop_controls(request)
            if controls:
                break
        if head is not None and await task_head(controller.core.root) != head:
            raise ValueError(server_text(None, "task_stop_head_changed"))
        request.pop("stopped_by_user", None)
        resumed = True
        return controls
    finally:
        waiting.pop(request["id"], None)
        await controller.parts.task_review.set_task_stop_waiting(request, False, resumed=resumed)


def _stopped_session(run, original_session):
    result = run.result
    run.raw_text = result.get("text", "")
    run.session_id = result.get("session_id") or run.session_id
    if not task_scope_ended(result):
        raise RuntimeError(server_text(None, "task_execution_scope_unconfirmed"))
    if not run.session_id:
        raise ValueError(server_text(None, "task_stopped_session_missing"))
    if original_session and run.continued and run.session_id != original_session:
        raise ValueError(server_text(None, "task_stopped_session_changed"))
    return run.session_id


async def _resume_turn(controller, request, run, session_id, prompt, head):
    usage = (run.result or {}).get("usage") or {}
    run.prompt = prompt
    request["continue_session_id"] = session_id
    try:
        resumed = await controller.call_task_cli(request, run)
    except SessionResumeError as err:
        raise ValueError(server_text(None, "task_stop_resume_failed", detail=err)) from err
    except asyncio.CancelledError as err:
        if hasattr(err, "task_result"):
            err.task_result["usage"] = merge_call_usage(usage, err.task_result.get("usage") or {})
        raise
    resumed["usage"] = merge_call_usage(usage, resumed.get("usage") or {})
    run.result = resumed
    run.raw_text = resumed.get("text", "")
    if not task_scope_ended(resumed):
        raise RuntimeError(server_text(None, "task_execution_scope_unconfirmed"))
    if resumed.get("session_id") != session_id:
        raise ValueError(server_text(None, "task_stop_resume_wrong_session"))
    if resumed.get("execution_error") or resumed.get("returncode", 0) != 0:
        detail = resumed.get("execution_error") or server_text(None, "task_stop_cli_exit")
        raise ValueError(server_text(None, "task_stop_resume_failed", detail=detail))
    if await task_head(controller.core.root) != head:
        raise ValueError(server_text(None, "task_stop_head_changed"))


async def run_with_stop_resume(controller, request, run, head, first_turn):
    original_session = request.get("continue_session_id")
    turn = first_turn
    try:
        while True:
            try:
                await turn()
                return
            except asyncio.CancelledError as err:
                if not user_stopped(err):
                    raise
                run.result = err.task_result
                session_id = _stopped_session(run, original_session)
                controls = await wait_stop_instruction(controller, request, head)
                turn = partial(_resume_turn, controller, request, run, session_id,
                               stop_resume_prompt(controls), head)
    finally:
        if original_session is None:
            request.pop("continue_session_id", None)
        else:
            request["continue_session_id"] = original_session
