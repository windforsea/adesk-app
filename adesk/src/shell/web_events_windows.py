from __future__ import annotations

import json
import logging
from urllib.parse import urlsplit

from ..texts import server_text
from . import external_open, web_popup, web_workspace_layout

logger = logging.getLogger(__name__)

_MEDIA_SCRIPT = """(() => {
  if (location.protocol !== 'file:' || !/\\.(mp4|webm|mp3|wav|ogg|m4a|flac|opus)$/i.test(location.pathname)) return;
  let attempts = 0, sent = '';
  const timer = setInterval(() => {
    const media = document.querySelector('video,audio');
    const status = media && media.readyState >= 2 ? 'ready' : media && media.error ? 'error' : ++attempts >= 10 ? 'error' : '';
    if (status && status !== sent) { sent = status; chrome.webview.postMessage({artifactMedia: status}); }
    if (status === 'ready' || attempts >= 10) clearInterval(timer);
  }, 500);
})();"""


def _shows_web_page(wv):
    try:
        return urlsplit(str(wv.CoreWebView2.Source)).scheme.lower() in ("http", "https")
    except (AttributeError, ValueError):
        return False


def _lift_notification_blocks(core):
    kinds, states = web_workspace_layout.PermissionKind, web_workspace_layout.PermissionState
    if kinds is None or states is None:
        return
    task = core.Profile.GetNonDefaultPermissionSettingsAsync()

    def lift():
        try:
            for setting in task.Result:
                if setting.PermissionKind == kinds.Notifications and setting.PermissionState == states.Deny:
                    core.Profile.SetPermissionStateAsync(kinds.Notifications, setting.PermissionOrigin, states.Default)
        except Exception as exc:
            logger.warning("Failed to lift web notification blocks: %s", exc)

    web_workspace_layout.on_task_done(task, lift)


def hook(navigation, wv, service):
    ws = navigation.workspace
    active_navigation = [None]
    downloaded = [False]
    aborted = [None]
    generation = navigation.generation

    def live():
        return (not ws._closed and ws._native_panels.get(service, {}).get("webview") is wv
                and (service != "chatgpt" or (generation == navigation.generation
                                              and navigation.root == navigation.project_root())))

    def publish(**values):
        if not live():
            return
        with ws._lock:
            ws._panel_states[service].update(values)
        ws._emit_state()

    def clear_error(message):
        with ws._lock:
            current = ws._panel_states[service].get("error")
        if message is not None and current == message:
            publish(error=None)

    def source(sender=None, args=None):
        if not live():
            return
        core = getattr(wv, "CoreWebView2", None)
        if core is None:
            return
        url = str(core.Source)
        if not navigation.record_address(service, url):
            return
        publish(url=url, can_go_back=bool(core.CanGoBack), can_go_forward=bool(core.CanGoForward))

    def starting(sender, args):
        if not live():
            args.Cancel = True
            return
        url = str(args.Uri)
        verdict = navigation.check_navigation(
            url, _shows_web_page(wv), "BackOrForward" in str(getattr(args, "NavigationKind", "")))
        if verdict != "allow":
            args.Cancel = True
            if verdict == "blocked" and not navigation.open_elsewhere(url, service, _shows_web_page(wv)):
                publish(error=server_text(None, "web_navigation_blocked"), loading=False, policy_rejected=True)
            return
        active_navigation[0] = getattr(args, "NavigationId", None)
        downloaded[0] = False
        aborted[0] = None
        publish(ready=False, loading=True, error=None, media_error=False, policy_rejected=False)

    def frame_starting(sender, args):
        if not live():
            args.Cancel = True
            return
        if not web_popup.frame_allowed(str(args.Uri), navigation.allowed):
            args.Cancel = True
            web_popup.log_blocked_frame(args.Uri)
            publish(error=server_text(None, "web_frame_blocked"), policy_rejected=True)

    def done(sender, args):
        if not live() or getattr(args, "NavigationId", None) != active_navigation[0] or downloaded[0]:
            return
        source()
        status = str(getattr(args, "WebErrorStatus", "Failed"))
        if (not args.IsSuccess and status == "ConnectionAborted"
                and navigation.is_local_media(str(wv.CoreWebView2.Source))):
            return
        if args.IsSuccess and service == "chatgpt":
            navigation.state.remember(str(wv.CoreWebView2.Source))
        error = None if args.IsSuccess else server_text(None, "web_load_failed", status=status)
        aborted[0] = error if status == "ConnectionAborted" else None
        publish(ready=bool(args.IsSuccess), loading=False, error=error)

    def new_window(sender, args):
        if not live():
            args.Handled = True
            return
        url = str(args.Uri) or "about:blank"
        verdict = navigation.check_new_window(url, _shows_web_page(wv))
        if verdict == "blocked":
            args.Handled = True
            if not navigation.open_elsewhere(url, service, _shows_web_page(wv)):
                publish(error=server_text(None, "web_new_window_blocked"))
            return
        if verdict == "file":
            args.Handled = True
            if service == "chatgpt":
                navigation.host_file_navigation = True
                wv.CoreWebView2.Navigate(url)
            else:
                navigation.request_viewer(url)
            return
        popup_error = [None]

        def report_popup(message):
            popup_error[0] = message
            publish(error=message)

        def popup_closed():
            clear_error(popup_error[0])

        if verdict == "page":
            web_popup.open_requested_popup(
                sender,
                args,
                navigation.allowed,
                lambda message: publish(error=message),
                on_error=report_popup,
                on_closed=popup_closed,
                first_url=url,
            )
            return
        web_popup.handle_new_window(
            sender,
            args,
            url,
            navigation.allowed,
            lambda message: publish(error=message),
            on_error=report_popup,
            on_closed=popup_closed,
        )

    def download(sender, args):
        url = web_popup.download_uri(args)
        downloaded[0] = True
        if web_popup.download_allowed(url, navigation.allowed):
            clear_error(aborted[0])
            publish(ready=True, loading=False)
            return
        args.Cancel = True
        args.Handled = True
        if navigation.reveal_local_file(url, _shows_web_page(wv)):
            clear_error(aborted[0])
            publish(ready=True, loading=False)
            return
        publish(ready=False, loading=False, error=server_text(None, "web_download_blocked"))

    def notification(sender, args):
        if not live():
            return
        with ws._lock:
            visible = ws._panel_states[service].get("visible")
        if not visible:
            publish(notice=True)

        notice = args.Notification

        def clicked():
            try:
                notice.ReportClicked()
            except Exception as exc:
                logger.warning("Failed to report web notification click: %s", exc)
            ws.open_notification_panel(service)

        if ws.show_notification(notice.Title, notice.Body, clicked):
            args.Handled = True
            try:
                notice.ReportShown()
            except Exception as exc:
                logger.warning("Failed to report shown web notification: %s", exc)

    def permission(sender, args):
        kinds, states = web_workspace_layout.PermissionKind, web_workspace_layout.PermissionState
        if not live() or kinds is None or states is None or args.PermissionKind != kinds.Notifications:
            return
        try:
            scheme = urlsplit(str(args.Uri)).scheme.lower()
        except ValueError:
            return
        if scheme in ("http", "https"):
            args.State = states.Allow

    def media_message(sender, args):
        if not live() or not navigation.allowed(str(args.Source)) or not str(args.Source).startswith("file:"):
            return
        try:
            value = json.loads(str(args.WebMessageAsJson))
        except (ValueError, TypeError):
            return
        if not isinstance(value, dict) or value.get("artifactMedia") not in ("ready", "error"):
            return
        if str(args.Source) != str(wv.CoreWebView2.Source):
            return
        failed = value["artifactMedia"] == "error"
        publish(ready=not failed, loading=False, media_error=failed,
                error=server_text(None, "web_media_failed") if failed else None)

    def initialized(sender, args):
        if not live():
            return
        if not getattr(args, "IsSuccess", False):
            publish(error=str(getattr(args, "InitializationException", server_text(None, "web_init_failed"))), loading=False)
            return
        core = wv.CoreWebView2
        core.SourceChanged += source
        core.HistoryChanged += source
        core.NewWindowRequested += new_window
        core.DownloadStarting += download
        core.FrameNavigationStarting += frame_starting
        try:
            core.NotificationReceived += notification
            core.PermissionRequested += permission
            _lift_notification_blocks(core)
        except Exception as exc:
            logger.warning("Web notifications unavailable: %s", exc)
        if hasattr(core, "WebMessageReceived"):
            core.WebMessageReceived += media_message
            core.AddScriptToExecuteOnDocumentCreatedAsync(_MEDIA_SCRIPT)

    wv.CoreWebView2InitializationCompleted += initialized
    if hasattr(wv, "NavigationStarting"):
        wv.NavigationStarting += starting
    wv.NavigationCompleted += done
