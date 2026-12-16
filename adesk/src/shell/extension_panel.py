from __future__ import annotations

import json
import logging
import math
import sys
from typing import Any, Callable, Iterable, Optional
from urllib.parse import urlsplit

from ..texts import server_text
from . import main_view_host, web_popup, web_toast, web_workspace_layout
from .app_resources import MAIN_VIEW_URL
from .extension_manifest import ExtensionSpec, read_extension_manifest
from .extension_source import is_extension_panel_supported

logger = logging.getLogger(__name__)


def _is_finite_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)


def validate_panel_bounds_payload(payload: Any) -> tuple[bool, Optional[str]]:
    if not isinstance(payload, dict):
        return False, "payload must be a dictionary"
    for key in payload.keys():
        if key not in ("viewport", "x", "y", "width", "height", "moving"):
            return False, f"unexpected payload property: {key}"
    if not isinstance(payload.get("moving", False), bool):
        return False, "moving must be a boolean"
    viewport = payload.get("viewport")
    if not isinstance(viewport, dict):
        return False, "viewport must be a dictionary"
    vw = viewport.get("width")
    vh = viewport.get("height")
    if not _is_finite_number(vw) or not _is_finite_number(vh) or vw <= 0 or vh <= 0:
        return False, "viewport width and height must be positive finite numbers"
    for coord in ("x", "y", "width", "height"):
        if not _is_finite_number(payload.get(coord)):
            return False, f"{coord} must be a finite number"
    x = float(payload["x"])
    y = float(payload["y"])
    w = float(payload["width"])
    h = float(payload["height"])
    if w <= 0 or h <= 0:
        return False, "width and height must be positive numbers"
    if x < 0 or y < 0 or (x + w) > (float(vw) + 1e-4) or (y + h) > (float(vh) + 1e-4):
        return False, "panel bounds exceed viewport"
    return True, None


def build_side_panel_url(extension_id: str, side_panel_path: str) -> str:
    clean_path = side_panel_path.strip().replace("\\", "/").lstrip("/")
    return f"chrome-extension://{extension_id}/{clean_path}"


def build_window_bridge_script(main_url: str = MAIN_VIEW_URL) -> str:
    prefix_json = json.dumps(main_url.lower())
    return (
        "(function(){"
        f"var prefix={prefix_json};"
        "if(typeof chrome==='undefined'||!chrome.windows"
        "||typeof chrome.windows.getCurrent!=='function'"
        "||typeof chrome.windows.getAll!=='function'){return;}"
        "if(chrome.windows.__adeskPatchedGetCurrent){return;}"
        "var origGetCurrent=chrome.windows.getCurrent.bind(chrome.windows);"
        "var origGetAll=chrome.windows.getAll.bind(chrome.windows);"
        "function findMainWindow(windows){"
        "if(!Array.isArray(windows)){return null;}"
        "for(var i=0;i<windows.length;i++){"
        "var w=windows[i];"
        "var tabs=w&&Array.isArray(w.tabs)?w.tabs:[];"
        "for(var j=0;j<tabs.length;j++){"
        "var t=tabs[j];"
        "var u=t&&(t.url||t.pendingUrl||'');"
        "if(typeof u==='string'&&u.toLowerCase().indexOf(prefix)===0){return w;}"
        "}"
        "}"
        "return null;"
        "}"
        "function patchedGetCurrent(queryInfo,callback){"
        "var hasQuery=typeof queryInfo==='object'&&queryInfo!==null;"
        "var cb=typeof queryInfo==='function'?queryInfo:(typeof callback==='function'?callback:null);"
        "var opts=hasQuery?queryInfo:undefined;"
        "if(cb){"
        "origGetAll({populate:true},function(windows){"
        "var match=findMainWindow(windows);"
        "if(match){cb(match);return;}"
        "if(opts!==undefined){origGetCurrent(opts,cb);}else{origGetCurrent(cb);}"
        "});"
        "return;"
        "}"
        "return new Promise(function(resolve,reject){"
        "origGetAll({populate:true},function(windows){"
        "var match=findMainWindow(windows);"
        "if(match){resolve(match);return;}"
        "try{"
        "var res=opts!==undefined?origGetCurrent(opts):origGetCurrent();"
        "if(res&&typeof res.then==='function'){res.then(resolve,reject);}else{resolve(res);}"
        "}catch(err){reject(err);}"
        "});"
        "});"
        "}"
        "chrome.windows.getCurrent=patchedGetCurrent;"
        "chrome.windows.__adeskPatchedGetCurrent=true;"
        "})();"
    )


def is_http_popup_url(url: Any) -> bool:
    if not isinstance(url, str):
        return False
    try:
        parsed = urlsplit(url.strip())
    except ValueError:
        return False
    return parsed.scheme.lower() in ("http", "https") and bool(parsed.hostname)


def handle_new_window_request(
    sender: Any,
    args: Any,
    window: Any,
    report_error: Optional[Callable[[str], None]] = None,
) -> str:
    uri = str(getattr(args, "Uri", "") or "").strip()
    if uri.lower() == "about:blank":
        args.Handled = True
        web_toast.activate_window(window)
        return "activate"
    if is_http_popup_url(uri):
        try:
            opened = web_popup.open_popup(sender, args, is_http_popup_url, on_error=report_error)
            if not opened:
                args.Handled = True
        except Exception as exc:
            args.Handled = True
            if callable(report_error):
                report_error(server_text(None, "extension_panel_popup_failed", detail=exc))
        return "popup"
    args.Handled = True
    return "blocked"


def _remove_other_extensions(extensions: Iterable[Any], keep_id: str) -> None:
    for ext in extensions:
        if str(getattr(ext, "Id", "") or "") != keep_id:
            try:
                ext.RemoveAsync()
            except Exception:
                pass


def find_matching_extension(extensions: Iterable[Any], spec: ExtensionSpec) -> Any:
    items = list(extensions)
    if spec.expected_id:
        for ext in items:
            if str(getattr(ext, "Id", "") or "").lower() == spec.expected_id.lower():
                return ext
    target_name = spec.name.strip().lower()
    if target_name:
        for ext in items:
            if str(getattr(ext, "Name", "") or "").strip().lower() == target_name:
                return ext
    return None


class ExtensionPanel:
    def __init__(
        self,
        *,
        enabled: bool,
        extension_dir: str,
        report_error: Optional[Callable[[str], None]] = None,
        main_url: str = MAIN_VIEW_URL,
        platform: Optional[str] = None,
    ) -> None:
        self._enabled = bool(enabled)
        self._extension_dir = str(extension_dir or "")
        self._report_error = report_error
        self._main_url = main_url
        self._platform = platform if platform is not None else sys.platform
        self._spec: Optional[ExtensionSpec] = None
        self._closed = False
        self._open = False
        self._form = None
        self._container = None
        self._webview = None

    def _report(self, message: str) -> None:
        logger.warning("Extension panel: %s", message)
        if callable(self._report_error):
            try:
                self._report_error(message)
            except Exception:
                pass

    def should_enable_extensions(self) -> bool:
        if not self._enabled or self._platform != "win32":
            return False
        try:
            self._spec = read_extension_manifest(self._extension_dir, require_panel=True, require_tabs=True)
        except ValueError as exc:
            self._spec = None
            self._report(str(exc))
            return False
        return True

    @property
    def active(self) -> bool:
        return self._spec is not None and not self._closed

    def get_state(self) -> dict[str, Any]:
        return {
            "supported": is_extension_panel_supported(self._platform),
            "enabled": bool(self._enabled),
            "active": bool(self.active),
            "attached": bool(self._container is not None and self._webview is not None and not self._closed),
            "open": bool(self._open),
        }

    @staticmethod
    def _invoke_ui(form: Any, fn: Callable[[], None]) -> bool:
        if form is None or not web_workspace_layout.WINFORMS_AVAILABLE:
            return False
        if getattr(form, "InvokeRequired", False) and hasattr(form, "BeginInvoke"):
            form.BeginInvoke(web_workspace_layout.System.Action(fn))
        else:
            fn()
        return True

    def _apply_bounds(self, payload: Any, *, show: bool, bring_to_front: bool) -> dict[str, Any]:
        if self._closed or not self.active or self._container is None or self._webview is None or self._form is None:
            return {"ok": False, "error": server_text(None, "extension_panel_not_attached")}
        valid, err = validate_panel_bounds_payload(payload)
        if not valid:
            return {"ok": False, "error": err}
        if not show and not self._open:
            return {"ok": True, "open": False}

        viewport = payload["viewport"]
        vw = float(viewport["width"])
        vh = float(viewport["height"])
        x = float(payload["x"])
        y = float(payload["y"])
        w = float(payload["width"])
        h = float(payload["height"])

        def apply() -> None:
            if self._closed or self._container is None or self._webview is None or self._form is None:
                return
            form = self._form
            client_w = float(form.ClientSize.Width)
            client_h = float(form.ClientSize.Height)
            ratio_x = (client_w / vw) if client_w > 0 else 1.0
            ratio_y = (client_h / vh) if client_h > 0 else 1.0
            nx, ny, nw, nh = web_workspace_layout.calculate_native_bounds(x, y, w, h, ratio_x, ratio_y)
            maximized = getattr(form, "WindowState", None) == web_workspace_layout.WinForms.FormWindowState.Maximized
            dpi = int(getattr(form, "DeviceDpi", 96) or 96)
            edge = 0 if maximized else max(6, round(6 * dpi / 96))
            if edge > 0 and nx + nw > int(client_w) - edge:
                nw = max(0, int(client_w) - edge - nx)
            self._container.Location = web_workspace_layout.Drawing.Point(nx, ny)
            self._container.Size = web_workspace_layout.Drawing.Size(nw, nh)
            if show:
                self._container.Enabled = True
                self._container.Visible = True
                self._webview.Visible = True
            if bring_to_front:
                self._container.BringToFront()

        try:
            if not self._invoke_ui(self._form, apply):
                return {"ok": False, "error": server_text(None, "extension_panel_not_attached")}
        except Exception as exc:
            self._report(server_text(None, "extension_panel_init_failed", detail=exc))
            return {"ok": False, "error": server_text(None, "extension_panel_init_failed", detail=exc)}
        if show:
            self._open = True
        return {"ok": True, "open": bool(self._open)}

    def open(self, payload: Any) -> dict[str, Any]:
        return self._apply_bounds(payload, show=True, bring_to_front=True)

    def update_bounds(self, payload: Any) -> dict[str, Any]:
        moving = bool(payload.get("moving", False)) if isinstance(payload, dict) else False
        return self._apply_bounds(payload, show=False, bring_to_front=not moving)

    def collapse(self) -> dict[str, Any]:
        self._open = False
        if self._container is None and self._webview is None:
            return {"ok": True, "open": False}

        def hide() -> None:
            if self._webview is not None:
                self._webview.Visible = False
            if self._container is not None:
                self._container.Visible = False

        try:
            self._invoke_ui(self._form, hide)
        except Exception:
            pass
        return {"ok": True, "open": False}

    def attach(self, window: Any) -> bool:
        if not self.active or not web_workspace_layout.WINFORMS_AVAILABLE:
            return False
        native = getattr(window, "native", None)
        try:
            return self._invoke_ui(native, lambda: self._attach_on_ui_thread(window))
        except Exception as exc:
            self._report(server_text(None, "extension_panel_init_failed", detail=exc))
            return False

    def _attach_on_ui_thread(self, window: Any) -> None:
        if not self.active or self._spec is None:
            return
        form = getattr(window, "native", None)
        browser = getattr(form, "browser", None)
        main_wv = getattr(browser, "webview", None)
        main_core = getattr(main_wv, "CoreWebView2", None)
        if form is None or main_wv is None or main_core is None:
            return
        if not main_view_host.is_extensions_active(main_wv):
            return
        profile = getattr(main_core, "Profile", None)
        env = getattr(main_core, "Environment", None)
        if profile is None or env is None:
            self._report(server_text(None, "extension_panel_init_failed", detail="Profile or Environment unavailable"))
            return

        spec = self._spec
        try:
            add_task = profile.AddBrowserExtensionAsync(str(spec.directory))
        except Exception as exc:
            self._report(server_text(None, "extension_panel_load_failed", detail=exc))
            return

        def list_extensions(done: Callable[[list[Any]], None]) -> None:
            try:
                list_task = profile.GetBrowserExtensionsAsync()
            except Exception:
                done([])
                return

            def on_list() -> None:
                items = []
                if not getattr(list_task, "IsFaulted", False) and not getattr(list_task, "IsCanceled", False):
                    try:
                        items = list(list_task.Result)
                    except Exception:
                        pass
                done(items)

            web_workspace_layout.on_task_done(list_task, on_list)

        def finish_with_extension(ext: Any, already_listed: Optional[list[Any]] = None) -> None:
            if self._closed:
                return
            ext_id = str(getattr(ext, "Id", "") or "")
            if not ext_id:
                self._report(server_text(None, "extension_panel_load_failed", detail="Missing extension ID"))
                return
            if hasattr(ext, "IsEnabled") and not ext.IsEnabled and hasattr(ext, "EnableAsync"):
                try:
                    ext.EnableAsync(True)
                except Exception:
                    pass

            def cleanup(items: list[Any]) -> None:
                try:
                    _remove_other_extensions(items, ext_id)
                except Exception:
                    pass

            if already_listed is not None:
                _remove_other_extensions(already_listed, ext_id)
            else:
                list_extensions(cleanup)
            self._mount_side_panel(window, form, main_wv, env, ext_id, spec)

        def on_add_done() -> None:
            if self._closed:
                return
            if not getattr(add_task, "IsFaulted", False) and not getattr(add_task, "IsCanceled", False):
                finish_with_extension(add_task.Result)
                return
            add_exc = getattr(add_task, "Exception", None)

            def on_fallback_list(items: list[Any]) -> None:
                if self._closed:
                    return
                matched = find_matching_extension(items, spec)
                if matched is not None:
                    finish_with_extension(matched, already_listed=items)
                    return
                self._report(server_text(None, "extension_panel_load_failed", detail=add_exc))

            list_extensions(on_fallback_list)

        web_workspace_layout.on_task_done(add_task, on_add_done)

    def _mount_side_panel(
        self,
        window: Any,
        form: Any,
        main_wv: Any,
        env: Any,
        extension_id: str,
        spec: ExtensionSpec,
    ) -> None:
        if self._closed:
            return
        try:
            panel_url = build_side_panel_url(extension_id, spec.side_panel_path)
            container = web_workspace_layout.WinForms.Panel()
            width = max(1, form.ClientSize.Width // 3)
            height = max(1, form.ClientSize.Height)
            container.Location = web_workspace_layout.Drawing.Point(-width, 0)
            container.Size = web_workspace_layout.Drawing.Size(width, height)
            container.Enabled = False

            side_wv = main_view_host.base_webview2_class()()
            side_wv.Dock = web_workspace_layout.WinForms.DockStyle.Fill
            container.Controls.Add(side_wv)

            form.Controls.Add(container)

            self._form = form
            self._container = container
            self._webview = side_wv

            def on_side_ready(_sender, args):
                if self._closed:
                    return
                if not getattr(args, "IsSuccess", False):
                    detail = getattr(args, "InitializationException", "WebView2 init failed")
                    self._report(server_text(None, "extension_panel_init_failed", detail=detail))
                    self._dispose_panel()
                    return
                side_core = side_wv.CoreWebView2
                def navigation_finished(sender, event):
                    if self._closed or event.IsSuccess or not callable(self._report_error):
                        return
                    stage = "open" if self._open else "background"
                    try:
                        self._report_error(f"{stage} WebView2 {event.WebErrorStatus} HTTP {getattr(event, 'HttpStatusCode', 0)}")
                    except Exception:
                        pass

                if hasattr(side_core, "NavigationCompleted"):
                    side_core.NavigationCompleted += navigation_finished
                if hasattr(side_core, "FrameNavigationCompleted"):
                    side_core.FrameNavigationCompleted += navigation_finished
                if hasattr(side_core, "NewWindowRequested"):
                    side_core.NewWindowRequested += lambda s, a: handle_new_window_request(
                        s, a, window, self._report
                    )
                script = build_window_bridge_script(self._main_url)
                try:
                    script_task = side_core.AddScriptToExecuteOnDocumentCreatedAsync(script)
                except Exception as exc:
                    self._report(server_text(None, "extension_panel_init_failed", detail=exc))
                    self._dispose_panel()
                    return

                def on_script_registered():
                    if self._closed:
                        return
                    if getattr(script_task, "IsFaulted", False) or getattr(script_task, "IsCanceled", False):
                        detail = getattr(script_task, "Exception", "Script registration failed")
                        self._report(server_text(None, "extension_panel_init_failed", detail=detail))
                        self._dispose_panel()
                        return
                    try:
                        side_core.Navigate(panel_url)
                    except Exception as exc:
                        self._report(server_text(None, "extension_panel_init_failed", detail=exc))
                        self._dispose_panel()

                web_workspace_layout.on_task_done(script_task, on_script_registered)

            side_wv.CoreWebView2InitializationCompleted += on_side_ready
            ctrl_options = env.CreateCoreWebView2ControllerOptions()
            ctrl_options.IsInPrivateModeEnabled = bool(getattr(main_wv, "in_private_mode", False))
            side_wv.EnsureCoreWebView2Async(env, ctrl_options)
        except Exception as exc:
            self._report(server_text(None, "extension_panel_init_failed", detail=exc))
            self._dispose_panel()

    def _dispose_panel(self) -> None:
        self._open = False
        form, container, side_wv = self._form, self._container, self._webview
        self._form = self._container = self._webview = None
        if side_wv is not None:
            try:
                side_wv.Dispose()
            except Exception:
                pass
        if container is not None:
            try:
                if form is not None and hasattr(form, "Controls"):
                    form.Controls.Remove(container)
                container.Dispose()
            except Exception:
                pass

    def close(self) -> None:
        self._closed = True
        self._dispose_panel()
