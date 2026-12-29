from __future__ import annotations

import asyncio
from concurrent.futures import Future
import io
import os
import queue
import select
import sys
from threading import Thread
import time

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.OpenThread.restype = wintypes.HANDLE
    _kernel32.CancelSynchronousIo.argtypes = [wintypes.HANDLE]
    _kernel32.CancelSynchronousIo.restype = wintypes.BOOL
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL

CLEANUP_TIMEOUT_SECONDS = 5.0


def _resolve(fut, value):
    if not fut.done():
        fut.set_result(value)


def _reject(fut, exc):
    if not fut.done():
        fut.set_exception(exc)


def cancel_pipe_reader(reader):
    if not isinstance(reader, PipeReader):
        return
    reader.closed = True
    reader.queue.put(None)
    if os.name != "nt":
        if reader.stream is not reader.pipe:
            reader.stream.raw.cancel()
        return
    deadline = time.monotonic() + 1.0
    while reader.thread.is_alive() and time.monotonic() < deadline:
        tid = reader.native_id or reader.thread.native_id
        if tid is not None:
            handle = _kernel32.OpenThread(0x0001, False, tid)
            if handle:
                try:
                    _kernel32.CancelSynchronousIo(handle)
                finally:
                    _kernel32.CloseHandle(handle)
        reader.thread.join(timeout=0.01)


class _CancellableRaw(io.RawIOBase):
    def __init__(self, pipe):
        self.source = pipe.raw
        os.set_blocking(pipe.fileno(), False)
        self.waiting, self.waker = os.pipe()

    def readable(self):
        return True

    def readinto(self, buffer):
        while True:
            size = self.source.readinto(buffer)
            if size is not None:
                return size
            poller = select.poll()
            poller.register(self.source.fileno(), select.POLLIN)
            poller.register(self.waiting, select.POLLIN)
            if any(fd == self.waiting for fd, _ in poller.poll()):
                return 0

    def cancel(self):
        if not self.closed:
            os.write(self.waker, b"1")

    def close(self):
        if not self.closed:
            super().close()
            os.close(self.waiting)
            os.close(self.waker)


def _readable_stream(pipe):
    if os.name == "nt" or not isinstance(pipe, io.BufferedReader) or type(pipe).read is not io.BufferedReader.read:
        return pipe
    return io.BufferedReader(_CancellableRaw(pipe))


class PipeReader:
    def __init__(self, pipe):
        self.pipe = pipe
        self.stream = _readable_stream(pipe)
        self.native_id = None
        self.reading = False
        self.buffer = bytearray()
        self.closed = False
        self.queue = queue.Queue()
        self.thread = Thread(target=self._run, daemon=True)

    def start(self):
        self.thread.start()

    def join(self, timeout=None):
        self.thread.join(timeout=timeout)

    def _run(self):
        self.native_id = self.thread.native_id
        while not self.closed:
            item = self.queue.get()
            if item is None or self.closed:
                if item is not None:
                    _, _, loop, fut = item
                    loop.call_soon_threadsafe(_resolve, fut, b"")
                break
            action, size, loop, fut = item
            if fut.done():
                continue
            self.reading = True
            chunk = b""
            try:
                if action == "read":
                    if size > 0 and isinstance(self.pipe, io.BufferedReader) and "read" not in type(self.pipe).__dict__:
                        chunk = self.stream.read1(size)
                    else:
                        chunk = self.stream.read(size) if size > 0 else self.stream.read()
                elif action == "readline":
                    chunk = self.stream.readline(size) if size > 0 else self.stream.readline()
            except TimeoutError as exc:
                if not self.closed:
                    loop.call_soon_threadsafe(_reject, fut, exc)
                    continue
                chunk = b""
            except (OSError, ValueError):
                chunk = b""
            finally:
                self.reading = False
            if chunk:
                if isinstance(chunk, bytes):
                    self.buffer.extend(chunk)
                else:
                    self.buffer.extend(chunk.encode("utf-8", errors="replace"))
            loop.call_soon_threadsafe(_resolve, fut, chunk)
            if not chunk and self.closed:
                break

    async def read(self, size=-1):
        return await self._read("read", size)

    async def readline(self, size=-1):
        return await self._read("readline", size)

    async def _read(self, action, size):
        if self.closed:
            return b""
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        self.queue.put((action, size, loop, fut))
        return await fut


async def drain_stderr(proc, reader):
    try:
        while proc.poll() is None:
            line = await reader.readline()
            if not line:
                break
    except Exception:
        pass


async def read_stdout(job, proc, reader, recover_buffered_output, *, models_only=False) -> str:
    chunks = []
    total_bytes = 0
    while True:
        chunk = await reader.read(8192)
        if not chunk:
            break
        chunks.append(chunk)
        total_bytes += len(chunk)
        if total_bytes > 1048576:
            raise ValueError("OUTPUT_LIMIT_EXCEEDED")
        recovered = recover_buffered_output(job, proc, reader, models_only=models_only)
        if recovered is not None and job is not None and hasattr(job, "evidence"):
            try:
                if job.evidence().get("root_ended") is False:
                    return recovered
            except Exception:
                pass
    return b"".join(chunks).decode("utf-8", errors="replace")


def finalize_collection(provider, result, cleanup_error, format_lingering_error, get_lingering_processes,
                        *, discard_on_cleanup_failure=()):
    status, windows, error, scope = result
    exit_incomplete = f"{provider}_EXIT_INCOMPLETE"
    if status == "fresh":
        if cleanup_error and cleanup_error != exit_incomplete:
            for extra in discard_on_cleanup_failure:
                if extra is not None:
                    extra.clear()
            return "error", [], format_lingering_error(provider, cleanup_error), None
        return "fresh", windows, None, scope

    if cleanup_error == f"{provider}_CLEANUP_TIMEOUT":
        error = cleanup_error
    else:
        error = error or cleanup_error or f"{provider}_PROCESS_ERROR"
    if cleanup_error == exit_incomplete or get_lingering_processes(provider):
        error = format_lingering_error(provider, error)
    return "error", [], error, None


async def _cancel_readers(tasks):
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


def cleanup_process(provider, job, proc, readers=(), loop=None, details=None):
    error = None
    confirmed = job is None
    last_evidence = None
    exit_incomplete = False
    if job is not None:
        try:
            job.terminate()
        except Exception:
            error = f"{provider}_JOB_TERMINATE_FAILED"
        failed = False
        incomplete_polls = 0
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            try:
                evidence = job.evidence()
                last_evidence = evidence
                if evidence.get("active_processes", 0) == 0 and evidence.get("root_ended") is True:
                    confirmed = True
                    exit_incomplete = False
                    break
                if evidence.get("root_ended") is False and evidence.get("exit_requested") is True:
                    exit_incomplete = True
                    incomplete_polls += 1
                    if incomplete_polls >= 3:
                        break
            except Exception:
                failed = True
                break
            time.sleep(0.02)
        if not confirmed and error is None:
            if exit_incomplete:
                error = f"{provider}_EXIT_INCOMPLETE"
            else:
                error = f"{provider}_EXIT_EVIDENCE_{'FAILED' if failed else 'UNCONFIRMED'}"
        try:
            job.close()
        except Exception:
            pass
    if isinstance(details, dict):
        details["evidence"] = last_evidence
        details["exit_incomplete"] = exit_incomplete
    if proc is not None:
        try:
            proc.kill()
        except Exception:
            pass
        try:
            proc.wait(timeout=0.5)
        except Exception:
            pass
    for reader in readers:
        if isinstance(reader, PipeReader):
            cancel_pipe_reader(reader)
    pending = tuple(task for task in readers if task is not None and hasattr(task, "cancel") and not isinstance(task, PipeReader) and not task.done())
    if pending and loop is not None and loop.is_running():
        cancellation = asyncio.run_coroutine_threadsafe(_cancel_readers(pending), loop)
        try:
            cancellation.result(timeout=0.5)
        except Exception:
            pass
    stuck = set()
    for reader in readers:
        if isinstance(reader, PipeReader):
            reader.join(timeout=1.0)
            if reader.thread.is_alive():
                stuck.add(id(reader.pipe))
                error = error or f"{provider}_READER_CANCEL_FAILED"
    if proc is not None:
        for name in ("stdin", "stdout", "stderr"):
            pipe = getattr(proc, name, None)
            if pipe is not None and id(pipe) not in stuck:
                try:
                    pipe.close()
                except Exception:
                    error = error or f"{provider}_PIPE_CLEANUP_FAILED"
    return error, confirmed


class ProcessCleanup:
    def __init__(self, provider, job, proc, readers=(), loop=None):
        self.job = job
        self.proc = proc
        self.details = {}
        self.future = Future()
        self.thread = Thread(target=self._run, args=(provider, readers, loop), daemon=True)

    @property
    def exit_incomplete(self):
        return bool(self.details.get("exit_incomplete"))

    @property
    def evidence(self):
        return self.details.get("evidence")

    def start(self):
        self.thread.start()

    def _run(self, provider, readers, loop):
        self.future.set_result(cleanup_process(provider, self.job, self.proc, readers, loop, self.details))

    async def wait(self):
        return await asyncio.wait_for(asyncio.shield(asyncio.wrap_future(self.future)),
                                      timeout=CLEANUP_TIMEOUT_SECONDS)
