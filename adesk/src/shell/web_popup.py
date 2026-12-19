from __future__ import annotations

import logging
import threading
from urllib.parse import urlsplit

from ..texts import server_text
from . import external_open, main_view_host, web_workspace_layout

logger = logging.getLogger(__name__)

DEFAULT_POPUP_WIDTH = 520
DEFAULT_POPUP_HEIGHT = 640
MIN_POPUP_SIZE = 240
MAX_POPUP_WIDTH = 1600
MAX_POPUP_HEIGHT = 1200

_lock = threading.Lock()
_open_popups = []


def is_popup_window(args) -> bool:
    wf = getattr(args, "WindowFeatures", None)
    if wf is None:
        return False
    return (
        bool(getattr(wf, "HasSize", False))
        or bool(getattr(wf, "HasPosition", False))
        or not bool(getattr(wf, "ShouldDisplayToolbar", True))
    )


def popup_size(args) -> tuple[int, int]:
    wf = getattr(args, "WindowFeatures", None)
    if wf is not None and bool(getattr(wf, "HasSize", False)):
        try:
            width = int(getattr(wf, "Width", 0))
            height = int(getattr(wf, "Height", 0))
            if width > 0 and height > 0:
                return (
                    max(MIN_POPUP_SIZE, min(width, MAX_POPUP_WIDTH)),
                    max(MIN_POPUP_SIZE, min(height, MAX_POPUP_HEIGHT)),
                )
        except (TypeError, ValueError):
            pass
    return DEFAULT_POPUP_WIDTH, DEFAULT_POPUP_HEIGHT


def _popup_allowed(url, allowed) -> bool:
    if not isinstance(url, str):
        return False
    try:
        if urlsplit(url).scheme.lower() not in ("http", "https"):
            return False
    except ValueError:
        return False
    return bool(allowed(url))


def frame_allowed(url, allowed) -> bool:
    if not isinstance(url, str):
        return False
    try:
        parsed = urlsplit(url)
        scheme = parsed.scheme.lower()
        if scheme == "about":
            return parsed.path.lower() in ("blank", "srcdoc")
        if scheme in ("blob", "data"):
            return True
        if scheme in ("http", "https"):
            return bool(parsed.hostname)
    except ValueError:
        return False
    return bool(allowed(url))


def download_uri(args) -> str:
    return str(getattr(getattr(args, "DownloadOperation", None), "Uri", "") or "")


def download_allowed(url, allowed) -> bool:
    try:
        scheme = urlsplit(url).scheme.lower()
    except (TypeError, ValueError, AttributeError):
        return False
    return scheme in ("blob", "data") or (scheme in ("http", "https") and bool(allowed(url)))


def log_blocked_frame(url) -> None:
    try:
        parsed = urlsplit(str(url))
        logger.warning("Blocked web frame: scheme=%s host=%s", parsed.scheme or "-", parsed.hostname or "-")
    except ValueError:
        logger.warning("Blocked web frame: unparsable address")


def _report(report, message) -> None:
    if callable(report):
        report(message)


def open_requested_popup(
    sender,
    args,
    allowed,
    report=None,
    *,
    on_error=None,
    on_closed=None,
    failed_key="web_popup_open_failed",
    report_not_opened=True,
) -> None:
    options = {"on_error": report if on_error is None else on_error}
    if on_closed is not None:
        options["on_closed"] = on_closed
    try:
        opened = open_popup(sender, args, allowed, **options)
    except Exception as exc:
        args.Handled = True
        _report(report, server_text(None, failed_key, detail=exc))
        return
    if not opened:
        args.Handled = True
        if report_not_opened:
            _report(report, server_text(None, failed_key, detail=server_text(None, "web_not_ready")))


def handle_new_window(sender, args, url, allowed, report=None, *, on_error=None, on_closed=None) -> None:
    if is_popup_window(args):
        open_requested_popup(sender, args, allowed, report, on_error=on_error, on_closed=on_closed)
        return
    args.Handled = True
    try:
        external_open.open_url(url)
    except Exception as exc:
        _report(report, str(exc))


def _initial_title(url: str) -> str:
    try:
        host = urlsplit(url).hostname
        if host:
            return host
    except ValueError:
        pass
    return "ADesk"


def _remove_popup(form) -> None:
    with _lock:
        if form in _open_popups:
            _open_popups.remove(form)


def _close_form(form) -> None:
    try:
        if not getattr(form, "IsDisposed", False):
            form.Close()
    except Exception:
        pass


def _attach_popup_handlers(popup_form, popup_wv, pcore, allowed, on_error) -> None:
    def on_title_changed(ts, ta):
        try:
            title = str(getattr(pcore, "DocumentTitle", "") or "").strip()
            if title and not getattr(popup_form, "IsDisposed", False):
                popup_form.Text = title
        except Exception:
            pass

    def on_close_requested(cs, ca):
        _close_form(popup_form)

    def on_navigation_starting(ns, nargs):
        url = str(getattr(nargs, "Uri", ""))
        if not _popup_allowed(url, allowed):
            nargs.Cancel = True
            if callable(on_error) and not url.lower().startswith("file:"):
                on_error(server_text(None, "web_navigation_blocked"))

    def on_frame_starting(fs, fargs):
        frame_url = str(getattr(fargs, "Uri", ""))
        if not frame_allowed(frame_url, lambda u: _popup_allowed(u, allowed)):
            fargs.Cancel = True
            log_blocked_frame(frame_url)
            if callable(on_error):
                on_error(server_text(None, "web_frame_blocked"))

    def on_download_starting(ds, dargs):
        if download_allowed(download_uri(dargs), allowed):
            return
        dargs.Cancel = True
        dargs.Handled = True
        if callable(on_error):
            on_error(server_text(None, "web_download_blocked"))

    def on_nested_new_window(ws, wargs):
        nested_url = str(getattr(wargs, "Uri", ""))
        if not _popup_allowed(nested_url, allowed):
            wargs.Handled = True
            _report(on_error, server_text(None, "web_new_window_blocked"))
            return
        handle_new_window(ws, wargs, nested_url, allowed, on_error)

    if hasattr(pcore, "DocumentTitleChanged"):
        pcore.DocumentTitleChanged += on_title_changed
    if hasattr(pcore, "WindowCloseRequested"):
        pcore.WindowCloseRequested += on_close_requested
    if hasattr(pcore, "DownloadStarting"):
        pcore.DownloadStarting += on_download_starting
    if hasattr(pcore, "FrameNavigationStarting"):
        pcore.FrameNavigationStarting += on_frame_starting
    if hasattr(pcore, "NewWindowRequested"):
        pcore.NewWindowRequested += on_nested_new_window
    if hasattr(popup_wv, "NavigationStarting"):
        popup_wv.NavigationStarting += on_navigation_starting


def open_popup(sender, args, allowed, on_error=None, on_closed=None) -> bool:
    if not web_workspace_layout.WINFORMS_AVAILABLE:
        return False
    environment = getattr(sender, "Environment", None)
    if environment is None or not hasattr(args, "GetDeferral"):
        return False

    deferral = args.GetDeferral()
    completed = [False]

    def finish_deferral() -> None:
        if completed[0]:
            return
        completed[0] = True
        try:
            deferral.Complete()
        except Exception:
            pass

    popup_form = None
    popup_wv = None
    try:
        width, height = popup_size(args)
        popup_form = web_workspace_layout.WinForms.Form()
        popup_form.Text = _initial_title(str(getattr(args, "Uri", "")))
        popup_form.ClientSize = web_workspace_layout.Drawing.Size(width, height)

        popup_wv = main_view_host.base_webview2_class(web_workspace_layout.ec)()
        popup_wv.AllowExternalDrop = True
        popup_wv.Dock = web_workspace_layout.WinForms.DockStyle.Fill
        popup_form.Controls.Add(popup_wv)

        with _lock:
            _open_popups.append(popup_form)

        def on_form_closed(fs, fa):
            _remove_popup(popup_form)
            try:
                popup_wv.Dispose()
            except Exception:
                pass
            if callable(on_closed):
                try:
                    on_closed()
                except Exception:
                    pass

        if hasattr(popup_form, "FormClosed"):
            popup_form.FormClosed += on_form_closed

        def on_popup_init(psender, pargs):
            try:
                if getattr(popup_form, "IsDisposed", False) or getattr(popup_wv, "IsDisposed", False):
                    args.Handled = True
                    return
                if getattr(pargs, "IsSuccess", False):
                    pcore = popup_wv.CoreWebView2
                    args.NewWindow = pcore
                    args.Handled = True
                    _attach_popup_handlers(popup_form, popup_wv, pcore, allowed, on_error)
                else:
                    args.Handled = True
                    detail = getattr(pargs, "InitializationException", server_text(None, "web_init_failed"))
                    _remove_popup(popup_form)
                    _close_form(popup_form)
                    if callable(on_error):
                        on_error(server_text(None, "web_popup_open_failed", detail=detail))
            except Exception as exc:
                args.Handled = True
                _remove_popup(popup_form)
                _close_form(popup_form)
                if callable(on_error):
                    on_error(server_text(None, "web_popup_open_failed", detail=exc))
            finally:
                finish_deferral()

        popup_wv.CoreWebView2InitializationCompleted += on_popup_init
        popup_form.Show()
        web_workspace_layout.ensure_core_webview(
            popup_wv,
            environment,
            getattr(getattr(sender, "Profile", None), "IsInPrivateModeEnabled", False),
        )
        return True
    except Exception:
        if popup_form is not None:
            _remove_popup(popup_form)
            _close_form(popup_form)
        if popup_wv is not None and not getattr(popup_wv, "IsDisposed", False):
            try:
                popup_wv.Dispose()
            except Exception:
                pass
        if popup_form is not None and not getattr(popup_form, "IsDisposed", False):
            try:
                popup_form.Dispose()
            except Exception:
                pass
        args.Handled = True
        finish_deferral()
        raise


def close_all_popups() -> None:
    with _lock:
        forms = list(_open_popups)
        _open_popups.clear()
    for form in forms:
        _close_form(form)
        try:
            if not getattr(form, "IsDisposed", False):
                form.Dispose()
        except Exception:
            pass
