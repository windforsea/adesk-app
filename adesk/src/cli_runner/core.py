# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Any, Dict

from ..identity import canonical_ai
from .defaults import DEFAULT_TASK_NO_OUTPUT_ALERT_SECONDS, DEFAULT_TIMEOUT_SECONDS


class RunnerCore:
    def __init__(
        self,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        task_no_output_alert_seconds: float = DEFAULT_TASK_NO_OUTPUT_ALERT_SECONDS,
    ):
        self.timeout = timeout
        self.task_no_output_alert_seconds = task_no_output_alert_seconds
        self._active_processes: Dict[str, Dict[str, Any]] = {}

    def _resolve_engine_name(self, agent_id: str) -> str:
        return canonical_ai(agent_id)
