# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Any, Dict

from ..identity import canonical_ai
from .connection_pool import ConnectionPool
from .defaults import DEFAULT_TASK_NO_OUTPUT_ALERT_SECONDS


class RunnerCore:
    def __init__(
        self,
        task_no_output_alert_seconds: float = DEFAULT_TASK_NO_OUTPUT_ALERT_SECONDS,
    ):
        self.connections = ConnectionPool()
        self.task_no_output_alert_seconds = task_no_output_alert_seconds
        self._active_processes: Dict[str, Dict[str, Any]] = {}

    def _resolve_engine_name(self, agent_id: str) -> str:
        return canonical_ai(agent_id)
