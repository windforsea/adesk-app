from __future__ import annotations

import json
import logging
import math
from pathlib import Path
import sys
import threading
from typing import Any, Callable, Iterable, Optional
from urllib.parse import urlsplit

from ..texts import server_text
from . import extension_adapters, extension_web_view, main_view_host, web_popup, web_toast, web_workspace_layout
from .app_resources import MAIN_VIEW_URL
from .extension_manifest import ExtensionSpec, read_extension_manifest
from .extension_source import is_extension_panel_supported

logger = logging.getLogger(__name__)


def _is_finite_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)


def validate_panel_bounds_payload(payload: Any, *, allow_view: bool = False) -> tuple[bool, Optional[str]]:
    if not isinstance(payload, dict):
        return False, "payload must be a dictionary"
    allowed_keys = ("viewport", "x", "y", "width", "height", "moving")
    if allow_view:
        allowed_keys = allowed_keys + ("active_view", "restore")
    for key in payload.keys():
        if key not in allowed_keys:
            return False, f"unexpected payload property: {key}"
    if "restore" in payload and (payload["restore"] is not True or "active_view" not in payload):
        return False, "invalid restore request"
    if allow_view and "active_view" in payload:
        view = payload["active_view"]
        if not isinstance(view, str) or view not in ("web", "extension"):
            return False, "active_view must be 'web' or 'extension'"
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
        web_popup.open_requested_popup(
            sender,
            args,
            is_http_popup_url,
            report_error,
            failed_key="extension_panel_popup_failed",
            report_not_opened=False,
        )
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


def find_matching_extension(extensions: Iterable[Any], spec: ExtensionSpec, *, require_version: bool = False) -> Any:
    items = list(extensions)
    if require_version:
        items = [ext for ext in items if spec.version and getattr(ext, "Version", None) == spec.version]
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
        data_dir: Optional[Path] = None,
        notify_user: Optional[Callable[[str], None]] = None,
        on_extension_loaded: Optional[Callable[[bool], bool]] = None,
    ) -> None:
        self._enabled = bool(enabled)
        self._extension_dir = str(extension_dir or "")
        self._report_error = report_error
        self._main_url = main_url
        self._platform = platform if platform is not None else sys.platform
        self._data_dir: Optional[Path] = Path(data_dir) if data_dir is not None else None
        self._notify_user = notify_user
        self._on_extension_loaded = on_extension_loaded
        self._update_pending = callable(on_extension_loaded)
        self._state_lock = threading.RLock()
        self._spec: Optional[ExtensionSpec] = None
        self._extension_id: str = ""
        self._direct_web_url: str = ""
        self._main_env: Any = None
        self._main_in_private: bool = False
        self._attach_generation: int = 0
        self._view_generation: int = 0
        self._web_view: Optional[extension_web_view.ExtensionWebView] = None
        self._active_view: str = "extension"
        self._fallback_reason: str = ""
        self._fallback_detail: str = ""
        self._last_bounds_rect: Optional[tuple[int, int, int, int]] = None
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

    def _can_switch_view(self) -> bool:
        if not (self._open and self.active and self._container is not None and self._webview is not None):
            return False
        if not self._direct_web_url or self._fallback_reason:
            return False
        if self._web_view is not None and self._web_view.failed:
            return False
        target_url, _ = self._resolve_direct_web_target()
        return bool(target_url)

    def get_state(self) -> dict[str, Any]:
        with self._state_lock:
            attached = bool(self._container is not None and self._webview is not None and not self._closed)
            applied_extension = None
            if self._spec is not None and not self._closed:
                applied_extension = {
                    "id": self._extension_id or self._spec.expected_id or "",
                    "name": self._spec.name,
                    "version": self._spec.version,
                    "dir": str(self._spec.directory),
                }
            return {
                "supported": is_extension_panel_supported(self._platform),
                "enabled": bool(self._enabled),
                "active": bool(self.active),
                "attached": attached,
                "open": bool(self._open),
                "applied_extension": applied_extension,
                "active_view": self._active_view if self._open else "extension",
                "can_switch_view": self._can_switch_view(),
                "fallback_reason": self._fallback_reason if self._direct_web_url else "",
                "fallback_detail": self._fallback_detail if self._direct_web_url else "",
            }

    def apply_settings(self, settings: Any) -> None:
        with self._state_lock:
            if self._closed or not isinstance(settings, dict):
                return
            if "extension_panel_enabled" not in settings or bool(settings.get("extension_panel_enabled")):
                return
            self._enabled = False
            self._spec = None
            self._direct_web_url = ""
            self._fallback_reason = ""
            self._fallback_detail = ""
            self._active_view = "extension"
            self._view_generation += 1
        self._dispose_on_ui_thread()

    def _resolve_direct_web_target(self) -> tuple[Optional[str], str]:
        if not self._direct_web_url:
            return None, ""
        if self._data_dir is None:
            return None, "web_init_failed"
        ok, safe_url, reason = extension_adapters.validate_candidate_url(self._direct_web_url)
        if ok and safe_url:
            return safe_url, ""
        return None, reason or "unsafe_url"

    def _notify_fallback(self, reason: str, detail: Any = "") -> None:
        if not callable(self._notify_user):
            return
        key = "extension_panel_web_init_fallback" if reason == "web_init_failed" else "extension_panel_web_nav_fallback"
        message = server_text(None, key)
        detail_text = str(detail or "").strip()
        if detail_text:
            message = f"{message} ({detail_text})"
        try:
            self._notify_user(message)
        except Exception:
            pass

    @staticmethod
    def _invoke_ui(form: Any, fn: Callable[[], None]) -> bool:
        if form is None or not web_workspace_layout.WINFORMS_AVAILABLE:
            return False
        web_workspace_layout.run_on_ui_thread(form, fn)
        return True

    def _compute_bounds(self, payload: dict[str, Any]) -> tuple[int, int, int, int]:
        viewport = payload["viewport"]
        vw = float(viewport["width"])
        vh = float(viewport["height"])
        x = float(payload["x"])
        y = float(payload["y"])
        w = float(payload["width"])
        h = float(payload["height"])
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
        return nx, ny, nw, nh

    def _hide_extension_surface(self) -> None:
        web_workspace_layout.hide_webview_container(self._container, self._webview)

    def _show_extension_surface(self, bounds: tuple[int, int, int, int], *, bring_to_front: bool) -> None:
        if self._web_view is not None:
            self._web_view.hide()
        nx, ny, nw, nh = bounds
        self._container.Location = web_workspace_layout.Drawing.Point(nx, ny)
        self._container.Size = web_workspace_layout.Drawing.Size(nw, nh)
        self._container.Enabled = True
        self._container.Visible = True
        self._webview.Visible = True
        if bring_to_front:
            self._container.BringToFront()
            if hasattr(self._webview, "Focus"):
                try:
                    self._webview.Focus()
                except Exception:
                    pass

    def _on_web_first_load_failed(self, reason: str, detail: Any) -> None:
        with self._state_lock:
            if self._closed:
                return
            self._fallback_reason = reason
            self._fallback_detail = str(detail or "").strip()
            if self._web_view is not None:
                self._web_view.dispose()
                self._web_view = None
            if self._open and self._active_view == "web" and self._container is not None and self._webview is not None:
                self._active_view = "extension"
                if self._last_bounds_rect is not None:
                    self._show_extension_surface(self._last_bounds_rect, bring_to_front=True)
                else:
                    self._container.Enabled = True
                    self._container.Visible = True
                    self._webview.Visible = True
                    self._container.BringToFront()
                self._notify_fallback(reason, self._fallback_detail)

    def _resolve_requested_view(self, requested_view: Optional[str]) -> tuple[bool, Optional[str]]:
        if requested_view == "extension":
            self._active_view = "extension"
            return False, None
        if requested_view == "web" and (
            self._fallback_reason or (self._web_view is not None and self._web_view.failed)
        ):
            self._active_view = "extension"
            return False, None
        target_url, fallback_reason = self._resolve_direct_web_target()
        want_web = bool(self._direct_web_url and target_url)
        self._active_view = "web" if want_web else "extension"
        self._fallback_reason = "" if want_web else fallback_reason
        self._fallback_detail = ""
        return want_web, target_url

    def _apply_bounds(self, payload: Any, *, show: bool, bring_to_front: bool) -> dict[str, Any]:
        if self._closed or not self.active or self._container is None or self._webview is None or self._form is None:
            return {"ok": False, "error": server_text(None, "extension_panel_not_attached")}
        valid, err = validate_panel_bounds_payload(payload, allow_view=show)
        if not valid:
            return {"ok": False, "error": err}
        form = self._form
        with self._state_lock:
            if not show and not self._open:
                return {"ok": True, "open": False}
            if show:
                self._view_generation += 1
            op_gen = self._view_generation
            result = {"ok": not show, "open": self._open}

        def apply() -> None:
            nonlocal result
            with self._state_lock:
                if self._closed or op_gen != self._view_generation or self._form is not form or not self.active:
                    result = {"ok": False, "open": self._open, "error": "extension panel state changed"}
                    return
                bounds = self._compute_bounds(payload)
                if show:
                    result = self._open_view(payload, bounds)
                elif self._open:
                    self._last_bounds_rect = bounds
                    self._resize_view(bounds, bring_to_front)

        try:
            if form is None or not web_workspace_layout.WINFORMS_AVAILABLE:
                return {"ok": False, "error": server_text(None, "extension_panel_not_attached")}
            if show and getattr(form, "InvokeRequired", False):
                form.Invoke(web_workspace_layout.System.Action(apply))
            else:
                self._invoke_ui(form, apply)
        except Exception as exc:
            self._report(server_text(None, "extension_panel_init_failed", detail=exc))
            return {"ok": False, "error": server_text(None, "extension_panel_init_failed", detail=exc)}
        return result

    def _open_view(self, payload: dict[str, Any], bounds: tuple[int, int, int, int]) -> dict[str, Any]:
        requested_view = payload.get("active_view")
        if requested_view and not self._open and not payload.get("restore"):
            return {"ok": False, "open": False, "error": "extension panel is not open"}
        previous = self._open, self._active_view, self._fallback_reason, self._fallback_detail, self._last_bounds_rect
        try:
            self._open = True
            self._last_bounds_rect = bounds
            want_web, target_url = self._resolve_requested_view(requested_view)
            self._show_view(bounds, target_url if want_web else None)
            result: dict[str, Any] = {
                "ok": True,
                "open": True,
                "active_view": self._active_view,
                "can_switch_view": self._can_switch_view(),
            }
            if self._direct_web_url:
                result["fallback_reason"] = self._fallback_reason
                result["fallback_detail"] = self._fallback_detail
            return result
        except Exception:
            self._open, self._active_view, self._fallback_reason, self._fallback_detail, self._last_bounds_rect = previous
            raise

    def _show_view(self, bounds: tuple[int, int, int, int], target_url: Optional[str]) -> None:
        if target_url:
            self._hide_extension_surface()
            if self._web_view is None and self._data_dir is not None:
                self._web_view = extension_web_view.ExtensionWebView(
                    data_dir=self._data_dir,
                    report_error=self._report,
                    on_first_load_failed=self._on_web_first_load_failed,
                )
            ok = False
            err_reason = "web_init_failed"
            err_detail = ""
            if self._web_view is not None:
                ok, err_reason = self._web_view.show(
                    self._form,
                    bounds,
                    target_url,
                    bring_to_front=True,
                    environment=self._main_env,
                    in_private_mode=self._main_in_private,
                )
                if self._web_view is None:
                    return
                err_detail = self._web_view.last_error
            if not ok:
                self._on_web_first_load_failed(err_reason or "web_init_failed", err_detail)
            return
        self._show_extension_surface(bounds, bring_to_front=True)

    def _resize_view(self, bounds: tuple[int, int, int, int], bring_to_front: bool) -> None:
        if self._active_view == "web" and self._web_view is not None and self._web_view.created:
            self._web_view.update_bounds(bounds, bring_to_front=bring_to_front)
            return
        nx, ny, nw, nh = bounds
        self._container.Location = web_workspace_layout.Drawing.Point(nx, ny)
        self._container.Size = web_workspace_layout.Drawing.Size(nw, nh)
        if bring_to_front:
            self._container.BringToFront()

    def open(self, payload: Any) -> dict[str, Any]:
        return self._apply_bounds(payload, show=True, bring_to_front=True)

    def update_bounds(self, payload: Any) -> dict[str, Any]:
        moving = bool(payload.get("moving", False)) if isinstance(payload, dict) else False
        return self._apply_bounds(payload, show=False, bring_to_front=not moving)

    def collapse(self) -> dict[str, Any]:
        with self._state_lock:
            self._view_generation += 1
            self._open = False
            self._active_view = "extension"
        if self._container is None and self._webview is None and self._web_view is None:
            return {"ok": True, "open": False}

        def hide() -> None:
            with self._state_lock:
                if self._open:
                    return
                if self._web_view is not None:
                    self._web_view.hide()
                web_workspace_layout.hide_webview_container(self._container, self._webview)

        try:
            self._invoke_ui(self._form, hide)
        except Exception:
            pass
        return {"ok": True, "open": False}

    def attach(self, window: Any) -> bool:
        if not self.active or not web_workspace_layout.WINFORMS_AVAILABLE:
            return False
        self._attach_generation += 1
        gen = self._attach_generation
        native = getattr(window, "native", None)
        try:
            return self._invoke_ui(native, lambda: self._attach_on_ui_thread(window, gen))
        except Exception as exc:
            self._report(server_text(None, "extension_panel_init_failed", detail=exc))
            return False

    def _load_result(self, window: Any, ok: bool) -> None:
        callback = self._on_extension_loaded
        if not callable(callback):
            return
        try:
            self._update_pending = False
            retry = bool(callback(ok))
        except Exception as exc:
            self._report(server_text(None, "extension_panel_load_failed", detail=exc))
            return
        if ok or not retry or self._closed or not self.should_enable_extensions():
            return
        self._attach_generation += 1
        self._attach_on_ui_thread(window, self._attach_generation)

    def _attach_on_ui_thread(self, window: Any, gen: int) -> None:
        if not self.active or self._spec is None or gen != self._attach_generation:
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
            self._load_result(window, False)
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
            if self._closed or gen != self._attach_generation:
                return
            ext_id = str(getattr(ext, "Id", "") or "")
            if not ext_id:
                self._report(server_text(None, "extension_panel_load_failed", detail="Missing extension ID"))
                self._load_result(window, False)
                return
            self._load_result(window, True)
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
            self._mount_side_panel(window, form, main_wv, env, ext_id, spec, gen)

        def on_add_done() -> None:
            if self._closed or gen != self._attach_generation:
                return
            if not getattr(add_task, "IsFaulted", False) and not getattr(add_task, "IsCanceled", False):
                finish_with_extension(add_task.Result)
                return
            add_exc = getattr(add_task, "Exception", None)

            def on_fallback_list(items: list[Any]) -> None:
                if self._closed or gen != self._attach_generation:
                    return
                matched = find_matching_extension(items, spec, require_version=self._update_pending)
                if matched is not None:
                    finish_with_extension(matched, already_listed=items)
                    return
                self._report(server_text(None, "extension_panel_load_failed", detail=add_exc))
                self._load_result(window, False)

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
        gen: int,
    ) -> None:
        if self._closed or gen != self._attach_generation:
            return
        if self._container is not None or self._webview is not None or self._web_view is not None:
            self._dispose_panel(bump_generation=False)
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

            direct_url, _ = extension_adapters.resolve_direct_web_url(
                extension_id, expected_id=spec.expected_id
            )
            self._form = form
            self._container = container
            self._webview = side_wv
            self._extension_id = extension_id
            self._direct_web_url = direct_url or ""
            self._main_env = env
            self._main_in_private = bool(getattr(main_wv, "in_private_mode", False))

            def on_side_ready(_sender, args):
                if self._closed or gen != self._attach_generation:
                    return
                if not getattr(args, "IsSuccess", False):
                    detail = getattr(args, "InitializationException", "WebView2 init failed")
                    self._report(server_text(None, "extension_panel_init_failed", detail=detail))
                    self._dispose_panel()
                    return
                side_core = side_wv.CoreWebView2
                def navigation_finished(sender, event):
                    if self._closed or gen != self._attach_generation or event.IsSuccess or not callable(self._report_error):
                        return
                    with self._state_lock:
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
                    if self._closed or gen != self._attach_generation:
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
            web_workspace_layout.ensure_core_webview(side_wv, env, self._main_in_private)
        except Exception as exc:
            self._report(server_text(None, "extension_panel_init_failed", detail=exc))
            self._dispose_panel()

    def _dispose_panel(self, *, bump_generation: bool = True) -> None:
        with self._state_lock:
            self._view_generation += 1
            if bump_generation:
                self._attach_generation += 1
            if self._web_view is not None:
                self._web_view.dispose()
                self._web_view = None
            self._extension_id = ""
            self._direct_web_url = ""
            self._main_env = None
            self._main_in_private = False
            self._fallback_reason = ""
            self._fallback_detail = ""
            self._open = False
            self._active_view = "extension"
            self._last_bounds_rect = None
            form, container, side_wv = self._form, self._container, self._webview
            self._form = self._container = self._webview = None
        web_workspace_layout.dispose_webview_container(form, container, side_wv)

    def _dispose_on_ui_thread(self) -> None:
        form = self._form
        if form is not None and web_workspace_layout.WINFORMS_AVAILABLE:
            try:
                if self._invoke_ui(form, self._dispose_panel):
                    return
            except Exception:
                pass
        self._dispose_panel()

    def close(self) -> None:
        self._closed = True
        self._dispose_on_ui_thread()
