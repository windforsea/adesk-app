from __future__ import annotations

import logging
import threading
from urllib.parse import urlsplit

from ..texts import server_text
from . import external_open, main_view_host, web_workspace_layout

logger = logging.getLogger(__name__)

WINDOW_SIZE = 1200, 800
MINIMUM_SIZE = 360, 560
PROFILE = ("web-profiles", "remote")
LOOPBACK_NAMES = ("localhost", "0.0.0.0", "::", "::1")
BLANK_PAGES = ("about:blank", "about:srcdoc")


def _loopback(host):
    host = (host or "").lower().rstrip(".")
    return host in LOOPBACK_NAMES or host.endswith(".localhost") or host.startswith("127.")


def same_origin(url, origin):
    return isinstance(url, str) and (url == origin or url.startswith(origin + "/"))


def external_allowed(url):
    if not isinstance(url, str):
        return False
    try:
        parsed = urlsplit(url)
        return parsed.scheme.lower() in ("http", "https") and bool(parsed.hostname) and not _loopback(parsed.hostname)
    except ValueError:
        return False


def resource_allowed(url, origin):
    if same_origin(url, origin):
        return True
    try:
        return not _loopback(urlsplit(str(url)).hostname)
    except ValueError:
        return False


def origin_of(url):
    parsed = urlsplit(url)
    return f"{parsed.scheme}://{parsed.netloc}"


def scaled_size(size, dpi, room):
    return tuple(min(round(value * dpi / 96), limit) for value, limit in zip(size, room))


def open_external(url):
    if not external_allowed(url):
        return
    try:
        external_open.open_url(url)
    except Exception as exc:
        logger.warning("Failed to open an external link: %s", type(exc).__name__)


class RemoteView:
    def __init__(self, url, title, on_closed, on_failed, profile):
        from Microsoft.Web.WebView2.WinForms import CoreWebView2CreationProperties

        forms, drawing = web_workspace_layout.WinForms, web_workspace_layout.Drawing
        self.origin = origin_of(url)
        self.url = url
        self.failed = False
        self.core = None
        self._on_closed = on_closed
        self._on_failed = on_failed
        self.form = forms.Form()
        self.form.Text = title
        graphics = self.form.CreateGraphics()
        dpi = graphics.DpiX
        graphics.Dispose()
        frame = self.form.Size - self.form.ClientSize
        area = forms.Screen.FromPoint(forms.Cursor.Position).WorkingArea
        room = area.Width - frame.Width, area.Height - frame.Height
        self.form.ClientSize = drawing.Size(*scaled_size(WINDOW_SIZE, dpi, room))
        self.form.MinimumSize = drawing.Size(*scaled_size(MINIMUM_SIZE, dpi, room))
        self.form.StartPosition = forms.FormStartPosition.Manual
        self.form.Location = drawing.Point(area.X + (area.Width - self.form.Width) // 2,
                                           area.Y + (area.Height - self.form.Height) // 2)
        self.webview = main_view_host.base_webview2_class(web_workspace_layout.ec)()
        properties = CoreWebView2CreationProperties()
        properties.UserDataFolder = str(profile)
        properties.IsInPrivateModeEnabled = True
        self.webview.CreationProperties = properties
        self.webview.AllowExternalDrop = True
        self.webview.Dock = forms.DockStyle.Fill
        self.form.Controls.Add(self.webview)
        self.webview.CoreWebView2InitializationCompleted += self._ready
        self.form.FormClosed += self._closed
        self.form.Show()
        self.webview.EnsureCoreWebView2Async(None)

    def _ready(self, sender, args):
        if not args.IsSuccess:
            self._on_failed(args.InitializationException.Message)
            self.close()
            return
        from Microsoft.Web.WebView2.Core import CoreWebView2PermissionState, CoreWebView2WebResourceContext

        core = self.core = sender.CoreWebView2
        settings = core.Settings
        settings.AreHostObjectsAllowed = False
        settings.IsWebMessageEnabled = False
        settings.AreDevToolsEnabled = False
        settings.IsPasswordAutosaveEnabled = False
        settings.IsGeneralAutofillEnabled = False

        def deny_permission(_, event):
            event.State = CoreWebView2PermissionState.Deny

        def deny_download(_, event):
            event.Cancel = True
            event.Handled = True

        def new_window(_, event):
            event.Handled = True
            if event.IsUserInitiated and not same_origin(str(event.Uri), self.origin):
                open_external(str(event.Uri))

        def navigation(_, event):
            target = str(event.Uri)
            if same_origin(target, self.origin):
                return
            event.Cancel = True
            if event.IsUserInitiated:
                open_external(target)

        def frame_navigation(_, event):
            target = str(event.Uri)
            if not same_origin(target, self.origin) and target not in BLANK_PAGES:
                event.Cancel = True

        def completed(_, event):
            self.failed = not event.IsSuccess

        def resource(_, event):
            if not resource_allowed(str(event.Request.Uri), self.origin):
                event.Response = core.Environment.CreateWebResourceResponse(None, 403, "Forbidden", "")

        def cancel_scheme(_, event):
            event.Cancel = True

        core.PermissionRequested += deny_permission
        core.DownloadStarting += deny_download
        core.NewWindowRequested += new_window
        core.NavigationStarting += navigation
        core.FrameNavigationStarting += frame_navigation
        core.NavigationCompleted += completed
        core.AddWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All)
        core.WebResourceRequested += resource
        if hasattr(core, "LaunchingExternalUriScheme"):
            core.LaunchingExternalUriScheme += cancel_scheme
        core.WindowCloseRequested += lambda *_: self.close()
        core.Navigate(self.url)

    def navigate(self, url):
        self.url, self.origin, self.failed = url, origin_of(url), False
        if self.core is not None:
            self.core.Navigate(url)

    def set_title(self, title):
        self.form.Text = title

    def _closed(self, *_):
        try:
            self.webview.Dispose()
        finally:
            callback, self._on_closed = self._on_closed, None
            if callback is not None:
                threading.Thread(target=callback, daemon=True, name="remote-window-closed").start()

    def close(self):
        if not self.form.IsDisposed:
            self.form.Close()

    def discard(self):
        self._on_closed = None
        self.close()


class RemoteWindowHost:
    def __init__(self, window, data_dir):
        self._window = window
        self._profile = data_dir.joinpath(*PROFILE)
        self._view = None

    def _post(self, job):
        native = getattr(self._window, "native", None)
        if native is None or not web_workspace_layout.WINFORMS_AVAILABLE or native.IsDisposed:
            raise RuntimeError(server_text(None, "remote_window_unavailable"))

        def run():
            try:
                job()
            except Exception as exc:
                logger.warning("Remote window operation failed: %s", exc)

        native.BeginInvoke(web_workspace_layout.System.Action(run))

    def _if_open(self, job):
        def run():
            if self._view is not None and not self._view.form.IsDisposed:
                job(self._view)

        try:
            self._post(run)
        except RuntimeError:
            self._view = None

    def open(self, url, title, on_closed, on_failed):
        def create():
            if self._view is not None:
                self._view.discard()
                self._view = None
            try:
                self._view = RemoteView(url, title, on_closed, on_failed, self._profile)
            except Exception as exc:
                on_failed(exc)
                threading.Thread(target=on_closed, daemon=True, name="remote-window-closed").start()

        self._post(create)

    def navigate(self, url):
        self._if_open(lambda view: view.navigate(url))

    def set_title(self, title):
        self._if_open(lambda view: view.set_title(title))

    def failed(self):
        view = self._view
        return view is not None and view.failed

    def close(self):
        self._if_open(lambda view: view.discard())
