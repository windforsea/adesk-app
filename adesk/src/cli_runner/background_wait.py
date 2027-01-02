from __future__ import annotations

import time
from itertools import chain, islice

from ..conversation.prompt_files import read_section
from .winjob import _is_shell
from . import winjob


RESUME_PROMPT = read_section("2_chat.md", "background_resume")
COMMAND_LIMIT = 3
COMMAND_CHARS = 200
DETAIL_LIMIT = 10
HOLD_SCANS = 3


def wait_display(processes):
    others, shells = [], []
    for item in processes:
        if item["name"].lower() == "conhost.exe":
            continue
        group = shells if _is_shell(item) else others
        group.append(item)
    names = list(dict.fromkeys(item["name"] for item in others or shells))
    commands = [item["command"][:COMMAND_CHARS] for item in islice(chain(others, shells), COMMAND_LIMIT)]
    return names, commands


def wait_details(processes):
    return [dict(item["detail"], command=item["command"][:COMMAND_CHARS])
            for item in islice((item for item in processes if "detail" in item), DETAIL_LIMIT)]


def _has_real_command(processes):
    return any(not item.get("pending_shell") for item in processes)


class BackgroundWait:
    poll_seconds = .25
    wake_output_seconds = 2.0
    wake_grace_seconds = 10.0
    activity_slack_seconds = 1.0
    shell_idle_seconds = 1.0

    def __init__(self, *, wakes, on_change=None, clock=time, helper_roots=False):
        self._clock = clock
        self.wakes = wakes
        self.helper_roots = helper_roots
        self.on_change = on_change
        self.since = self.until = self.last_activity = None
        self.held_at = 0.0
        self.state = None
        self.processes = []
        self.checked_at = 0.0
        self.output_at = self._clock.monotonic()
        self.wake_deadline = None
        self.shown = (False, [], [])
        self._listening = None
        self._exit_pending = False
        self.saw_command = False
        self.idle_at = None

    @property
    def holding(self):
        return self.state is not None

    def _set(self, state):
        if state != "shell" and self._listening is not None:
            self._listening.listen_for_exit(None)
            self._listening = None
        self.state = state
        if state != "wake":
            self._notify()

    def _notify(self):
        active = self.state is not None
        shown = (active, *(wait_display(self.processes) if active else ([], [])))
        if shown == self.shown:
            return
        self.shown = shown
        if self.on_change is not None:
            try:
                self.on_change(*shown)
            except Exception:
                pass

    def activity(self):
        self.last_activity = self._clock.time()
        if self.since is None:
            self.since = self.last_activity - self.activity_slack_seconds

    def output(self):
        self.output_at = self._clock.monotonic()
        if self.state == "wake":
            self.wake_deadline = self.output_at + self.wake_grace_seconds

    def _snapshot(self, job, root_pid):
        options = dict(helper_roots=True) if self.helper_roots else {}
        return winjob.background_snapshot(job, root_pid, self.since, self.until, **options)

    def hold(self, job, root_pid, changed=None):
        self._exit_pending = False
        if changed is not None and hasattr(job, "listen_for_exit"):
            def on_exit():
                if self._listening is job:
                    self._exit_pending = True
                    changed.set()
            self._listening = job
            job.listen_for_exit(on_exit)
        self.until = self.last_activity
        self.processes = []
        self.idle_at = None
        for _ in range(HOLD_SCANS if job is not None else 0):
            self.processes, shell_remains = self._snapshot(job, root_pid)
            if self.processes or not shell_remains:
                break
        self.saw_command = _has_real_command(self.processes)
        self.checked_at = self.held_at = self._clock.monotonic()
        self._set("shell" if self.processes else None)
        return self.state is not None

    def _between_commands(self, shell_remains, now):
        if self.idle_at is None:
            self.idle_at = now
        return now - self.idle_at < self.shell_idle_seconds and shell_remains

    def turn_started(self, *, fresh=False):
        if fresh and self.state is None:
            self.since = None
            self.saw_command = False
        self._set(None)

    def wait_for_wake(self):
        self.wake_deadline = self._clock.monotonic() + (
            self.wake_grace_seconds if self.output_at > self.held_at else self.wake_output_seconds)
        self._set("wake")

    def poll(self, job, root_pid):
        if self.state is None:
            return None
        now = self._clock.monotonic()
        if self.state == "wake":
            if now < self.wake_deadline:
                return None
            self._set(None)
            return "resume"
        if not self._exit_pending and now - self.checked_at < self.poll_seconds:
            return None
        self._exit_pending = False
        self.checked_at = now
        self.processes, shell_remains = self._snapshot(job, root_pid)
        if self.processes:
            self.idle_at = None
            if _has_real_command(self.processes):
                self.saw_command = True
            self._notify()
            return None
        if not self.saw_command:
            self._set(None)
            return None
        if self._between_commands(shell_remains, now):
            return None
        if self.wakes:
            self.wait_for_wake()
            return None
        self._set(None)
        return "resume"
