# -*- coding: utf-8 -*-
from __future__ import annotations

from copy import deepcopy

from ...texts import server_text
from ...conversation.basics import find_message
from ...plan import board_files as plan_board_files
from ...storage.store import StoreError
from .. import state_edit
from .catalog import PlanCatalogMixin
from .results import PlanResultsMixin


class PlanRecordsPart(PlanCatalogMixin, PlanResultsMixin):
    PART_DEPENDENCIES = ("git", "plan_steps", "task_execution")

    def __init__(self, core, parts):
        self.core = core
        self.parts = parts
        self.plan_report_actions = set()

    def _assert_board_ready(self):
        if not self.core.root:
            raise ValueError(server_text(None, "plan_project_open_required"))
        if self.core.storage_error:
            raise StoreError(server_text(None, "plan_save_retry_required"))

    def apply_board_report(self, state, proposal, result):
        if proposal.get("status") != "completed":
            return server_text(None, "plan_board_exit_unconfirmed")
        board = result.get("board") or {}
        if not isinstance(board, dict) or not proposal.get("plan_path"):
            return None
        errors = list(result.get("board_errors") or [])
        if errors:
            return server_text(None, "plan_board_format_errors", count=len(errors), detail=errors[0])
        human = board.get("human")
        if human is not None:
            result["board_update"] = dict(proposal_id=proposal["id"], human=human)
        return None

    def apply_board_updates(self, results):
        for result in results:
            update = result.get("board_update")
            if not update:
                continue
            proposal = next((p for p in self.core.state["proposals"] if p["id"] == update["proposal_id"]), None)
            if proposal is None:
                continue
            try:
                human = update.get("human")
                current = plan_board_files.current_work(human)
                if current is not None:
                    loaded = plan_board_files.load(self.core.root, proposal["plan_path"])
                    human = plan_board_files.replace_current(loaded["human_text"], current)
                    plan_board_files.write(self.core.root, proposal["plan_path"], human_text=human)
                candidate = deepcopy(self.core.state)
                next(p for p in candidate["proposals"] if p["id"] == proposal["id"])["board_editor"] = dict(confirmed_by="auto")
                state_edit.put(self.core, candidate, rooms=[proposal["room_id"]])
            except (StoreError, OSError, ValueError, KeyError, TypeError) as exc:
                self.core.events.put(dict(type="ERROR", error=server_text(None, "plan_board_auto_update_failed", detail=exc)))
                candidate = deepcopy(self.core.state)
                report = find_message(candidate, result.get("message_id"))
                if report is not None:
                    report["board_warning"] = server_text(None, "plan_board_update_failed", detail=exc)
                    state_edit.put(self.core, candidate, rooms=[report["room_id"]])
