# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Any, Dict, List


class LoginStateMixin:
    def record_login(self, name: str, logged_in: bool | None) -> None:
        self.__dict__.setdefault("_logins", {})[name] = logged_in

    def knows_login(self, name: str) -> bool:
        return name in self.__dict__.get("_logins", {})

    def remember_login(self, name: str, logged_in: bool | None) -> None:
        self.__dict__.setdefault("_logins", {}).setdefault(name, logged_in)

    def apply_login_state(self, agents: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        logins = self.__dict__.setdefault("_logins", {})
        for agent in agents:
            if agent.get("chat_enabled"):
                agent["chat_enabled"] = logins.get(agent["name"]) is True
        return agents
