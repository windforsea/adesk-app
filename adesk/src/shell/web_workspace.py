# -*- coding: utf-8 -*-
from __future__ import annotations

from ..texts import server_text
import logging
import os
from pathlib import Path
import threading
from typing import Any, Callable, Dict, Optional

from . import web_workspace_layout
from .web_navigation import WebNavigation
from .web_workspace_layout import (
    ALLOWED_SERVICES, DEFAULT_SURFACE_RGB, DEFAULT_URLS, _IMPORT_ERROR,
    validate_web_url, validate_layout_payload,
    calculate_native_bounds,
    profile_dir_for_service, hook_webview_events, dispose_native_panels,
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
        self._surface_rgb = DEFAULT_SURFACE_RGB

        self._layout_seq = 0
        self._url_seq: Dict[str, int] = {srv: 0 for srv in ALLOWED_SERVICES}
        self._panel_states: Dict[str, Dict[str, Any]] = {
            srv: {"service": srv, "visible": False, "ready": False, "error": self._error}
            for srv in ALLOWED_SERVICES
        }
        self._native_panels: Dict[str, Dict[str, Any]] = {}
        self.navigation = WebNavigation(self, project_root)

    def get_profile_dir(self, service: str, url: Optional[str] = None) -> Path:
        if service not in ALLOWED_SERVICES:
            raise ValueError(server_text(None, "web_service_invalid", service=service))
        target_url = url if url is not None else self._urls.get(service, DEFAULT_URLS[service])
        return profile_dir_for_service(self._data_dir, service, target_url)

    def get_state(self) -> Dict[str, Any]:
        with self._lock:
            panels_list = [
                dict(self._panel_states["chatgpt"]),
                dict(self._panel_states["gemini"]),
            ]
            return {
                "supported": bool(self._supported),
                "panels": panels_list,
                "error": self._error,
            }

    def _emit_state(self) -> None:
        if callable(self._emit):
            st = self.get_state()
            try:
                self._emit({
                    "type": "WEB_WORKSPACE_STATE",
                    "supported": st["supported"],
                    "panels": st["panels"],
                    "error": st["error"],
                })
            except Exception as err:
                logger.warning(f"Failed to emit WEB_WORKSPACE_STATE: {err}")

    def _hook_webview_events(self, wv: Any, srv: str) -> None:
        hook_webview_events(self, wv, srv)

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

            for srv, (old_url, new_url, seq) in changed.items():
                if srv == "chatgpt" and self.navigation.state.last_url:
                    continue
                with self._lock:
                    if seq != self._url_seq.get(srv):
                        continue

                entry = self._native_panels.get(srv)
                if not entry:
                    continue

                container = entry.get("container")
                old_wv = entry.get("webview")
                old_profile = self.get_profile_dir(srv, old_url)
                new_profile = self.get_profile_dir(srv, new_url)

                if old_profile == new_profile and old_wv is not None:
                    with self._lock:
                        self._panel_states[srv]["ready"] = False
                        self._panel_states[srv]["error"] = None
                    try:
                        old_wv.Source = web_workspace_layout.System.Uri(new_url)
                    except Exception as err:
                        with self._lock:
                            self._panel_states[srv]["error"] = server_text(None, "web_url_move_failed", detail=err)
                else:
                    with self._lock:
                        self._panel_states[srv]["ready"] = False
                        self._panel_states[srv]["error"] = None

                    if old_wv is not None and container is not None:
                        try:
                            container.Controls.Remove(old_wv)
                            old_wv.Dispose()
                        except Exception as err:
                            logger.warning(f"Failed to dispose old WebView2 for {srv}: {err}")

                    if container is not None:
                        new_wv = web_workspace_layout.ec.WebView2()
                        new_wv.DefaultBackgroundColor = web_workspace_layout.Drawing.Color.FromArgb(*self._surface_rgb)
                        new_wv.AllowExternalDrop = False
                        props = web_workspace_layout.ec.CoreWebView2CreationProperties()
                        os.makedirs(str(new_profile), exist_ok=True)
                        props.UserDataFolder = str(new_profile)
                        props.IsInPrivateModeEnabled = False
                        new_wv.CreationProperties = props
                        new_wv.Dock = web_workspace_layout.WinForms.DockStyle.Fill
                        container.Controls.Add(new_wv)

                        self._hook_webview_events(new_wv, srv)
                        try:
                            new_wv.Source = web_workspace_layout.System.Uri(new_url)
                        except Exception as err:
                            with self._lock:
                                self._panel_states[srv]["error"] = server_text(None, "web_url_set_failed", detail=err)
                        entry["webview"] = new_wv
                        entry["profile"] = new_profile

            self._emit_state()

        def invoke_action():
            try:
                apply_native_urls()
            except Exception as err:
                with self._lock:
                    self._error = server_text(None, "web_url_change_failed", detail=err)
                self._emit_state()

        try:
            if hasattr(native, "InvokeRequired") and native.InvokeRequired:
                native.BeginInvoke(web_workspace_layout.System.Action(invoke_action))
            else:
                invoke_action()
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
            if form is None:
                return

            client_w = float(form.ClientSize.Width)
            client_h = float(form.ClientSize.Height)
            ratio_x = (client_w / vw) if client_w > 0 else 1.0
            ratio_y = (client_h / vh) if client_h > 0 else 1.0
            with self._lock:
                self._error = None
                surface_rgb = self._surface_rgb
            color = web_workspace_layout.Drawing.Color.FromArgb(*surface_rgb)
            for entry in self._native_panels.values():
                entry["container"].BackColor = color
                entry["webview"].DefaultBackgroundColor = color

            visible = sorted((p for p in panels if p["width"] > 0 and p["height"] > 0),
                             key=lambda p: p["x"])
            for srv in ALLOWED_SERVICES:
                cfg = next((p for p in panels if p["service"] == srv), None)
                if cfg is None or cfg["width"] <= 0 or cfg["height"] <= 0:
                    with self._lock:
                        self._panel_states[srv]["visible"] = False
                    if srv in self._native_panels:
                        container = self._native_panels[srv].get("container")
                        if container is not None:
                            container.Visible = False
                else:
                    native_x, native_y, native_w, native_h = calculate_native_bounds(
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

                    if srv not in self._native_panels:
                        container = web_workspace_layout.WinForms.Panel()
                        container.BackColor = color
                        container.Location = web_workspace_layout.Drawing.Point(native_x, native_y)
                        container.Size = web_workspace_layout.Drawing.Size(native_w, native_h)

                        wv = web_workspace_layout.ec.WebView2()
                        wv.AllowExternalDrop = False
                        props = web_workspace_layout.ec.CoreWebView2CreationProperties()
                        profile_path = str(self.get_profile_dir(srv))
                        os.makedirs(profile_path, exist_ok=True)
                        props.UserDataFolder = profile_path
                        props.IsInPrivateModeEnabled = False
                        wv.CreationProperties = props
                        wv.DefaultBackgroundColor = color

                        wv.Dock = web_workspace_layout.WinForms.DockStyle.Fill
                        container.Controls.Add(wv)

                        web_workspace_layout.apply_rounded_region(container, native_w, native_h, **corners)

                        form.Controls.Add(container)
                        container.BringToFront()
                        container.Visible = True

                        self._hook_webview_events(wv, srv)

                        self._native_panels[srv] = {
                            "container": container,
                            "webview": wv,
                            "profile": Path(profile_path),
                        }
                        url = self.navigation.urls.get(srv, DEFAULT_URLS[srv])
                        wv.Source = web_workspace_layout.System.Uri(url)
                    else:
                        entry = self._native_panels[srv]
                        container = entry.get("container")
                        if container is not None:
                            container.Location = web_workspace_layout.Drawing.Point(native_x, native_y)
                            container.Size = web_workspace_layout.Drawing.Size(native_w, native_h)
                            if moving and not clip_top:
                                container.Region = None
                                container.Visible = True
                            else:
                                web_workspace_layout.apply_rounded_region(container, native_w, native_h, **corners)
                                container.Visible = True
                                if not moving:
                                    container.BringToFront()

                    with self._lock:
                        self._panel_states[srv]["visible"] = True

            self._emit_state()

        def apply_layout():
            try:
                apply_native_layout()
            except Exception as err:
                with self._lock:
                    self._error = server_text(None, "web_layout_failed", detail=err)
                self._emit_state()

        if native and hasattr(native, "BeginInvoke") and hasattr(native, "InvokeRequired"):
            try:
                if native.InvokeRequired:
                    native.BeginInvoke(web_workspace_layout.System.Action(apply_layout))
                else:
                    apply_layout()
            except Exception as err:
                with self._lock:
                    self._error = server_text(None, "web_layout_request_failed", detail=err)
                self._emit_state()
                return {"ok": False, "error": self._error}
        else:
            return {"ok": False, "error": server_text(None, "web_control_unavailable")}

        return {"ok": True, "pending": True}

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            for srv in ALLOWED_SERVICES:
                self._panel_states[srv]["visible"] = False
                self._panel_states[srv]["ready"] = False

        native = getattr(self._window, "native", None) if self._window else None

        def dispose_controls() -> None:
            dispose_native_panels(native, self._native_panels)
            self._emit_state()

        if web_workspace_layout.WINFORMS_AVAILABLE and native and hasattr(native, "BeginInvoke") and hasattr(native, "InvokeRequired"):
            try:
                if native.InvokeRequired:
                    native.BeginInvoke(web_workspace_layout.System.Action(dispose_controls))
                else:
                    dispose_controls()
            except Exception:
                dispose_controls()
        else:
            dispose_controls()
