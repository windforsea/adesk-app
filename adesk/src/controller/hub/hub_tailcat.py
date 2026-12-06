from __future__ import annotations

import asyncio

from ...hub.tailcat import TailcatBlockedError


class HubTailcatMixin:
    def _progress_changed(self, percent):
        self._progress = percent
        self.core.publish()

    def _tailcat_notice(self, message, *, warning=False):
        self.tunnel.show_notice(self._text("hub_tailcat_notice_title"), self._text(message), warning=warning)

    async def _binary(self):
        loop = asyncio.get_running_loop()
        self._progress_changed(0)
        try:
            return await asyncio.to_thread(
                self.tunnel.ensure_binary, self.core.store.data_dir / "tools",
                lambda percent: loop.call_soon_threadsafe(self._progress_changed, percent),
                first_run=lambda: loop.call_soon_threadsafe(self._tailcat_notice, "hub_tailcat_first_run"),
            )
        finally:
            self._progress_changed(None)

    async def _start_tailcat(self, start, *args):
        try:
            return await asyncio.to_thread(start, *args)
        except TailcatBlockedError as exc:
            if not self._tailcat_blocked_notified:
                self._tailcat_blocked_notified = True
                self._tailcat_notice("hub_tailcat_blocked_notice", warning=True)
            exc.args = (self._text("hub_tailcat_blocked"),)
            raise
