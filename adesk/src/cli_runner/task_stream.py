from __future__ import annotations

from ..texts import server_text
import asyncio

from .. import finish_trace
from ..task.report_rules import parse_task_report, report_absent
from .call_usage import merge_call_usage
from .engine_io import claude_result_fields
from .progress import agy_error_text, agy_executor_error
from .stream_process import emit_cli_event


def register_task_process(runner, request, request_id, live, project_root, runtime_dir):
    owner = dict(pid=None, created_at=None, executable=None, work_dir=str(project_root),
                 runtime_dir=str(runtime_dir), cleanup_status="unverified", scope_id=None)
    request["process_owner"] = owner
    record = dict(process=None, job=None, owner=owner, cleanup_pending=True,
                  children=[], live_input=live, cancel_lock=asyncio.Lock(), project_root=project_root)
    runner._active_processes[request_id] = record
    return record


def mark_process_started(request, record, scope, scope_id, work_dir, runtime_dir, emit, **handles):
    owner = record["owner"]
    owner.update(pid=scope["root_pid"], created_at=scope["root_created_at"], executable=scope["executable"],
                 scope_id=scope_id, scope_evidence=scope, cleanup_status="running")
    request["pid"] = owner["pid"]
    record.update(handles, pid=owner["pid"], created_at=owner["created_at"], executable=owner["executable"],
                  work_dir=work_dir, runtime_dir=runtime_dir, cleanup_pending=False)
    emit(owner)


RETRY_MISSING = "보고 형식 오류: 마지막 답변에 작업 보고 표시가 없습니다. 남은 작업이 있으면 마친 뒤, 끝났으면 작업을 다시 하지 말고 보고만 형식대로 내세요."
RETRY_INVALID = "보고 형식 오류: 작업을 다시 하지 말고 같은 내용의 보고를 형식대로 다시 내세요."
RETRY_EXECUTOR = ("실행 오류: 직전 응답이 Antigravity 실행 오류로 버려졌습니다. 이미 한 작업은 다시 하지 말고 "
                  "남은 작업을 이어서 하세요. 작업을 마쳤으면 보고만 형식대로 내세요.")
RETRY_EXAMPLE = ("보고는 코드 블록 밖에 쓰세요. 예시:\n[작업결과]완료[/작업결과]\n[요약]작업을 마쳤습니다.[/요약]\n"
                 "[검사]\n- 통과: 구문: 검사 통과\n- 통과: 동작: 검증 통과\n[/검사]\n[커밋]fix: correct report[/커밋]")
class TaskTurn:
    def __init__(self, engine, request, on_event, output_watch=None):
        self.engine, self.request, self.on_event = engine, request, on_event
        self.complete = self.failed = False
        self.errors = []
        self.executor_error = None
        self.retried = 0
        self.invalid_retried = self.waiting = self.report_missing = False
        self.lines = []
        self.usage = {}
        self.output_watch = output_watch

    def emit(self, kind, text):
        if self.on_event:
            emit_cli_event(self.on_event, kind, self.request, self.request["id"], text=text)

    def parse(self, event, lines):
        self.lines = list(lines)
        if self.engine == "Claude":
            text, usage = claude_result_fields(event)
            self.failed = (event.get("subtype") != "success" or event.get("is_error") is not False
                           or bool(event.get("errors")))
        elif self.engine == "Codex":
            text, usage = event.get("text", ""), event.get("usage", {})
            self.failed = event.get("status") == "failed"
        else:
            text, usage = event.get("text", ""), event.get("usage", {})
            self.failed = event.get("stopReason") not in ("end_turn", "cancelled")
        text = text if isinstance(text, str) else ""
        self.executor_error = agy_executor_error(text) if self.engine == "Antigravity" else None
        self.report_missing = report_absent(text)
        context = dict(self.request.get("report_context") or {}, allow_commit_fallback=self.invalid_retried)
        report_errors = [] if self.failed else parse_task_report(text, context)[1]
        self.errors = report_errors
        self.complete = not self.failed and not report_errors
        self.waiting = False
        if text.strip() and self.errors and not self.failed and not self.executor_error:
            self.emit("PROGRESS_TEXT", text)
        return dict(text=text, usage=usage)

    def retry_prompt(self, *, interrupted=False):
        if (self.waiting or self.retried >= 3 or self.failed or interrupted or not self.errors
                or (not self.report_missing and self.invalid_retried)):
            return None
        self.retried += 1
        self.waiting = True
        if self.executor_error:
            self.emit("TOOL_ACTIVITY", agy_error_text(self.executor_error, "cli_agy_retry_continue", original=False))
            return RETRY_EXECUTOR + "\n" + RETRY_EXAMPLE
        if not self.report_missing:
            self.invalid_retried = True
        self.emit("TOOL_ACTIVITY", server_text(None, "cli_report_retry", detail=self.errors[0]))
        lead = RETRY_MISSING if self.report_missing else RETRY_INVALID
        return lead + "\n" + RETRY_EXAMPLE + "\n오류:\n" + "\n".join(f"- {error}" for error in self.errors)

    def holds_background(self):
        return not self.complete and (self.report_missing or not self.errors)

    def should_close(self):
        return not self.waiting and (self.complete or self.failed or bool(self.errors))

    async def start_codex(self, live, runtime_dir, project_root):
        client = live.client
        record = register_task_process(live.runner, self.request, self.request["id"], live, project_root, runtime_dir)

        client.on_assigned = lambda scope: mark_process_started(
            self.request, record, scope, scope["scope_id"], project_root, runtime_dir,
            lambda owner: live.emit("PROCESS_STARTED", owner=owner), process=client.job.process, job=client.job)
        if self.output_watch is not None:
            client.on_output = self.output_watch.touch
        client.on_exit = lambda: finish_trace.start(self.request["id"], runtime_dir,
                                                   lambda text: live.emit("TOOL_ACTIVITY", text=text))
        client.on_scope_checked = lambda: finish_trace.mark(self.request["id"], "job_scope_checked")
        await client.start()

    async def run_codex(self, live, executable, prompt, runtime_dir, project_root, env, reader_grace):
        failure = None
        rpc_error = False
        try:
            try:
                result = await live.run(executable, prompt, runtime_dir, project_root, env=env,
                                        reader_grace=reader_grace)
            except RuntimeError as err:
                if not getattr(err, "codex_process_error", False):
                    raise
                failure = str(err)
                rpc_error = getattr(err, "codex_rpc_error", False)
                result = dict(live.last_result) if live.last_result else dict(model=live.model, effort=live.effort)
                result["text"] = next(reversed(live.messages.values()), result.get("text", ""))
                result["usage"] = merge_call_usage(self.usage, live.usage.result(live.client.thread_id))
            code = live.client.process.returncode
            if live.client.terminated and self.complete:
                code = 0
            if (self.failed or rpc_error) and not code:
                code = 1
            if failure and not code:
                if live.turn_delivery_id is not None:
                    raise RuntimeError(server_text(None, "cli_live_input_unanswered"))
                raise RuntimeError(server_text(None, "cli_codex_turn_missing", detail=failure))
            session_id = live.client.thread_id or live.session_id
            result.update(session_id=session_id, session=result.get("session") or dict(
                session_id=session_id, **live.usage.context_result()),
                process_ended=True, scope_evidence=self.request["process_owner"]["scope_evidence"], returncode=code)
            if code or self.failed:
                error = failure or server_text(None, "cli_task_process_exit", code=code)
                if self.failed:
                    error += "\n" + server_text(None, "cli_codex_task_failed", detail=getattr(self, "error", None))
                stderr = live.client.stderr_tail.decode("utf-8", errors="replace").strip()
                result["execution_error"] = f"{error}\n{stderr}" if stderr else error
            return result
        except BaseException as err:
            err.session_id = (live.client.thread_id if live.client else None) or live.session_id
            raise
