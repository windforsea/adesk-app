# -*- coding: utf-8 -*-
from __future__ import annotations

from ..texts import server_text
import logging
import os
from pathlib import Path
import threading
from typing import Any, Callable, Dict, Optional

from . import main_view_host, web_popup, web_workspace_layout
from .web_navigation import WebNavigation
from .web_toast import WebToast, activate_window
from .web_workspace_layout import (
    ALLOWED_SERVICES, DEFAULT_SURFACE_RGB, DEFAULT_URLS, _IMPORT_ERROR,
    validate_web_url, validate_layout_payload,
    calculate_native_bounds,
    shared_profile_dir, hook_webview_events, dispose_native_panels,
)

logger = logging.getLogger(__name__)


class WebWorkspace:

    def __init__(
        self,
        window: Any,
        data_dir: Any,
        emit: Optional[Callable[[Dict[str, Any]], None]] = None,
        urls: Optional[Dict[str, str]] = None,
        project_root=None,
        toast: Optional[WebToast] = None,
    ) -> None:
        self._window = window
        self._data_dir = Path(data_dir) if data_dir else Path.cwd()
        self._emit = emit
        self._urls = dict(DEFAULT_URLS)
        if urls:
            for srv, u in urls.items():
                if srv in ALLOWED_SERVICES:
                    is_val, clean_u, _ = validate_web_url(u)
                    if is_val and clean_u:
                        self._urls[srv] = clean_u

        self._supported = web_workspace_layout.WINFORMS_AVAILABLE
        self._error = _IMPORT_ERROR
        self._lock = threading.Lock()
        self._closed = False
        self._toast = toast
        self._surface_rgb = DEFAULT_SURFACE_RGB

        self._layout_seq = 0
        self._layout_form = None
        self._last_sent_state = None
        self._url_seq: Dict[str, int] = {srv: 0 for srv in ALLOWED_SERVICES}
        self._panel_states: Dict[str, Dict[str, Any]] = {
            srv: {"service": srv, "visible": False, "ready": False, "error": self._error, "notice": False}
            for srv in ALLOWED_SERVICES
        }
        self._native_panels: Dict[str, Dict[str, Any]] = {}
        self.navigation = WebNavigation(self, project_root)

    def get_profile_dir(self) -> Path:
        return shared_profile_dir(self._data_dir)

    def _state_snapshot(self) -> Dict[str, Any]:
        panels_list = [
            dict(self._panel_states["chatgpt"]),
            dict(self._panel_states["gemini"]),
        ]
        return {
            "supported": bool(self._supported),
            "panels": panels_list,
            "error": self._error,
        }

    def get_state(self) -> Dict[str, Any]:
        with self._lock:
            return self._state_snapshot()

    def _emit_state(self) -> None:
        if not callable(self._emit):
            return
        with self._lock:
            st = self._state_snapshot()
            if st == self._last_sent_state:
                return
            try:
                self._emit({
                    "type": "WEB_WORKSPACE_STATE",
                    "supported": st["supported"],
                    "panels": st["panels"],
                    "error": st["error"],
                })
                self._last_sent_state = st
            except Exception as err:
                logger.warning(f"Failed to emit WEB_WORKSPACE_STATE: {err}")

    def _hook_webview_events(self, wv: Any, srv: str) -> None:
        hook_webview_events(self, wv, srv)

    def _native_action(self, apply: Callable[[], None], error_key: str) -> Callable[[], None]:
        def invoke():
            try:
                apply()
            except Exception as err:
                with self._lock:
                    self._error = server_text(None, error_key, detail=err)
                self._emit_state()

        return invoke

    def set_urls(self, urls: Any) -> Dict[str, Any]:
        if not isinstance(urls, dict):
            return {"ok": False, "error": server_text(None, "web_urls_dict")}
        if not urls:
            return {"ok": False, "error": server_text(None, "web_urls_empty")}

        for srv in urls.keys():
            if srv not in ALLOWED_SERVICES:
                return {"ok": False, "error": server_text(None, "web_service_unknown", service=srv)}

        clean_urls: Dict[str, str] = {}
        for srv, raw_url in urls.items():
            is_valid, cleaned, err = validate_web_url(raw_url)
            if not is_valid:
                return {"ok": False, "error": server_text(None, "web_url_error", service=srv, detail=err)}
            clean_urls[srv] = cleaned

        with self._lock:
            if self._closed:
                return {"ok": False, "error": "WebWorkspace is closed"}

            changed: Dict[str, tuple[str, str, int]] = {}
            previous_navigation_urls: Dict[str, str] = {}
            for srv, new_url in clean_urls.items():
                old_url = self._urls.get(srv, DEFAULT_URLS[srv])
                if new_url != old_url:
                    self._urls[srv] = new_url
                    self._url_seq[srv] += 1
                    changed[srv] = (old_url, new_url, self._url_seq[srv])
                    if srv != "chatgpt" or not self.navigation.state.last_url:
                        previous_navigation_urls[srv] = self.navigation.urls[srv]
                        self.navigation.urls[srv] = new_url

        if not changed:
            return {"ok": True, "changed": False}

        native = getattr(self._window, "native", None) if self._window else None
        if not self._supported or native is None or not hasattr(native, "BeginInvoke"):
            self._emit_state()
            return {"ok": True, "changed": True}

        def apply_native_urls() -> None:
            if self._closed or not web_workspace_layout.WINFORMS_AVAILABLE:
                return

            for srv, (_, new_url, seq) in changed.items():
                if srv == "chatgpt" and self.navigation.state.last_url:
                    continue
                with self._lock:
                    if seq != self._url_seq.get(srv):
                        continue

                entry = self._native_panels.get(srv)
                webview = entry.get("webview") if entry else None
                if webview is None:
                    continue

                with self._lock:
                    self._panel_states[srv]["ready"] = False
                    self._panel_states[srv]["error"] = None
                try:
                    if getattr(webview, "CoreWebView2", None) is None and entry.get("environment") is not None:
                        entry["pending_url"] = new_url
                    else:
                        webview.Source = web_workspace_layout.System.Uri(new_url)
                except Exception as err:
                    with self._lock:
                        self._panel_states[srv]["error"] = server_text(None, "web_url_move_failed", detail=err)

            self._emit_state()

        invoke_action = self._native_action(apply_native_urls, "web_url_change_failed")

        try:
            web_workspace_layout.run_on_ui_thread(native, invoke_action)
        except Exception as err:
            with self._lock:
                for srv, (old_url, new_url, seq) in changed.items():
                    if self._url_seq[srv] == seq:
                        self._urls[srv] = old_url
                        if srv in previous_navigation_urls and self.navigation.urls[srv] == new_url:
                            self.navigation.urls[srv] = previous_navigation_urls[srv]
                self._error = server_text(None, "web_url_change_request_failed", detail=err)
            self._emit_state()
            return {"ok": False, "error": self._error}

        return {"ok": True, "changed": True}

    def _create_panel(self):
        container = web_workspace_layout.WinForms.Panel()

        wv = main_view_host.base_webview2_class(web_workspace_layout.ec)()
        wv.AllowExternalDrop = True
        env, in_private = main_view_host.shared_environment(self._window)
        if env is None:
            props = web_workspace_layout.ec.CoreWebView2CreationProperties()
            profile_path = str(self.get_profile_dir())
            os.makedirs(profile_path, exist_ok=True)
            props.UserDataFolder = profile_path
            props.IsInPrivateModeEnabled = False
            wv.CreationProperties = props

        wv.Dock = web_workspace_layout.WinForms.DockStyle.Fill
        container.Controls.Add(wv)
        return {"container": container, "webview": wv, "environment": env, "in_private": in_private}

    @staticmethod
    def _start_with_environment(wv, entry, env, initial_url):
        entry.setdefault("pending_url", initial_url)

        def on_init(_sender, args):
            pending = entry.pop("pending_url", None)
            if not getattr(args, "IsSuccess", False) or not pending:
                return
            core = getattr(wv, "CoreWebView2", None)
            if core is not None and hasattr(core, "Navigate"):
                core.Navigate(pending)

        wv.CoreWebView2InitializationCompleted += on_init
        web_workspace_layout.ensure_core_webview(wv, env, entry.get("in_private", False))

    @staticmethod
    def _set_color(entry, color):
        container, webview = entry["container"], entry["webview"]
        if getattr(container, "BackColor", None) != color:
            container.BackColor = color
        if getattr(webview, "DefaultBackgroundColor", None) != color:
            webview.DefaultBackgroundColor = color

    @staticmethod
    def _place_panel(entry, bounds, corners, moving):
        container = entry["container"]
        x, y, width, height = bounds
        location = web_workspace_layout.Drawing.Point(x, y)
        size = web_workspace_layout.Drawing.Size(width, height)
        if getattr(container, "Location", None) != location:
            container.Location = location
        if getattr(container, "Size", None) != size:
            container.Size = size
        if moving and not corners.get("clip_top"):
            if entry.get("region") is not None or getattr(container, "Region", None) is not None:
                container.Region = None
                entry["region"] = None
                entry.pop("applied_region", None)
            return
        region = (width, height, corners)
        if entry.get("region") != region or getattr(container, "Region", None) != entry.get("applied_region"):
            web_workspace_layout.apply_rounded_region(container, width, height, **corners)
            entry["region"] = region
            entry["applied_region"] = getattr(container, "Region", None)

    def _show_panel(self, form, srv, bounds, corners, moving, color):
        entry = self._native_panels.get(srv)
        created = entry is None
        if created:
            entry = self._create_panel()
        container, wv = entry["container"], entry["webview"]
        try:
            self._set_color(entry, color)
            self._place_panel(entry, bounds, corners, moving and not created)
            if created:
                form.Controls.Add(container)
                container.BringToFront()
            if not getattr(container, "Visible", False):
                container.Visible = True
            if not getattr(wv, "Visible", False):
                wv.Visible = True
            if created:
                self._hook_webview_events(wv, srv)
                self._native_panels[srv] = entry
                initial_url = self.navigation.urls.get(srv, DEFAULT_URLS[srv])
                env = entry.get("environment")
                if env is not None and hasattr(wv, "EnsureCoreWebView2Async"):
                    self._start_with_environment(wv, entry, env, initial_url)
                else:
                    wv.Source = web_workspace_layout.System.Uri(initial_url)
        except Exception:
            if created:
                self._native_panels.pop(srv, None)
                dispose_native_panels(form, {srv: entry})
            raise

    def set_layout(self, payload: Any) -> Dict[str, Any]:
        self.navigation.sync_project()
        valid, err_msg = validate_layout_payload(payload)
        if not valid:
            return {"ok": False, "error": err_msg}

        if not self._supported:
            return {"ok": False, "error": self._error or "WebWorkspace is not supported on this platform"}

        with self._lock:
            if self._closed:
                return {"ok": False, "error": "WebWorkspace is closed"}
            self._layout_seq += 1
            seq = self._layout_seq
            if "surface_rgb" in payload:
                self._surface_rgb = tuple(payload["surface_rgb"])

        viewport = payload["viewport"]
        vw = float(viewport["width"])
        vh = float(viewport["height"])
        panels = payload.get("panels", [])
        moving = payload.get("moving", False)

        native = getattr(self._window, "native", None) if self._window else None
        if native is None or not hasattr(native, "BeginInvoke"):
            return {"ok": False, "error": server_text(None, "web_not_ready")}

        def apply_native_layout() -> None:
            if self._closed or not web_workspace_layout.WINFORMS_AVAILABLE:
                return

            with self._lock:
                if seq != self._layout_seq:
                    return

            form = getattr(self._window, "native", None)
            if form is not native:
                return

            client_w = float(form.ClientSize.Width)
            client_h = float(form.ClientSize.Height)
            ratio_x = (client_w / vw) if client_w > 0 else 1.0
            ratio_y = (client_h / vh) if client_h > 0 else 1.0
            with self._lock:
                self._error = None
                surface_rgb = self._surface_rgb
            color = web_workspace_layout.Drawing.Color.FromArgb(*surface_rgb)
            if self._layout_form is not form:
                dispose_native_panels(self._layout_form, self._native_panels)
                self._layout_form = form
                with self._lock:
                    self._last_sent_state = None
                    for srv in ALLOWED_SERVICES:
                        self._panel_states[srv].update(
                            ready=False,
                            loading=False,
                            error=None,
                            can_go_back=False,
                            can_go_forward=False,
                        )
            visible = sorted((p for p in panels if p["width"] > 0 and p["height"] > 0),
                             key=lambda p: p["x"])
            shown = []
            for srv in ALLOWED_SERVICES:
                cfg = next((p for p in visible if p["service"] == srv), None)
                if cfg is None:
                    entry = self._native_panels.get(srv)
                    if entry:
                        self._set_color(entry, color)
                        for control in (entry["webview"], entry["container"]):
                            if control.Visible:
                                control.Visible = False
                else:
                    bounds = calculate_native_bounds(
                        cfg["x"], cfg["y"], cfg["width"], cfg["height"], ratio_x, ratio_y
                    )
                    corners = dict(
                        radius=round(12 * min(ratio_x, ratio_y)),
                        round_left=cfg is visible[0],
                        round_right=cfg is visible[-1],
                    )
                    clip_top = round(cfg.get("clip_top", 0) * ratio_y)
                    if clip_top:
                        corners["clip_top"] = clip_top
                    self._show_panel(form, srv, bounds, corners, moving, color)
                    shown.append(self._native_panels[srv]["container"])
                with self._lock:
                    self._panel_states[srv]["visible"] = cfg is not None
                    if cfg is not None:
                        self._panel_states[srv]["notice"] = False

            if shown and not moving and hasattr(form.Controls, "GetChildIndex"):
                for index, container in enumerate(reversed(shown)):
                    if form.Controls.GetChildIndex(container) != index:
                        form.Controls.SetChildIndex(container, index)

            self._emit_state()

        apply_layout = self._native_action(apply_native_layout, "web_layout_failed")

        if native and hasattr(native, "BeginInvoke") and hasattr(native, "InvokeRequired"):
            try:
                web_workspace_layout.run_on_ui_thread(native, apply_layout)
            except Exception as err:
                with self._lock:
                    self._error = server_text(None, "web_layout_request_failed", detail=err)
                self._emit_state()
                return {"ok": False, "error": self._error}
        else:
            return {"ok": False, "error": server_text(None, "web_control_unavailable")}

        return {"ok": True, "pending": True}

    def show_notification(self, title, body, on_click) -> bool:
        with self._lock:
            if self._closed or not self._supported:
                return False
            if self._toast is None:
                self._toast = WebToast()
            toast = self._toast
        return toast.show(title, body, on_click)

    def open_notification_panel(self, service: str) -> None:
        if self._closed or service not in ALLOWED_SERVICES:
            return
        activate_window(self._window)
        if callable(self._emit):
            self._emit({"type": "WEB_NOTICE_OPEN", "service": service})

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            toast = self._toast
            self._toast = None
            for srv in ALLOWED_SERVICES:
                self._panel_states[srv]["visible"] = False
                self._panel_states[srv]["ready"] = False

        native = getattr(self._window, "native", None) if self._window else None

        def dispose_controls() -> None:
            if toast is not None:
                toast.close()
            web_popup.close_all_popups()
            dispose_native_panels(native, self._native_panels)
            self._emit_state()

        if web_workspace_layout.WINFORMS_AVAILABLE and native and hasattr(native, "BeginInvoke") and hasattr(native, "InvokeRequired"):
            try:
                web_workspace_layout.run_on_ui_thread(native, dispose_controls)
            except Exception:
                dispose_controls()
        else:
            dispose_controls()
