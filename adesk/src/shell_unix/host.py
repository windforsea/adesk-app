from __future__ import annotations

import ctypes
import sys
import threading

from ..shell import app_startup, web_workspace
from ..shell.app_window import APP_ICON
from ..shell.web_workspace_layout import WINDOW_MIN_VISIBLE, valid_window_bounds
from ..storage.store import normalize_text_scale
from ..texts import server_text
from .notice import SystemNotice
from .panels import UnixPanels
from .remote_view import UnixRemoteHost

STATE_SECONDS = .5
UI_SECONDS = 5
MAIN_ADDRESSES = ("", "about:blank")


def is_main_address(url):
    return (url or "").lower().split("#", 1)[0] in MAIN_ADDRESSES


def shows_enough(bounds, areas):
    left, top, width, height = (bounds[key] for key in ("x", "y", "width", "height"))
    return any(
        min(left + width, x + wide) - max(left, x) >= WINDOW_MIN_VISIBLE[0]
        and min(top + height, y + tall) - max(top, y) >= WINDOW_MIN_VISIBLE[1]
        for x, y, wide, tall in areas)


def _load_frame():
    if sys.platform == "darwin":
        from . import frame_mac as frame
    else:
        from . import frame_linux as frame
    return frame


class UnixHost:

    def __init__(self, report_identity, report_attention, emit, frame=None):
        self._frame = frame or _load_frame()
        self.gui = self._frame.GUI
        self.toast = SystemNotice()
        self._report_identity = report_identity
        self._report_attention = report_attention
        self._emit = emit
        self._normal = None

    def prepare(self, html_source, on_failure):
        return {"html": html_source.current_html()}

    def open_screen(self, window, html):
        window.load_html(html, "")

    def attach(self, window, allow_navigation):
        frame = self._frame

        def allowed(url):
            return is_main_address(url) or allow_navigation(url)

        def guard():
            try:
                frame.guard_navigation(window, allowed)
            except Exception as err:
                self._emit({"type": "ERROR", "error": server_text(None, "app_navigation_protection", err=err)})

        def set_icon():
            try:
                frame.set_icon(window, APP_ICON)
            except Exception as err:
                self._report_identity(f"창 아이콘을 바꾸지 못했습니다: {type(err).__name__}: {err}")

        def track():
            try:
                self._remember(frame.read_bounds(window))
                frame.track(window, self._remember, lambda maximized: self._tell_state(window, maximized))
                frame.attach_close(window)
            except Exception as err:
                self._report_attention(f"창 상태를 읽을 준비를 하지 못했습니다: {type(err).__name__}: {err}")

        for job in (guard, set_icon, track):
            self.post(window, job)
        window.events.restored += lambda: self._keep_maximized(window)
        window.maximize = lambda: self.post(window, lambda: self._maximize(window))
        window.restore = lambda: self.post(window, lambda: self._restore(window))
        window._begin_move = lambda: self.post(window, lambda: frame.begin_move(window))
        if frame.begin_resize is not None:
            window._begin_resize = lambda direction: self.post(window, lambda: frame.begin_resize(window, direction))

    def _remember(self, bounds):
        self._normal = bounds

    def _tell_state(self, window, maximized):
        (window.events.maximized if maximized else window.events.restored).set()

    def _keep_maximized(self, window):
        if self._ask(window, lambda: self._frame.is_maximized(window), STATE_SECONDS):
            window.events.maximized.set()

    def _maximize(self, window):
        if not self._frame.is_maximized(window):
            self._remember(self._frame.read_bounds(window))
        self._frame.maximize(window)

    def _restore(self, window):
        self._frame.unmaximize(window, self._normal)

    def _run_here(self, window, job):
        if threading.current_thread() is threading.main_thread():
            return job()
        return self._ask(window, job, UI_SECONDS)

    def _ask(self, window, job, seconds):
        done, found = threading.Event(), {}

        def run():
            try:
                found["value"] = job()
            except Exception as err:
                found["error"] = err
            finally:
                done.set()

        self.post(window, run)
        if not done.wait(seconds):
            raise TimeoutError(threading.current_thread().name)
        if "error" in found:
            raise found["error"]
        return found["value"]

    def post(self, window, job):
        self._frame.run_on_ui(job)

    def read_bounds(self, window):
        def read():
            if not self._frame.is_maximized(window):
                return dict(self._frame.read_bounds(window), maximized=False)
            return None if self._normal is None else dict(self._normal, maximized=True)

        return self._run_here(window, read)

    def restore_bounds(self, window, bounds):
        if not valid_window_bounds(bounds):
            return False
        if self._frame.position_known(window) and not shows_enough(bounds, self._frame.work_areas(window)):
            return False
        self._frame.place(window, bounds)
        return True

    def is_foreground(self, window):
        if getattr(window, "native", None) is None:
            return None
        try:
            return self._run_here(window, lambda: self._frame.is_foreground(window))
        except Exception:
            return None

    def flash(self, window):
        if self.is_foreground(window) is False:
            self._frame.flash(window)

    def activate(self, window):
        self.post(window, lambda: self._frame.activate(window))

    def set_zoom(self, window, scale):
        scale = normalize_text_scale(scale)
        try:
            self._run_here(window, lambda: self._frame.set_zoom(window, scale))
        except TimeoutError:
            return {"ok": False, "error": server_text(None, "window_scale_timeout")}
        except Exception as err:
            return {"ok": False, "error": str(err)}
        return {"ok": True, "scale": scale}

    def show_error(self, title, text):
        app_startup.show_startup_error(text, ctypes)

    def web_panels(self, **options):
        window = options["window"]
        window.events.before_show += lambda: self._frame.prepare(window)
        return web_workspace.WebWorkspace(
            toast=self.toast, engine=UnixPanels(options["data_dir"], self._frame), **options)

    def remote_view(self, window, data_dir):
        return UnixRemoteHost(data_dir, self._frame)
