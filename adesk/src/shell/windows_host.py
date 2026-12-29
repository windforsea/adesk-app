from __future__ import annotations

import ctypes
import sys

from ..texts import server_text
from . import (
    app_resources, app_startup, app_window, main_view_host, remote_window,
    web_toast, web_workspace, web_workspace_layout, window_attention,
)


class WindowsHost:

    def __init__(self, report_identity, report_attention, emit):
        self.gui = "edgechromium" if sys.platform == "win32" else None
        self.toast = web_toast.WebToast()
        self._report_identity = report_identity
        self._report_attention = report_attention
        self._emit = emit
        self._virtual_host = False
        self._handle = None

    def prepare(self, html_source, on_failure):
        self._virtual_host = main_view_host.install_main_view_host(
            html_source.current_html, on_failure=on_failure)
        if self._virtual_host:
            return {"url": app_resources.MAIN_VIEW_URL}
        return {"html": html_source.current_html()}

    def open_screen(self, window, html):
        if self._virtual_host:
            main_view_host.navigate_main_view(window, app_resources.MAIN_VIEW_URL)
        else:
            window.load_html(html)

    def attach(self, window, allow_navigation):
        self._guard_navigation(window, allow_navigation)
        self._read_handle(window)
        app_window.apply_window_icon(window, self._report_identity)
        web_workspace_layout.configure_native_frame(window)

    def _guard_navigation(self, window, allow_navigation):
        def guard():
            try:
                webview = window.native.browser.webview
                webview.CoreWebView2.Settings.IsZoomControlEnabled = False

                def on_navigation(sender, args):
                    if not allow_navigation(args.Uri):
                        args.Cancel = True

                webview.NavigationStarting += on_navigation
            except Exception as err:
                self._emit({"type": "ERROR", "error": server_text(None, "app_navigation_protection", err=err)})

        self.post(window, guard)

    def _read_handle(self, window):
        def read():
            try:
                self._handle = int(window.native.Handle.ToInt64())
            except Exception as err:
                self._report_attention(f"작업 표시줄 알림을 준비하지 못했습니다: {type(err).__name__}: {err}")

        self.post(window, read)

    def post(self, window, job):
        from System import Action
        window.native.BeginInvoke(Action(job))

    def read_bounds(self, window):
        return web_workspace_layout.capture_window_bounds(window)

    def restore_bounds(self, window, bounds):
        return web_workspace_layout.restore_window_bounds(window, bounds)

    def is_foreground(self, window):
        native = getattr(window, "native", None)
        if native is None:
            return None
        return window_attention.foreground_window(
            self._handle, lambda job: web_workspace_layout.run_on_ui_thread(native, job))

    def flash(self, window):
        window_attention.flash_taskbar(self._handle)

    def activate(self, window):
        web_toast.activate_window(window)

    def set_zoom(self, window, scale):
        return app_window.apply_page_zoom(window, scale)

    def show_error(self, title, text):
        if sys.platform == "win32":
            app_startup.show_message_box(title, text, app_startup.MB_ICONERROR, ctypes)
        else:
            print(text, file=sys.stderr)

    def web_panels(self, **options):
        return web_workspace.WebWorkspace(toast=self.toast, **options)

    def remote_view(self, window, data_dir):
        return remote_window.RemoteWindowHost(window, data_dir)
