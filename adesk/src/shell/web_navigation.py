from __future__ import annotations

from ..texts import server_text
import logging
import threading
import json
import re
from urllib.parse import unquote, urlsplit

from . import external_open, web_popup, web_workspace_layout
from .artifact_preview import local_view_kind, resolve_target
from .web_workspace_state import WebWorkspaceState

logger = logging.getLogger(__name__)


def _file_url_path(parsed):
    path = parsed.path
    return path[1:] if re.match(r"^/[A-Za-z](?::|%3[Aa])", path) else path


def _local_file_path(parsed, *, decode=True, lower_scheme=True):
    scheme = parsed.scheme.lower() if lower_scheme else parsed.scheme
    if scheme != "file" or parsed.netloc:
        return None
    path = _file_url_path(parsed)
    return unquote(path) if decode else path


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


class WebNavigation:
    def __init__(self, workspace, project_root=None):
        self.workspace = workspace
        self.project_root = project_root or (lambda: None)
        self.root = self.project_root()
        self.urls = dict(workspace._urls)
        self.state = WebWorkspaceState(workspace._data_dir)
        self.urls["chatgpt"] = self.restore_url()
        self.lock = threading.RLock()
        self.generation = 0
        self.host_file_navigation = False

    def restore_url(self):
        return self.state.last_url or self.workspace._urls["chatgpt"]

    def sync_project(self):
        root = self.project_root()
        with self.lock:
            if root == self.root:
                return False
            self.root = root
            self.generation += 1
            self.urls["chatgpt"] = self.restore_url()
            generation = self.generation
        self._dispatch(lambda: self._clear_local() if generation == self.generation else None)
        return True

    def _clear_local(self):
        entry = self.workspace._native_panels.get("chatgpt", {})
        wv = entry.get("webview")
        if wv is not None:
            core = getattr(wv, "CoreWebView2", None)
            if core is not None:
                core.Stop()
            container = entry["container"]
            container.Controls.Remove(wv)
            wv.Dispose()
            container.Dispose()
            self.workspace._native_panels.pop("chatgpt", None)
        with self.workspace._lock:
            self.workspace._panel_states["chatgpt"].update(
                ready=False, url=self.urls["chatgpt"], error=None,
                can_go_back=False, can_go_forward=False, loading=False)
        self.workspace._emit_state()

    def allowed(self, url):
        if not isinstance(url, str):
            return False
        try:
            parsed = urlsplit(url)
            if parsed.scheme.lower() in ("http", "https"):
                return web_workspace_layout.validate_web_url(url)[0]
            return self._local_file_kind(parsed) is not None
        except (OSError, ValueError):
            return False

    def _local_file_kind(self, parsed):
        path = _local_file_path(parsed)
        return None if path is None else local_view_kind(path, self.project_root())

    def _dispatch(self, action):
        ws = self.workspace
        native = getattr(ws._window, "native", None)
        if ws._closed or not ws._supported or native is None:
            return {"ok": False, "error": ws._error or server_text(None, "web_not_ready")}
        try:
            web_workspace_layout.run_on_ui_thread(native, action)
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "error": server_text(None, "web_navigation_failed", detail=exc)}

    def command(self, payload):
        if not isinstance(payload, dict):
            raise ValueError(server_text(None, "web_navigation_request_invalid"))
        self.sync_project()
        action = payload.get("action", "navigate")
        if action not in ("navigate", "back", "forward", "reload", "release"):
            raise ValueError(server_text(None, "web_navigation_action_invalid"))
        if payload.get("project_root") != self.project_root():
            raise ValueError(server_text(None, "project_changed_reopen"))
        target = None
        if action == "navigate":
            target = resolve_target(payload.get("target"), self.project_root())
            if target["kind"] in ("file", "plan") or not target.get("url"):
                raise ValueError(server_text(None, "web_preview_missing"))
        if action == "release":
            with self.lock:
                self.generation += 1
                self.urls["chatgpt"] = self.restore_url()
        generation = self.generation

        def apply():
            if generation != self.generation or self.root != self.project_root():
                return
            ws = self.workspace
            entry = ws._native_panels.get("chatgpt")
            wv = entry.get("webview") if entry else None
            core = getattr(wv, "CoreWebView2", None)
            set_host_file = False
            try:
                if action == "release":
                    self._clear_local()
                elif action == "navigate":
                    url = target["url"]
                    if not self.allowed(url):
                        raise ValueError(server_text(None, "web_url_outside_project"))
                    self.urls["chatgpt"] = url
                    is_file = urlsplit(url).scheme.lower() == "file"
                    if core is not None:
                        self.host_file_navigation = is_file
                        set_host_file = is_file
                        core.Navigate(url)
                    elif wv is not None:
                        if entry.get("environment") is not None:
                            entry["pending_url"] = url
                        else:
                            from .web_workspace_layout import System
                            self.host_file_navigation = is_file
                            set_host_file = is_file
                            wv.Source = System.Uri(url)
                    with ws._lock:
                        ws._panel_states["chatgpt"].update(url=url, ready=False, loading=True, error=None, media_error=False, policy_rejected=False)
                    ws._emit_state()
                elif core is not None:
                    if action == "back" and core.CanGoBack:
                        core.GoBack()
                    elif action == "forward" and core.CanGoForward:
                        core.GoForward()
                    elif action == "reload":
                        core.Reload()
            except Exception as exc:
                if set_host_file:
                    self.host_file_navigation = False
                with ws._lock:
                    ws._panel_states["chatgpt"].update(error=server_text(None, "web_navigation_failed", detail=exc), loading=False)
                ws._emit_state()

        result = self._dispatch(apply)
        return dict(result, target=target) if target else result

    def hook(self, wv, service):
        ws = self.workspace
        active_navigation = [None]
        downloaded = [False]
        generation = self.generation

        def live():
            return (not ws._closed and ws._native_panels.get(service, {}).get("webview") is wv
                    and (service != "chatgpt" or (generation == self.generation and self.root == self.project_root())))

        def publish(**values):
            if not live():
                return
            with ws._lock:
                ws._panel_states[service].update(values)
            ws._emit_state()

        def source(sender=None, args=None):
            if not live():
                return
            core = getattr(wv, "CoreWebView2", None)
            if core is None:
                return
            url = str(core.Source)
            if not self.allowed(url):
                return
            if len(url) <= external_open.MAX_URL_CHARS:
                self.urls[service] = url
            if (service == "chatgpt" and ws._panel_states[service].get("ready")
                    and not ws._panel_states[service].get("loading")):
                self.state.remember(url)
            publish(url=url, can_go_back=bool(core.CanGoBack), can_go_forward=bool(core.CanGoForward))

        def open_text_document(url):
            if service != "chatgpt" or not callable(ws._emit):
                return False
            try:
                path = _local_file_path(urlsplit(url), decode=False, lower_scheme=False)
                if path is None:
                    return False
                target = resolve_target(path, self.project_root())
            except (OSError, ValueError):
                return False
            if target["kind"] != "text" or target["status"] != "ready":
                return False
            ws._emit({"type": "WEB_OPEN_REQUEST", "url": path})
            return True

        def reveal_local_file(url):
            if _shows_web_page(wv):
                return False
            try:
                path = _local_file_path(urlsplit(url))
                if path is None:
                    return False
                external_open.reveal_path(path, self.project_root())
            except (OSError, ValueError, RuntimeError):
                return False
            return True

        def starting(sender, args):
            if not live():
                args.Cancel = True
                return
            if str(args.Uri).lower().startswith("file:"):
                requested, self.host_file_navigation = self.host_file_navigation, False
                if (not requested and _shows_web_page(wv)
                        and "BackOrForward" not in str(getattr(args, "NavigationKind", ""))):
                    args.Cancel = True
                    return
            if not self.allowed(str(args.Uri)):
                args.Cancel = True
                if not open_text_document(str(args.Uri)) and not reveal_local_file(str(args.Uri)):
                    publish(error=server_text(None, "web_navigation_blocked"), loading=False, policy_rejected=True)
                return
            active_navigation[0] = getattr(args, "NavigationId", None)
            downloaded[0] = False
            publish(ready=False, loading=True, error=None, media_error=False, policy_rejected=False)

        def frame_starting(sender, args):
            if not live():
                args.Cancel = True
                return
            if not web_popup.frame_allowed(str(args.Uri), self.allowed):
                args.Cancel = True
                web_popup.log_blocked_frame(args.Uri)
                publish(error=server_text(None, "web_frame_blocked"), policy_rejected=True)

        def done(sender, args):
            if not live() or getattr(args, "NavigationId", None) != active_navigation[0] or downloaded[0]:
                return
            source()
            status = str(getattr(args, "WebErrorStatus", "Failed"))
            if (not args.IsSuccess and status == "ConnectionAborted"
                    and self._local_file_kind(urlsplit(str(wv.CoreWebView2.Source))) in ("audio", "video")):
                return
            if args.IsSuccess and service == "chatgpt":
                self.state.remember(str(wv.CoreWebView2.Source))
            publish(ready=bool(args.IsSuccess), loading=False,
                    error=None if args.IsSuccess else server_text(None, "web_load_failed", status=status))

        def new_window(sender, args):
            if not live():
                args.Handled = True
                return
            url = str(args.Uri) or "about:blank"
            page_window = web_popup.page_window_allowed(url, _shows_web_page(wv), self.allowed)
            if not page_window and not self.allowed(url):
                args.Handled = True
                if not open_text_document(url) and not reveal_local_file(url):
                    publish(error=server_text(None, "web_new_window_blocked"))
                return
            parsed = urlsplit(url)
            if parsed.scheme.lower() == "file":
                args.Handled = True
                if service == "chatgpt":
                    self.host_file_navigation = True
                    wv.CoreWebView2.Navigate(url)
                elif callable(ws._emit):
                    ws._emit({"type": "WEB_OPEN_REQUEST", "url": _file_url_path(parsed)})
                return
            popup_error = [None]

            def report_popup(message):
                popup_error[0] = message
                publish(error=message)

            def popup_closed():
                with ws._lock:
                    current = ws._panel_states[service].get("error")
                if popup_error[0] is not None and current == popup_error[0]:
                    publish(error=None)

            if page_window:
                web_popup.open_requested_popup(
                    sender,
                    args,
                    self.allowed,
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
                self.allowed,
                lambda message: publish(error=message),
                on_error=report_popup,
                on_closed=popup_closed,
            )

        def download(sender, args):
            url = web_popup.download_uri(args)
            downloaded[0] = True
            if web_popup.download_allowed(url, self.allowed):
                publish(ready=True, loading=False)
                return
            args.Cancel = True
            args.Handled = True
            if reveal_local_file(url):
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
            if not live() or not self.allowed(str(args.Source)) or not str(args.Source).startswith("file:"):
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
                core.AddScriptToExecuteOnDocumentCreatedAsync("""(() => {
  if (location.protocol !== 'file:' || !/\\.(mp4|webm|mp3|wav|ogg|m4a|flac|opus)$/i.test(location.pathname)) return;
  let attempts = 0, sent = '';
  const timer = setInterval(() => {
    const media = document.querySelector('video,audio');
    const status = media && media.readyState >= 2 ? 'ready' : media && media.error ? 'error' : ++attempts >= 10 ? 'error' : '';
    if (status && status !== sent) { sent = status; chrome.webview.postMessage({artifactMedia: status}); }
    if (status === 'ready' || attempts >= 10) clearInterval(timer);
  }, 500);
})();""")

        wv.CoreWebView2InitializationCompleted += initialized
        if hasattr(wv, "NavigationStarting"):
            wv.NavigationStarting += starting
        wv.NavigationCompleted += done
