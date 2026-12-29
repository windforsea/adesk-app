# -*- coding: utf-8 -*-
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List

from . import setup


class LoginStateMixin:
    def record_login(self, name: str, logged_in: bool | None) -> None:
        self.__dict__.setdefault("_logins", {})[name] = logged_in

    def knows_login(self, name: str) -> bool:
        return name in self.__dict__.get("_logins", {})

    def remember_login(self, name: str, logged_in: bool | None) -> None:
        self.__dict__.setdefault("_logins", {}).setdefault(name, logged_in)

    def apply_login_state(self, agents: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        logins = self.__dict__.setdefault("_logins", {})
        unknown = [agent["name"] for agent in agents if agent.get("chat_enabled") and agent["name"] not in logins]
        if unknown:
            with ThreadPoolExecutor(max_workers=len(unknown), thread_name_prefix="cli-login") as pool:
                for name, logged_in in zip(unknown, pool.map(setup.verify_login, unknown)):
                    logins.setdefault(name, logged_in)
        for agent in agents:
            if agent.get("chat_enabled"):
                agent["chat_enabled"] = logins.get(agent["name"]) is True
        return agents
