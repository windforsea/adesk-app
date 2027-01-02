# -*- coding: utf-8 -*-
from __future__ import annotations

import asyncio

from ...texts import server_text
from ...conversation.basics import find_message
from ...plan import board_files as plan_board_files
from ...plan.proposals_state import find_proposal
from ...storage.store import StoreError, store_records
from .. import state_edit
from .catalog import PlanCatalogMixin
from .results import PlanResultsMixin

_BOARD_ERRORS = (StoreError, OSError, ValueError, KeyError, TypeError)


class PlanRecordsPart(PlanCatalogMixin, PlanResultsMixin):
    PART_DEPENDENCIES = ("chat", "git", "plan_queue", "plan_steps", "task_execution")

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

    def _board_updates(self, results):
        for result in results:
            update = result.get("board_update")
            if update:
                proposal = find_proposal(self.core.state, update["proposal_id"])
                if proposal:
                    yield result, proposal, update.get("human")

    @staticmethod
    def _write_board(root, proposal, human):
        current = plan_board_files.current_work(human)
        if current is not None:
            path = proposal["plan_path"]
            loaded = plan_board_files.load(root, path)
            human = plan_board_files.replace_current(loaded["human_text"], current)
            plan_board_files.write(root, path, human_text=human)

    @staticmethod
    def _confirm_board(proposal):
        def confirm(state):
            item = find_proposal(state, proposal["id"])
            if item is None:
                return state_edit.SKIP
            item["board_editor"] = dict(confirmed_by="auto")
        return dict(change=confirm, rooms=[proposal["room_id"]])

    def _board_warning(self, result, exc):
        store_records(self.core.store).error("plan_board_auto_update_failed",
            server_text(None, "plan_board_auto_update_failed", detail=exc), project_root=self.core.root)
        message_id = result.get("message_id")
        report = find_message(self.core.state, message_id)
        if report is None:
            return None
        warning = server_text(None, "plan_board_update_failed", detail=exc)

        def warn(state):
            message = find_message(state, message_id)
            if message is None:
                return state_edit.SKIP
            message["board_warning"] = warning

        return dict(change=warn, rooms=[report["room_id"]])

    def apply_board_updates(self, results):
        for result, proposal, human in self._board_updates(results):
            try:
                self._write_board(self.core.root, proposal, human)
                state_edit.edit(self.core, **self._confirm_board(proposal))
            except _BOARD_ERRORS as exc:
                warning = self._board_warning(result, exc)
                if warning:
                    state_edit.edit(self.core, **warning)

    async def apply_board_updates_async(self, results):
        for result, proposal, human in self._board_updates(results):
            try:
                await asyncio.to_thread(self._write_board, self.core.root, proposal, human)
                await state_edit.edit_async(self.core, **self._confirm_board(proposal))
            except _BOARD_ERRORS as exc:
                warning = self._board_warning(result, exc)
                if warning:
                    await state_edit.edit_async(self.core, **warning)
