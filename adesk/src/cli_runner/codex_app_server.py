from __future__ import annotations

from ..texts import server_text
import asyncio
from collections import deque
import json
import os
from pathlib import Path
import subprocess

import psutil

from .winjob import remaining_processes
from .cli_paths import codex_app_server_command
from .process import ProcessMixin, close_pipes, validate_windows_command
from .engine_io import display_failed
from . import process as cli_process
from . import winjob


class CodexAppServerError(RuntimeError):
    def __init__(self, method, error):
        self.method = method
        self.code = error.get("code")
        self.data = error.get("data")
        super().__init__(f"{method}: {error.get('message', server_text(None, 'cli_jsonrpc_error'))} ({self.code})")


class CodexAppServerClosed(RuntimeError):
    pass


class CodexAppServerTimeout(TimeoutError):
    pass


class CodexAppServerClient(ProcessMixin):
    child_grace_seconds = 1.0

    def __init__(self, command=None, *, cwd=None, env=None, request_timeout=30.0,
                 shutdown_timeout=2.0, reader_grace_seconds=None, collect_terminated=True):
        self.command = list(command) if command is not None else codex_app_server_command("codex")
        self.cwd = Path(cwd or Path.cwd())
        self.env = dict(os.environ if env is None else env, PYTHONUTF8="1", PYTHONUNBUFFERED="1")
        self.request_timeout = request_timeout
        self.shutdown_timeout = shutdown_timeout
        self.reader_grace_seconds = reader_grace_seconds
        self.on_assigned = self.on_exit = self.on_scope_checked = None
        self.on_output = self.on_stderr = None
        self.collect_terminated = collect_terminated
        self.output_timed_out = self.orphaned_children = self.terminated = False
        self.terminated_processes = []
        self.process = None
        self.job = None
        self.thread_id = None
        self.owns_thread = False
        self.current_turn_id = None
        self.notifications = asyncio.Queue()
        self.denied_requests = []
        self.stderr_tail = bytearray()
        self._pending = {}
        self._outgoing = asyncio.Queue()
        self._next_id = 0
        self._failure = None
        self._failed = asyncio.Event()
        self._closing = False
        self.parked = False
        self._closed = False
        self._close_lock = asyncio.Lock()
        self._close_task = None
        self._tasks = []
        self._completed_turns = deque(maxlen=64)
        self._active_processes = {}

    async def start(self):
        if self.process is not None or self._closing:
            raise RuntimeError(server_text(None, "cli_appserver_started_once"))
        pipes = dict(stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if os.name == "nt":
            validate_windows_command(self.command)
            self.job = winjob.WindowsJob()
            try:
                self.process = self.job.launch(self.command, cwd=self.cwd, env=self.env,
                                               on_assigned=self.on_assigned, **pipes)
            except BaseException:
                self.job.close()
                raise
        else:
            self.process = await asyncio.create_subprocess_exec(
                *self.command, cwd=self.cwd, env=self.env, **pipes)
            proc = psutil.Process(self.process.pid)
            self._active_processes["app-server"] = dict(
                process=self.process, pid=proc.pid, created_at=proc.create_time(), executable=proc.exe(),
                owner={}, children=[], children_verified=False)
        self._tasks = [asyncio.create_task(coro) for coro in
                       (self._read_stdout(), self._write_stdin(), self._read_stderr(), self._watch_exit())]
        return self

    def alive(self):
        if self._failure or self._closing or self.process is None:
            return False
        return (self.process.poll() if self.job else self.process.returncode) is None

    def park(self):
        self.parked = True
        self.on_output = self.on_stderr = None
        self.notifications = asyncio.Queue()
        self.denied_requests.clear()
        self.stderr_tail.clear()

    async def reset_session(self, old):
        await self.request("thread/unsubscribe", dict(threadId=old))
        await self.start_thread(**self.thread_options)
        self.usage_total = None
        return self.thread_id

    async def initialize(self):
        result = await self.request("initialize", {
            "clientInfo": {"name": "adesk", "version": "1.0.0"},
        })
        self._queue_message({"method": "initialized", "params": {}})
        return result

    @staticmethod
    def _thread_params(params):
        config = dict(params.get("config") or {}, model_context_window=872000,
                      model_auto_compact_token_limit=784800, model_auto_compact_token_limit_scope="total")
        return dict(params, config=config, approvalPolicy="never", sandbox="danger-full-access")

    async def start_thread(self, **params):
        result = await self.request("thread/start", self._thread_params(params))
        self._set_thread(result)
        self.owns_thread = not params.get("ephemeral", False)
        return result

    async def resume_thread(self, thread_id, **params):
        resume_params = self._thread_params(params)
        resume_params["threadId"] = thread_id
        try:
            result = await self.request("thread/resume", resume_params)
        except CodexAppServerError as err:
            if f"session {thread_id} is archived" not in str(err):
                raise
            try:
                thread = (await self.request("thread/read", dict(threadId=thread_id, includeTurns=False)))["thread"]
            except (CodexAppServerError, KeyError):
                raise err
            if not self._owned_thread(thread):
                raise err
            await self.unarchive_thread(thread_id)
            result = await self.request("thread/resume", resume_params)
        self._set_thread(result)
        self.owns_thread = self._owned_thread(result["thread"])
        return result

    @staticmethod
    def _owned_thread(thread):
        path = thread.get("path")
        if not path:
            return False
        try:
            with Path(path).open(encoding="utf-8", errors="replace") as stream:
                meta = json.loads(stream.readline(65536))
            return (meta.get("type") == "session_meta"
                    and meta.get("payload", {}).get("id") == thread.get("id")
                    and meta["payload"].get("originator") == "adesk")
        except (OSError, ValueError, TypeError, AttributeError):
            return False

    async def archive_thread(self):
        return await self.request("thread/archive", dict(threadId=self._require_thread()), timeout=5.0)

    async def unarchive_thread(self, thread_id):
        return await self.request("thread/unarchive", dict(threadId=thread_id), timeout=5.0)

    def _set_thread(self, result):
        self.thread_id = result["thread"]["id"]
        self.current_turn_id = next((turn["id"] for turn in reversed(result["thread"].get("turns", []))
                                     if turn.get("status") == "inProgress"
                                     and turn["id"] not in self._completed_turns), None)

    async def start_turn(self, input, **params):
        thread_id = self._require_thread()
        result = await self.request("turn/start", dict(params, threadId=thread_id, input=input))
        turn = result["turn"]
        if self.thread_id == thread_id and turn["id"] not in self._completed_turns:
            self.current_turn_id = turn["id"] if turn.get("status") == "inProgress" else None
        return result

    async def steer_turn(self, input, *, client_user_message_id=None):
        params = dict(threadId=self._require_thread(), expectedTurnId=self._require_turn(), input=input)
        if client_user_message_id is not None:
            params["clientUserMessageId"] = client_user_message_id
        return await self.request("turn/steer", params)

    async def interrupt_turn(self):
        return await self.request("turn/interrupt", {
            "threadId": self._require_thread(), "turnId": self._require_turn(),
        })

    def _require_thread(self):
        if self.thread_id is None:
            raise RuntimeError(server_text(None, "cli_appserver_no_thread"))
        return self.thread_id

    def _require_turn(self):
        if self.current_turn_id is None:
            raise RuntimeError(server_text(None, "cli_appserver_no_turn"))
        return self.current_turn_id

    async def request(self, method, params, *, timeout=None):
        self._check_open()
        self._next_id += 1
        request_id = self._next_id
        future = asyncio.get_running_loop().create_future()
        self._pending[request_id] = (future, method)
        limit = self.request_timeout if timeout is None else timeout
        try:
            self._queue_message(dict(id=request_id, method=method, params=params))
            return await asyncio.wait_for(future, limit)
        except asyncio.TimeoutError as err:
            raise CodexAppServerTimeout(server_text(None, "cli_appserver_timeout", method=method,
                                                    seconds=f"{limit:g}")) from err
        finally:
            self._pending.pop(request_id, None)

    def _check_open(self):
        if self._failure is not None:
            raise self._failure
        if self.process is None or self._closing:
            raise CodexAppServerClosed(server_text(None, "cli_appserver_not_open"))

    def _queue_message(self, message):
        self._check_open()
        payload = dict(jsonrpc="2.0", **message)
        self._outgoing.put_nowait((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))

    async def _write_stdin(self):
        try:
            while True:
                data = await self._outgoing.get()
                if data is None:
                    if self.job is not None:
                        await asyncio.to_thread(self.process.stdin.close)
                    else:
                        self.process.stdin.close()
                        await self.process.stdin.wait_closed()
                    return
                if self.job is not None:
                    await asyncio.to_thread(self._write_bytes, data)
                else:
                    self.process.stdin.write(data)
                    await self.process.stdin.drain()
        except (OSError, ValueError) as err:
            self._fail(CodexAppServerClosed(server_text(None, "cli_appserver_input_closed", detail=err)))

    def _write_bytes(self, data):
        self.process.stdin.write(data)
        self.process.stdin.flush()

    async def _chunks(self, stream):
        if self.job is None:
            while chunk := await stream.read(65536):
                yield chunk
            return
        queue, stop = cli_process.start_pipe_reader(stream.read1, 65536, asyncio.get_running_loop())
        try:
            while True:
                chunk, error = await queue.get()
                if error:
                    raise error
                if not chunk:
                    return
                yield chunk
        finally:
            stop.set()

    async def _read_stdout(self):
        pending = bytearray()
        try:
            async for chunk in self._chunks(self.process.stdout):
                self._output_seen()
                search_from = len(pending)
                pending.extend(chunk)
                start = 0
                while (end := pending.find(b"\n", search_from)) != -1:
                    self._receive(pending[start:end])
                    start = search_from = end + 1
                if start:
                    del pending[:start]
            if pending:
                self._receive(pending)
            self._fail(CodexAppServerClosed(server_text(None, "cli_appserver_output_closed")))
        except (OSError, ValueError, TypeError, KeyError) as err:
            self._fail(CodexAppServerClosed(server_text(None, "cli_appserver_output_failed", detail=err)))

    def _output_seen(self):
        if self.on_output:
            try:
                self.on_output()
            except Exception as err:
                display_failed("output", err)

    def _receive(self, line):
        if not line.strip():
            return
        message = json.loads(line.decode("utf-8", errors="replace"))
        if not isinstance(message, dict):
            raise ValueError(server_text(None, "cli_jsonrpc_not_object"))
        if "method" in message:
            if "id" in message:
                self._deny_request(message)
            else:
                self._track_turn(message)
                if not self.parked:
                    self.notifications.put_nowait(message)
        elif "id" in message:
            self._resolve(message)

    @staticmethod
    def _invalid_response(method):
        return CodexAppServerError(method, dict(message=server_text(None, "cli_jsonrpc_response_invalid")))

    def _resolve(self, message):
        request_id = message["id"]
        if isinstance(request_id, bool) or not isinstance(request_id, (int, str)):
            for future, method in self._pending.values():
                if not future.done():
                    future.set_exception(self._invalid_response(method))
            return
        pending = self._pending.get(request_id)
        if pending is None or pending[0].done():
            return
        future, method = pending
        if "error" in message:
            error = message["error"]
            future.set_exception(CodexAppServerError(method, error if isinstance(error, dict) else dict(message=str(error))))
        elif "result" in message:
            future.set_result(message["result"])
        else:
            future.set_exception(self._invalid_response(method))

    def _track_turn(self, message):
        params = message.get("params")
        if not isinstance(params, dict) or params.get("threadId") != self.thread_id:
            return
        turn = params.get("turn")
        turn_id = turn.get("id") if isinstance(turn, dict) else None
        if isinstance(turn_id, bool) or not isinstance(turn_id, (int, str)):
            return
        method = message["method"]
        if method == "turn/started":
            if turn_id not in self._completed_turns:
                self.current_turn_id = turn_id
        elif method == "turn/completed":
            self._completed_turns.append(turn_id)
            if self.current_turn_id == turn_id:
                self.current_turn_id = None

    def _deny_request(self, message):
        method = message["method"]
        if method in ("item/commandExecution/requestApproval", "item/fileChange/requestApproval"):
            response = {"result": {"decision": "decline"}}
        elif method in ("applyPatchApproval", "execCommandApproval"):
            response = {"result": {"decision": {"denied": {"rejection": "클라이언트에서 거절했습니다."}}}}
        elif method == "item/permissions/requestApproval":
            response = {"result": {"permissions": {}, "scope": "turn"}}
        elif method == "mcpServer/elicitation/request":
            response = {"result": {"action": "decline", "content": None}}
        elif method == "item/tool/requestUserInput":
            response = {"result": {"answers": {}}}
        elif method == "item/tool/call":
            response = {"result": {"success": False, "contentItems": []}}
        else:
            response = {"error": {"code": -32601, "message": "클라이언트에서 지원하지 않는 서버 요청입니다."}}
        self.denied_requests.append(dict(id=message["id"], method=method, **response))
        self._queue_message(dict(id=message["id"], **response))

    async def _read_stderr(self):
        try:
            async for chunk in self._chunks(self.process.stderr):
                self._output_seen()
                if self.on_stderr:
                    self.on_stderr(chunk)
                self.stderr_tail.extend(chunk)
                cli_process.keep_tail(self.stderr_tail)
        except (OSError, ValueError) as err:
            self._fail(CodexAppServerClosed(server_text(None, "cli_appserver_stderr_failed", detail=err)))
        finally:
            cli_process.keep_tail(self.stderr_tail, final=True)

    async def _wait_process(self):
        return await cli_process.wait_exit(self.process, "Codex")

    async def _watch_exit(self):
        code = await self._wait_process()
        if self.on_exit:
            self.on_exit()
        if code:
            self._fail(CodexAppServerClosed(server_text(None, "cli_appserver_exit", code=code)))

    def _fail(self, error):
        if self._failure is None:
            self._failure = error
            self._failed.set()
        for future, _ in self._pending.values():
            if not future.done():
                future.set_exception(self._failure)

    async def next_notification(self, *, timeout=None, changed=None):
        if not self.notifications.empty():
            return self.notifications.get_nowait()
        if self._failure is not None:
            raise self._failure
        queued = asyncio.create_task(self.notifications.get())
        failed = asyncio.create_task(self._failed.wait())
        waits = [queued, failed]
        if changed is not None:
            waits.append(asyncio.create_task(changed.wait()))
        try:
            await asyncio.wait(waits, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in waits:
                task.cancel()
            await asyncio.gather(*waits, return_exceptions=True)
        if queued.done() and not queued.cancelled():
            return queued.result()
        if not self.notifications.empty():
            return self.notifications.get_nowait()
        if self._failure is not None:
            raise self._failure
        raise asyncio.TimeoutError

    async def close(self):
        if self._close_task is None or (self._close_task.done() and not self._closed):
            self._close_task = asyncio.create_task(self._close())
        try:
            await asyncio.shield(self._close_task)
        except asyncio.CancelledError:
            await self._close_task
            raise

    async def _close(self):
        async with self._close_lock:
            if self._closed:
                return
            self._closing = True
            self._fail(CodexAppServerClosed(server_text(None, "cli_appserver_closed")))
            if self.process is None:
                self._closed = True
                return
            if self.job is None:
                record = self._active_processes["app-server"]
                try:
                    record["children"] = psutil.Process(self.process.pid).children(recursive=True)
                    record["children_verified"] = True
                except psutil.NoSuchProcess:
                    pass
            self._outgoing.put_nowait(None)
            try:
                await asyncio.wait_for(asyncio.shield(asyncio.gather(
                    self._tasks[1], self._tasks[3])), self.shutdown_timeout)
            except asyncio.TimeoutError:
                pass
            if self.job is not None and not self.job.closed:
                scope = self.job.evidence()
                check_orphans = self.on_scope_checked and not self.collect_terminated and scope["root_ended"]
                grace = .2 if check_orphans else self.child_grace_seconds if self.collect_terminated else 0
                if scope["root_ended"] and scope["active_processes"] and grace > 0:
                    deadline = asyncio.get_running_loop().time() + grace
                    while scope["active_processes"] and asyncio.get_running_loop().time() < deadline:
                        await cli_process.cleanup_pause("Codex")
                        scope = self.job.evidence()
                if check_orphans:
                    self.orphaned_children = bool(scope["active_processes"])
                if scope["active_processes"]:
                    if self.collect_terminated:
                        root_pid = self.process.pid if self.process is not None else None
                        self.terminated_processes = remaining_processes(self.job, root_pid)
                    self.terminated = True
                    self.job.terminate()
                deadline = asyncio.get_running_loop().time() + 5.0
                while True:
                    scope = self.job.evidence()
                    if scope["root_ended"] and scope["active_processes"] == 0:
                        self.job.final_evidence = scope
                        break
                    if asyncio.get_running_loop().time() >= deadline:
                        raise RuntimeError(server_text(None, "cli_job_reclaim_failed"))
                    await cli_process.cleanup_pause("Codex")
                self.job.close()
            elif self.job is None:
                await self.cancel("app-server")
            if self.on_scope_checked:
                self.on_scope_checked()
            if self._tasks:
                grace = cli_process.READER_GRACE_SECONDS if self.reader_grace_seconds is None else self.reader_grace_seconds
                _, pending = await asyncio.wait(self._tasks, timeout=grace)
                self.output_timed_out = bool(pending)
                for task in pending:
                    task.cancel()
                await asyncio.gather(*self._tasks, return_exceptions=True)
            if self.job is not None:
                close_pipes((self.process.stdin, self.process.stdout, self.process.stderr))
            self.current_turn_id = None
            self._closed = True

    async def __aenter__(self):
        await self.start()
        try:
            await self.initialize()
        except BaseException:
            await self.close()
            raise
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        await self.close()
