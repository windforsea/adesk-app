# -*- coding: utf-8 -*-
from __future__ import annotations

from ..texts import server_text
import ctypes
import logging
from pathlib import Path
import sys
from typing import Any, Callable, Dict, Optional

from ..storage.store import normalize_web_urls
from ..storage.store_settings import is_finite_number as _is_finite_number

logger = logging.getLogger(__name__)

ALLOWED_SERVICES = ("chatgpt", "gemini")
DEFAULT_SURFACE_RGB = (255, 255, 255)
DEFAULT_URLS = {
    "chatgpt": "https://chatgpt.com/",
    "gemini": "https://gemini.google.com/app",
}

System = WinForms = Drawing = Drawing2D = ec = None
PermissionKind = PermissionState = None
WINFORMS_AVAILABLE = False
_IMPORT_ERROR: Optional[str] = None

if sys.platform == "win32":
    try:
        import clr
        clr.AddReference("System.Windows.Forms")
        clr.AddReference("System.Drawing")
        clr.AddReference("System")
        import System
        import System.Windows.Forms as WinForms
        import System.Drawing as Drawing
        import System.Drawing.Drawing2D as Drawing2D
        import webview.platforms.edgechromium as ec
        from Microsoft.Web.WebView2.Core import (
            CoreWebView2PermissionKind as PermissionKind,
            CoreWebView2PermissionState as PermissionState,
        )
        WINFORMS_AVAILABLE = True
    except Exception as err:
        WINFORMS_AVAILABLE = False
        _IMPORT_ERROR = str(err)
else:
    _IMPORT_ERROR = f"Platform {sys.platform} is not supported"


class _Rect(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class _MonitorInfo(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_ulong), ("rcMonitor", _Rect), ("rcWork", _Rect), ("dwFlags", ctypes.c_ulong)]


class _WindowPos(ctypes.Structure):
    _fields_ = [
        ("hwnd", ctypes.c_void_p), ("hwndInsertAfter", ctypes.c_void_p),
        ("x", ctypes.c_int), ("y", ctypes.c_int), ("cx", ctypes.c_int), ("cy", ctypes.c_int),
        ("flags", ctypes.c_uint),
    ]


def _monitor_info(user32: Any, rect: _Rect, flags: int) -> Optional[_MonitorInfo]:
    monitor = user32.MonitorFromRect(ctypes.byref(rect), flags)
    if not monitor:
        return None
    info = _MonitorInfo()
    info.cbSize = ctypes.sizeof(_MonitorInfo)
    if not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        return None
    return info


def _bind_monitor_api(user32: Any) -> None:
    from ctypes import wintypes
    user32.MonitorFromRect.argtypes = [ctypes.POINTER(_Rect), wintypes.DWORD]
    user32.MonitorFromRect.restype = ctypes.c_void_p
    user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_MonitorInfo)]
    user32.GetMonitorInfoW.restype = wintypes.BOOL


def fit_maximized_to_monitor(user32: Any, handle: Any, lparam: int) -> None:
    if not user32.IsZoomed(handle):
        return
    pos = _WindowPos.from_address(lparam)
    if pos.flags & 0x3 == 0x3:
        return
    left, top, width, height = pos.x, pos.y, pos.cx, pos.cy
    if pos.flags & 0x3:
        current = _Rect()
        user32.GetWindowRect(handle, ctypes.byref(current))
        if pos.flags & 0x2:
            left, top = current.left, current.top
        if pos.flags & 0x1:
            width, height = current.right - current.left, current.bottom - current.top
    target = _Rect(left, top, left + width, top + height)
    info = _monitor_info(user32, target, 2)
    if info is None:
        return
    work = info.rcWork
    pos.x, pos.y = work.left, work.top
    pos.cx, pos.cy = work.right - work.left, work.bottom - work.top
    pos.flags &= ~0x3


class _Point(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _WindowPlacement(ctypes.Structure):
    _fields_ = [
        ("length", ctypes.c_uint), ("flags", ctypes.c_uint), ("showCmd", ctypes.c_uint),
        ("ptMinPosition", _Point), ("ptMaxPosition", _Point), ("rcNormalPosition", _Rect),
    ]


WINDOW_MIN_VISIBLE = (100, 50)


def read_window_placement(user32: Any, handle: Any) -> Optional[Dict[str, Any]]:
    placement = _WindowPlacement()
    placement.length = ctypes.sizeof(_WindowPlacement)
    if not user32.GetWindowPlacement(handle, ctypes.byref(placement)):
        return None
    rect = placement.rcNormalPosition
    minimized = placement.showCmd in (2, 6, 7)
    maximized = placement.showCmd == 3 or (minimized and bool(placement.flags & 0x2))
    return {"x": rect.left, "y": rect.top, "width": rect.right - rect.left,
            "height": rect.bottom - rect.top, "maximized": maximized}


def valid_window_bounds(value: Any) -> bool:
    if not isinstance(value, dict) or type(value.get("maximized")) is not bool:
        return False
    if any(type(value.get(key)) is not int for key in ("x", "y", "width", "height")):
        return False
    return value["width"] >= WINDOW_MIN_VISIBLE[0] and value["height"] >= WINDOW_MIN_VISIBLE[1]


def window_bounds_visible(user32: Any, bounds: Dict[str, Any]) -> bool:
    rect = _Rect(bounds["x"], bounds["y"], bounds["x"] + bounds["width"], bounds["y"] + bounds["height"])
    info = _monitor_info(user32, rect, 0)
    if info is None:
        return False
    work = info.rcWork
    mon = info.rcMonitor
    offset_x = work.left - mon.left
    offset_y = work.top - mon.top
    shifted = _Rect(
        rect.left + offset_x,
        rect.top + offset_y,
        rect.right + offset_x,
        rect.bottom + offset_y,
    )
    overlap_w = min(shifted.right, work.right) - max(shifted.left, work.left)
    overlap_h = min(shifted.bottom, work.bottom) - max(shifted.top, work.top)
    return overlap_w >= WINDOW_MIN_VISIBLE[0] and overlap_h >= WINDOW_MIN_VISIBLE[1]


def apply_window_placement(user32: Any, handle: Any, bounds: Dict[str, Any]) -> bool:
    if not valid_window_bounds(bounds) or not window_bounds_visible(user32, bounds):
        return False
    placement = _WindowPlacement()
    placement.length = ctypes.sizeof(_WindowPlacement)
    placement.showCmd = 0
    placement.rcNormalPosition = _Rect(bounds["x"], bounds["y"], bounds["x"] + bounds["width"],
                                       bounds["y"] + bounds["height"])
    return bool(user32.SetWindowPlacement(handle, ctypes.byref(placement)))


def _placement_user32():
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    user32.GetWindowPlacement.argtypes = [wintypes.HWND, ctypes.POINTER(_WindowPlacement)]
    user32.GetWindowPlacement.restype = wintypes.BOOL
    user32.SetWindowPlacement.argtypes = [wintypes.HWND, ctypes.POINTER(_WindowPlacement)]
    user32.SetWindowPlacement.restype = wintypes.BOOL
    _bind_monitor_api(user32)
    return user32


def capture_window_bounds(window) -> Optional[Dict[str, Any]]:
    if sys.platform != "win32":
        return None
    hwnd = int(window.native.Handle.ToInt64())
    return read_window_placement(_placement_user32(), hwnd)


def restore_window_bounds(window, bounds: Any) -> bool:
    if sys.platform != "win32" or not WINFORMS_AVAILABLE or not valid_window_bounds(bounds):
        return False
    hwnd = int(window.native.Handle.ToInt64())
    if not apply_window_placement(_placement_user32(), hwnd, bounds):
        return False
    window.native.StartPosition = WinForms.FormStartPosition.Manual
    return True


def configure_native_frame(window):
    if sys.platform != "win32":
        return
    from ctypes import wintypes
    from System import Action

    def configure():
        user32 = ctypes.windll.user32
        hwnd = int(window.native.Handle.ToInt64())
        proc_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        set_long = user32.SetWindowLongPtrW
        set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        set_long.restype = ctypes.c_ssize_t
        call_proc = user32.CallWindowProcW
        call_proc.argtypes = [ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        call_proc.restype = ctypes.c_ssize_t
        _bind_monitor_api(user32)

        def wnd_proc(handle, message, wparam, lparam):
            if message == 0x83:
                return 0
            if message == 0x46:
                result = call_proc(old_proc, handle, message, wparam, lparam)
                fit_maximized_to_monitor(user32, handle, lparam)
                return result
            if message == 0x84 and not user32.IsZoomed(handle):
                rect = wintypes.RECT()
                user32.GetWindowRect(wintypes.HWND(handle), ctypes.byref(rect))
                x, y = ctypes.c_short(lparam & 0xffff).value, ctypes.c_short((lparam >> 16) & 0xffff).value
                edge = max(6, round(6 * window.native.DeviceDpi / 96))
                left, right = x < rect.left + edge, x >= rect.right - edge
                top, bottom = y < rect.top + edge, y >= rect.bottom - edge
                hit = (13 if left else 14 if right else 12) if top else (16 if left else 17 if right else 15) if bottom else 10 if left else 11 if right else 0
                if hit:
                    return hit
            return call_proc(old_proc, handle, message, wparam, lparam)

        window._native_frame_callback = proc_type(wnd_proc)
        old_proc = set_long(hwnd, -4, ctypes.cast(window._native_frame_callback, ctypes.c_void_p).value)
        style = user32.GetWindowLongW(wintypes.HWND(hwnd), -16)
        set_long(hwnd, -16, style | 0x00040000 | 0x00020000 | 0x00010000)
        user32.SetWindowPos(wintypes.HWND(hwnd), None, 0, 0, 0, 0, 0x27)

        send_message = user32.SendMessageW
        send_message.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        send_message.restype = ctypes.c_ssize_t
        hits = dict(w=10, e=11, n=12, nw=13, ne=14, s=15, sw=16, se=17)

        def begin_resize(direction):
            def resize():
                user32.ReleaseCapture()
                send_message(hwnd, 0xA1, hits[direction], 0)
            window.native.BeginInvoke(Action(resize))

        window._begin_resize = begin_resize

        def begin_move():
            def move():
                user32.ReleaseCapture()
                send_message(hwnd, 0xA1, 2, 0)
            window.native.BeginInvoke(Action(move))

        window._begin_move = begin_move

    window.native.Invoke(Action(configure))


def validate_web_url(raw_url: Any) -> tuple[bool, Optional[str], Optional[str]]:
    if not isinstance(raw_url, str):
        return False, None, server_text(None, "web_url_text")
    if not raw_url.strip():
        return False, None, server_text(None, "web_url_empty")
    try:
        cleaned = normalize_web_urls({"left": raw_url})["left"]
    except ValueError as exc:
        return False, None, str(exc)
    return True, cleaned, None


def validate_viewport(viewport: Any) -> Optional[str]:
    if not isinstance(viewport, dict):
        return "viewport must be a dictionary"
    vw = viewport.get("width")
    vh = viewport.get("height")
    if not _is_finite_number(vw):
        return "viewport width must be a finite number"
    if not _is_finite_number(vh):
        return "viewport height must be a finite number"
    if vw <= 0 or vh <= 0:
        return "viewport width and height must be positive numbers"
    return None


def viewport_ratios(form: Any, vw: float, vh: float) -> tuple[float, float]:
    client_w = float(form.ClientSize.Width)
    client_h = float(form.ClientSize.Height)
    return (client_w / vw) if client_w > 0 else 1.0, (client_h / vh) if client_h > 0 else 1.0


def validate_layout_payload(payload: Any) -> tuple[bool, Optional[str]]:
    if not isinstance(payload, dict):
        return False, "payload must be a dictionary"

    for key in payload.keys():
        if key not in ("viewport", "panels", "moving", "surface_rgb"):
            return False, f"unexpected payload property: {key}"

    if "surface_rgb" in payload:
        rgb = payload["surface_rgb"]
        if not isinstance(rgb, list) or len(rgb) != 3 or any(
            type(channel) is not int or not 0 <= channel <= 255 for channel in rgb
        ):
            return False, "surface_rgb must contain exactly three integer RGB channels (0..255)"

    vp_err = validate_viewport(payload.get("viewport"))
    if vp_err is not None:
        return False, vp_err

    viewport = payload["viewport"]
    vw = viewport["width"]
    vh = viewport["height"]

    if not isinstance(payload.get("moving", False), bool):
        return False, "moving must be a boolean"
    moving = bool(payload.get("moving", False))

    panels = payload.get("panels")
    if not isinstance(panels, list):
        return False, "panels must be a list"

    if len(panels) > 2:
        return False, "maximum of 2 panels allowed"

    seen = set()
    for p in panels:
        if not isinstance(p, dict):
            return False, "each panel must be a dictionary"

        for key in p.keys():
            if key not in ("service", "x", "y", "width", "height", "clip_top"):
                return False, f"unexpected panel property: {key}"

        srv = p.get("service")
        if not isinstance(srv, str) or srv not in ALLOWED_SERVICES:
            return False, f"invalid or unsupported service: {srv}"
        if srv in seen:
            return False, f"duplicate service: {srv}"
        seen.add(srv)

        for coord in ("x", "y", "width", "height"):
            val = p.get(coord)
            if not _is_finite_number(val):
                return False, f"panel {coord} must be a finite number"

        w = p["width"]
        h = p["height"]
        if w < 0 or h < 0:
            return False, "panel width and height cannot be negative"
        if "clip_top" in p and (not _is_finite_number(p["clip_top"]) or not 0 <= p["clip_top"] <= h):
            return False, "panel clip_top must be within panel height"

        x = p["x"]
        y = p["y"]
        if x < 0 or (y < 0 and not moving) or (x + w) > (vw + 1e-4) or (y + h) > (vh + 1e-4):
            return False, "panel bounds exceed viewport"

    return True, None


def calculate_native_bounds(
    x: float, y: float, width: float, height: float, ratio_x: float = 1.0, ratio_y: float = 1.0
) -> tuple[int, int, int, int]:
    left = int(round(x * ratio_x))
    right = int(round((x + width) * ratio_x))
    top = int(round(y * ratio_y))
    bottom = int(round((y + height) * ratio_y))

    native_x = left
    native_y = top
    native_w = max(0, right - left)
    native_h = max(0, bottom - top)
    return native_x, native_y, native_w, native_h


def apply_rounded_region(
    control: Any, width: int, height: int, radius: int = 16,
    round_left: bool = True, round_right: bool = True,
    clip_top: int = 0,
) -> None:
    if not WINFORMS_AVAILABLE or control is None:
        return
    try:
        if width <= 0 or height <= 0:
            return
        path = Drawing2D.GraphicsPath()
        d = min(radius * 2, width, height)
        rect = Drawing.Rectangle(0, 0, width, height)
        if d <= 0:
            path.AddRectangle(rect)
        else:
            path.AddLine(rect.X, rect.Y, rect.Right, rect.Y)
            if round_right:
                path.AddArc(rect.Right - d, rect.Bottom - d, d, d, 0, 90)
            else:
                path.AddLine(rect.Right, rect.Y, rect.Right, rect.Bottom)
            if round_left:
                path.AddArc(rect.X, rect.Bottom - d, d, d, 90, 90)
            else:
                path.AddLine(rect.Right - (d / 2 if round_right else 0), rect.Bottom, rect.X, rect.Bottom)
                path.AddLine(rect.X, rect.Bottom, rect.X, rect.Y)
            path.CloseFigure()
        old_region = control.Region
        region = Drawing.Region(path)
        if clip_top > 0:
            region.Intersect(Drawing.Rectangle(0, clip_top, width, max(0, height - clip_top)))
        control.Region = region
        path.Dispose()
        if old_region is not None:
            old_region.Dispose()
    except Exception as err:
        logger.warning(f"Failed to apply rounded region: {err}")
        raise


def shared_profile_dir(data_dir: Path) -> Path:
    root = data_dir / "web-profiles"
    shared = root / "shared"
    legacy = root / "gemini"
    if not shared.exists() and legacy.is_dir():
        try:
            legacy.rename(shared)
        except OSError as err:
            logger.warning(f"Failed to move legacy web profile: {err}")
    return shared


def on_task_done(task: Any, callback: Any) -> None:
    from System.Threading.Tasks import Task, TaskScheduler
    task.ContinueWith(System.Action[Task](lambda _: callback()), TaskScheduler.FromCurrentSynchronizationContext())


def run_on_ui_thread(native: Any, action: Callable[[], None]) -> None:
    if getattr(native, "InvokeRequired", False) and hasattr(native, "BeginInvoke"):
        native.BeginInvoke(System.Action(action))
    else:
        action()


def ensure_core_webview(wv: Any, environment: Any, in_private: bool) -> None:
    if hasattr(environment, "CreateCoreWebView2ControllerOptions"):
        options = environment.CreateCoreWebView2ControllerOptions()
        options.IsInPrivateModeEnabled = bool(in_private)
        wv.EnsureCoreWebView2Async(environment, options)
    else:
        wv.EnsureCoreWebView2Async(environment)


def hide_webview_container(container: Any, wv: Any) -> None:
    if wv is not None:
        wv.Visible = False
    if container is not None:
        container.Enabled = False
        container.Visible = False


def dispose_webview_container(owner: Any, container: Any, wv: Any) -> None:
    if wv is not None:
        try:
            wv.Dispose()
        except Exception:
            pass
    if container is not None:
        try:
            if owner is not None and hasattr(owner, "Controls"):
                owner.Controls.Remove(container)
            container.Dispose()
        except Exception:
            pass


def dispose_native_panels(native: Any, native_panels: Dict[str, Dict[str, Any]]) -> None:
    for entry in list(native_panels.values()):
        dispose_webview_container(native, entry.get("container"), entry.get("webview"))
    native_panels.clear()
