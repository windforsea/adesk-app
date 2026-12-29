from __future__ import annotations

import logging
import re
import threading

from ..shell.remote_window import (
    BLANK_PAGES, MINIMUM_SIZE, PROFILE, WINDOW_SIZE, open_external, origin_of, same_origin,
)
from ..texts import server_text
from .panels import load_viewer

logger = logging.getLogger(__name__)

OWN_ADDRESSES = (r"localhost\.*[:/]", r"[^/]*\.localhost\.*[:/]", r"127\.", r"0\.0\.0\.0[:/]", r"\[::1?\][:/]")


def loopback_rules(origin):
    own = re.escape(origin.partition("://")[2]).replace(r"\-", "-")
    blocked = [rf"^[^:]+://([^/]*@)?{address}" for address in OWN_ADDRESSES]
    return ([dict(trigger={"url-filter": pattern}, action=dict(type="block")) for pattern in blocked]
            + [dict(trigger={"url-filter": rf"^{scheme}://{own}/"}, action=dict(type="ignore-previous-rules"))
               for scheme in ("https?", "wss?")])


class RemoteEvents:
    def __init__(self, origin):
        self.origin = origin
        self.broken = False

    def decide(self, url, main, history, user):
        if same_origin(url, self.origin):
            return True
        if main is not True and url in BLANK_PAGES:
            return True
        if main is not False and user:
            open_external(url)
        return False

    def decide_page(self, url):
        return same_origin(url, self.origin)

    def new_window(self, url, user):
        if user and not same_origin(url, self.origin):
            open_external(url)

    def download(self, url):
        pass

    def started(self):
        self.broken = False

    def moved(self):
        pass

    def finished(self):
        self.broken = False

    def stopped(self):
        pass

    def failed(self, reason):
        self.broken = True

    def ended(self):
        self.broken = True


class UnixRemoteHost:
    def __init__(self, data_dir, frame, viewer=None):
        self._folder = data_dir.joinpath(*PROFILE) / "rules"
        self._frame = frame
        self._module = viewer or load_viewer()
        self._shown = None
        self._turn = 0

    def _post(self, job):
        def run():
            try:
                job()
            except Exception as exc:
                logger.warning("Remote window operation failed: %s", exc)

        self._frame.run_on_ui(run)

    def _discard(self):
        self._turn += 1
        shown, self._shown = self._shown, None
        if shown is not None:
            shown["on_closed"] = None
            shown["viewer"].dispose()
            shown["store"].close()

    def _closed(self, shown):
        if self._shown is shown:
            self._shown = None
        shown["store"].close()
        callback, shown["on_closed"] = shown["on_closed"], None
        if callback is not None:
            threading.Thread(target=callback, daemon=True, name="remote-window-closed").start()

    def _with_rules(self, url, done):
        turn = self._turn

        def compiled(rules, error):
            if turn == self._turn:
                done(rules, error)

        self._module.compile_rules(self._folder, loopback_rules(origin_of(url)), compiled)

    def _build(self, url, title, on_closed, rules):
        store = self._module.Store()
        viewer = self._module.Viewer(store, RemoteEvents(origin_of(url)), rules)
        shown = self._shown = dict(viewer=viewer, store=store, on_closed=on_closed)
        viewer.open_window(title, WINDOW_SIZE, MINIMUM_SIZE, lambda: self._closed(shown))
        viewer.open(url)

    def open(self, url, title, on_closed, on_failed):
        if not self._module.supported():
            raise RuntimeError(server_text(None, "remote_window_unavailable"))

        def fail(reason):
            on_failed(reason)
            threading.Thread(target=on_closed, daemon=True, name="remote-window-closed").start()

        def ready(rules, error):
            if error is not None:
                fail(error)
                return
            try:
                self._build(url, title, on_closed, rules)
            except Exception as exc:
                self._discard()
                fail(exc)

        def create():
            self._discard()
            self._with_rules(url, ready)

        self._post(create)

    def navigate(self, url):
        def move():
            shown = self._shown
            if shown is None:
                return

            def ready(rules, error):
                if error is not None or self._shown is not shown:
                    logger.warning("Remote window rules failed: %s", error)
                    return
                shown["viewer"].set_rules(rules)
                shown["viewer"].events = RemoteEvents(origin_of(url))
                shown["viewer"].open(url)

            self._with_rules(url, ready)

        self._post(move)

    def set_title(self, title):
        self._post(lambda: self._shown and self._shown["viewer"].set_title(title))

    def failed(self):
        shown = self._shown
        return shown is not None and shown["viewer"].events.broken

    def close(self):
        self._post(self._discard)
