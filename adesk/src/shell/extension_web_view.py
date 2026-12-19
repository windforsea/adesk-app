from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import urlsplit

from . import main_view_host, web_popup, web_workspace_layout

logger = logging.getLogger(__name__)


def is_allowed_web_url(url: Any) -> bool:
    if not isinstance(url, str):
        return False
    cleaned = url.strip()
    if not cleaned or any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in cleaned):
        return False
    try:
        parsed = urlsplit(cleaned)
        _ = parsed.port
    except ValueError:
        return False
    return parsed.scheme.lower() in ("http", "https") and bool(parsed.hostname)


class ExtensionWebView:
    def __init__(
        self,
        *,
        data_dir: Path,
        report_error: Optional[Callable[[str], None]] = None,
        on_first_load_failed: Optional[Callable[[str, Any], None]] = None,
    ) -> None:
        self._data_dir = Path(data_dir)
        self._report_error = report_error
        self._on_first_load_failed = on_first_load_failed
        self._generation = 0
        self._form: Any = None
        self._container: Any = None
        self._webview: Any = None
        self._target_url = ""
        self._visible = False
        self._first_nav_pending = False
        self._first_nav_failed = False
        self._first_nav_succeeded = False
        self._active_nav_id: Any = None
        self._downloaded = False
        self._using_shared_env = False
        self._init_nav_pending = False
        self._last_error = ""
        self._handlers: list[tuple[Any, str, Callable[..., Any]]] = []

    @property
    def created(self) -> bool:
        return self._container is not None and self._webview is not None

    @property
    def visible(self) -> bool:
        return self._visible

    @property
    def failed(self) -> bool:
        return self._first_nav_failed

    @property
    def last_error(self) -> str:
        return self._last_error

    def _report(self, message: str) -> None:
        logger.warning("Extension web view: %s", message)
        if callable(self._report_error):
            try:
                self._report_error(message)
            except Exception:
                pass

    def _subscribe(self, target: Any, attr: str, handler: Callable[..., Any]) -> None:
        if not hasattr(target, attr):
            return
        try:
            event = getattr(target, attr)
            event += handler
            self._handlers.append((target, attr, handler))
        except Exception:
            pass

    def _unsubscribe_all(self) -> None:
        for target, attr, handler in self._handlers:
            try:
                event = getattr(target, attr)
                event -= handler
            except Exception:
                pass
        self._handlers.clear()

    def _notify_first_load_failed(self, reason: str, detail: Any) -> None:
        self._last_error = str(detail or "").strip()
        self._report(f"{reason}: {detail}")
        if callable(self._on_first_load_failed):
            try:
                self._on_first_load_failed(reason, detail)
            except Exception:
                pass

    def _hook_events(self, wv: Any, gen: int) -> None:
        def on_nav_starting(_sender: Any, args: Any) -> None:
            if gen != self._generation:
                args.Cancel = True
                return
            uri = str(getattr(args, "Uri", "") or "").strip()
            if not is_allowed_web_url(uri):
                args.Cancel = True
                return
            self._active_nav_id = getattr(args, "NavigationId", None)
            self._downloaded = False

        def on_nav_completed(_sender: Any, args: Any) -> None:
            if gen != self._generation or not self._first_nav_pending or self._downloaded:
                return
            nav_id = getattr(args, "NavigationId", None)
            if self._active_nav_id is not None and nav_id is not None and nav_id != self._active_nav_id:
                return
            is_success = bool(getattr(args, "IsSuccess", False))
            http_status = int(getattr(args, "HttpStatusCode", 0) or 0)
            web_error = str(getattr(args, "WebErrorStatus", "") or "")
            if not is_success and web_error == "OperationCanceled":
                return
            self._first_nav_pending = False
            if not is_success or http_status >= 400:
                self._first_nav_failed = True
                detail = f"HTTP {http_status}" if http_status >= 400 else (web_error or "NavigationFailed")
                self._notify_first_load_failed("web_navigation_failed", detail)
            else:
                self._first_nav_succeeded = True

        def on_frame_starting(_sender: Any, args: Any) -> None:
            if gen != self._generation:
                args.Cancel = True
                return
            frame_url = str(getattr(args, "Uri", "") or "")
            if not web_popup.frame_allowed(frame_url, is_allowed_web_url):
                args.Cancel = True
                web_popup.log_blocked_frame(frame_url)

        def on_new_window(sender: Any, args: Any) -> None:
            if gen != self._generation:
                args.Handled = True
                return
            url = str(getattr(args, "Uri", "") or "").strip()
            if not is_allowed_web_url(url):
                args.Handled = True
                return
            web_popup.handle_new_window(sender, args, url, is_allowed_web_url, self._report)

        def on_download_starting(_sender: Any, args: Any) -> None:
            if gen != self._generation:
                args.Cancel = True
                args.Handled = True
                return
            url = web_popup.download_uri(args)
            if web_popup.download_allowed(url, is_allowed_web_url):
                self._downloaded = True
                return
            args.Cancel = True
            args.Handled = True

        def on_init_completed(_sender: Any, args: Any) -> None:
            if gen != self._generation:
                return
            if not getattr(args, "IsSuccess", False):
                self._init_nav_pending = False
                self._first_nav_pending = False
                self._first_nav_failed = True
                detail = getattr(args, "InitializationException", "WebView2 init failed")
                self._notify_first_load_failed("web_init_failed", detail)
                return
            core = getattr(wv, "CoreWebView2", None)
            if core is None:
                return
            self._subscribe(core, "FrameNavigationStarting", on_frame_starting)
            self._subscribe(core, "NewWindowRequested", on_new_window)
            self._subscribe(core, "DownloadStarting", on_download_starting)
            if self._using_shared_env and self._init_nav_pending and self._target_url:
                self._init_nav_pending = False
                try:
                    self._navigate_to(self._target_url)
                except Exception as exc:
                    self._first_nav_pending = False
                    self._first_nav_failed = True
                    self._notify_first_load_failed("web_init_failed", exc)

        self._subscribe(wv, "CoreWebView2InitializationCompleted", on_init_completed)
        self._subscribe(wv, "NavigationStarting", on_nav_starting)
        self._subscribe(wv, "NavigationCompleted", on_nav_completed)

    def _navigate_to(self, url: str) -> None:
        self._target_url = url
        self._first_nav_pending = True
        self._first_nav_failed = False
        self._first_nav_succeeded = False
        self._active_nav_id = None
        self._downloaded = False
        self._using_shared_env = False
        self._init_nav_pending = False
        core = getattr(self._webview, "CoreWebView2", None)
        if core is not None and hasattr(core, "Navigate"):
            core.Navigate(url)
        else:
            self._webview.Source = web_workspace_layout.System.Uri(url)

    def _apply_bounds(self, bounds: tuple[int, int, int, int], *, bring_to_front: bool) -> None:
        nx, ny, nw, nh = bounds
        self._container.Location = web_workspace_layout.Drawing.Point(nx, ny)
        self._container.Size = web_workspace_layout.Drawing.Size(nw, nh)
        if bring_to_front:
            self._container.BringToFront()

    def show(
        self,
        form: Any,
        bounds: tuple[int, int, int, int],
        url: str,
        *,
        bring_to_front: bool = True,
        environment: Any = None,
        in_private_mode: bool = False,
    ) -> tuple[bool, str]:
        if form is None or not web_workspace_layout.WINFORMS_AVAILABLE:
            self._last_error = "WinForms unavailable"
            return False, "web_init_failed"
        if not is_allowed_web_url(url):
            self._last_error = "unsafe_url"
            return False, "unsafe_url"
        created_now = not self.created
        if created_now:
            self._generation += 1
            gen = self._generation
            container = None
            wv = None
            try:
                container = web_workspace_layout.WinForms.Panel()
                wv = main_view_host.base_webview2_class(web_workspace_layout.ec)()
                wv.AllowExternalDrop = True
                use_shared_env = environment is not None and hasattr(wv, "EnsureCoreWebView2Async")
                if not use_shared_env:
                    props = web_workspace_layout.ec.CoreWebView2CreationProperties()
                    profile_path = str(web_workspace_layout.shared_profile_dir(self._data_dir))
                    os.makedirs(profile_path, exist_ok=True)
                    props.UserDataFolder = profile_path
                    props.IsInPrivateModeEnabled = bool(in_private_mode)
                    wv.CreationProperties = props
                wv.Dock = web_workspace_layout.WinForms.DockStyle.Fill
                container.Controls.Add(wv)
                form.Controls.Add(container)
                self._form = form
                self._container = container
                self._webview = wv
                self._using_shared_env = use_shared_env
                self._last_error = ""
                self._hook_events(wv, gen)
                self._apply_bounds(bounds, bring_to_front=bring_to_front)
                container.Enabled = True
                container.Visible = True
                wv.Visible = True
                self._visible = True
                if bring_to_front and hasattr(wv, "Focus"):
                    try:
                        wv.Focus()
                    except Exception:
                        pass
                if use_shared_env:
                    self._target_url = url
                    self._init_nav_pending = True
                    self._first_nav_pending = True
                    self._first_nav_failed = False
                    self._first_nav_succeeded = False
                    self._active_nav_id = None
                    self._downloaded = False
                    web_workspace_layout.ensure_core_webview(wv, environment, in_private_mode)
                else:
                    self._navigate_to(url)
                return True, ""
            except Exception as exc:
                self._last_error = str(exc)
                self._report(f"web_init_failed: {exc}")
                self.dispose()
                return False, "web_init_failed"

        try:
            self._apply_bounds(bounds, bring_to_front=bring_to_front)
            self._container.Enabled = True
            self._container.Visible = True
            self._webview.Visible = True
            self._visible = True
            if bring_to_front and hasattr(self._webview, "Focus"):
                try:
                    self._webview.Focus()
                except Exception:
                    pass
            if url != self._target_url:
                if self._using_shared_env and self._init_nav_pending:
                    self._target_url = url
                else:
                    self._navigate_to(url)
            return True, ""
        except Exception as exc:
            self._last_error = str(exc)
            self._report(f"web_init_failed: {exc}")
            self.dispose()
            return False, "web_init_failed"

    def update_bounds(self, bounds: tuple[int, int, int, int], *, bring_to_front: bool = True) -> bool:
        if not self.created:
            return False
        self._apply_bounds(bounds, bring_to_front=bring_to_front)
        return True

    def hide(self) -> None:
        self._visible = False
        web_workspace_layout.hide_webview_container(self._container, self._webview)

    def dispose(self) -> None:
        self._generation += 1
        self._unsubscribe_all()
        self._visible = False
        self._target_url = ""
        self._first_nav_pending = False
        self._active_nav_id = None
        self._downloaded = False
        self._using_shared_env = False
        self._init_nav_pending = False
        form, container, wv = self._form, self._container, self._webview
        self._form = self._container = self._webview = None
        web_workspace_layout.dispose_webview_container(form, container, wv)
