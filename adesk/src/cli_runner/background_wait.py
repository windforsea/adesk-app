from __future__ import annotations

import time

from ..conversation.prompt_files import read_section
from .winjob import _is_shell
from . import winjob


RESUME_PROMPT = read_section("2_chat.md", "background_resume")
SHELL_WAIT_SECONDS = 60 * 60
WAIT_CHECK_SECONDS = .5
COMMAND_LIMIT = 3
COMMAND_CHARS = 200


def wait_display(processes):
    shown = [item for item in processes if item["name"].lower() != "conhost.exe"]
    others = [item for item in shown if not _is_shell(item)]
    shells = [item for item in shown if _is_shell(item)]
    names = list(dict.fromkeys(item["name"] for item in others or shells))
    commands = [item["command"][:COMMAND_CHARS] for item in (*others, *shells)][:COMMAND_LIMIT]
    return names, commands


class BackgroundWait:
    poll_seconds = .25
    wake_output_seconds = 2.0
    wake_grace_seconds = 10.0
    activity_slack_seconds = 1.0

    def __init__(self, *, wakes, chat=False, on_change=None, clock=time):
        self._clock = clock
        self.wakes = wakes
        self.chat = chat
        self.on_change = on_change
        self.since = self.until = self.last_activity = None
        self.held_at = 0.0
        self.state = None
        self.processes = []
        self.checked_at = 0.0
        self.output_at = self._clock.monotonic()
        self.wake_deadline = None
        self.shown = (False, [], [])

    @property
    def holding(self):
        return self.state is not None

    def _set(self, state):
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

    def hold(self, job, root_pid):
        self.until = self.last_activity
        self.processes = winjob.background_processes(job, root_pid, self.since, self.until) if job is not None else []
        self.checked_at = self.held_at = self._clock.monotonic()
        self._set("shell" if self.processes else None)
        return self.state is not None

    def turn_started(self, *, fresh=False):
        if fresh and self.state is None:
            self.since = None
        self._set(None)

    def poll(self, job, root_pid):
        if self.state is None:
            return None
        now = self._clock.monotonic()
        if self.chat and self.state == "shell" and now - self.held_at >= SHELL_WAIT_SECONDS:
            self._set(None)
            return "release"
        if self.state == "wake":
            if now < self.wake_deadline:
                return None
            self._set(None)
            return "resume"
        if now - self.checked_at < self.poll_seconds:
            return None
        self.checked_at = now
        self.processes = winjob.background_processes(job, root_pid, self.since, self.until)
        if self.processes:
            self._notify()
            return None
        if self.wakes:
            self.wake_deadline = now + (self.wake_grace_seconds if self.output_at > self.held_at
                                        else self.wake_output_seconds)
            self._set("wake")
            return None
        self._set(None)
        return "resume"
