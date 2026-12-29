from __future__ import annotations

import os

from . import main_view_host, web_events_windows, web_popup, web_workspace_layout


def available():
    return web_workspace_layout.WINFORMS_AVAILABLE


def import_error():
    return web_workspace_layout.IMPORT_ERROR


def reachable(native):
    return native is not None and hasattr(native, "BeginInvoke") and hasattr(native, "InvokeRequired")


def run_on_ui(native, action):
    web_workspace_layout.run_on_ui_thread(native, action)


def viewport_ratios(form, width, height):
    return web_workspace_layout.viewport_ratios(form, width, height)


def hook(navigation, wv, service):
    web_events_windows.hook(navigation, wv, service)


def _create_panel(window, profile_dir):
    container = web_workspace_layout.WinForms.Panel()

    wv = main_view_host.base_webview2_class(web_workspace_layout.ec)()
    wv.AllowExternalDrop = True
    env, in_private = main_view_host.shared_environment(window)
    if env is None:
        props = web_workspace_layout.ec.CoreWebView2CreationProperties()
        profile_path = str(profile_dir())
        os.makedirs(profile_path, exist_ok=True)
        props.UserDataFolder = profile_path
        props.IsInPrivateModeEnabled = False
        wv.CreationProperties = props

    wv.Dock = web_workspace_layout.WinForms.DockStyle.Fill
    container.Controls.Add(wv)
    return {"container": container, "webview": wv, "environment": env, "in_private": in_private}


def start_with_environment(wv, entry, env, initial_url):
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


def _color(rgb):
    return web_workspace_layout.Drawing.Color.FromArgb(*rgb)


def _set_color(entry, color):
    container, webview = entry["container"], entry["webview"]
    if getattr(container, "BackColor", None) != color:
        container.BackColor = color
    if getattr(webview, "DefaultBackgroundColor", None) != color:
        webview.DefaultBackgroundColor = color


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


def show_panel(panels, service, form, *, window, profile_dir, bounds, corners, moving, rgb, hook, initial_url):
    color = _color(rgb)
    entry = panels.get(service)
    created = entry is None
    if created:
        entry = _create_panel(window, profile_dir)
    container, wv = entry["container"], entry["webview"]
    try:
        _set_color(entry, color)
        _place_panel(entry, bounds, corners, moving and not created)
        if created:
            form.Controls.Add(container)
            container.BringToFront()
        if not getattr(container, "Visible", False):
            container.Visible = True
        if not getattr(wv, "Visible", False):
            wv.Visible = True
        if created:
            hook(wv, service)
            panels[service] = entry
            url = initial_url()
            env = entry.get("environment")
            if env is not None and hasattr(wv, "EnsureCoreWebView2Async"):
                start_with_environment(wv, entry, env, url)
            else:
                wv.Source = web_workspace_layout.System.Uri(url)
    except Exception:
        if created:
            panels.pop(service, None)
            dispose_panels(form, {service: entry})
        raise
    return entry


def hide_panel(entry, rgb):
    _set_color(entry, _color(rgb))
    for control in (entry["webview"], entry["container"]):
        if control.Visible:
            control.Visible = False


def reorder_panels(form, entries):
    if not entries or not hasattr(form.Controls, "GetChildIndex"):
        return
    for index, entry in enumerate(reversed(entries)):
        container = entry["container"]
        if form.Controls.GetChildIndex(container) != index:
            form.Controls.SetChildIndex(container, index)


def load_url(entry, url):
    webview = entry["webview"]
    if getattr(webview, "CoreWebView2", None) is None and entry.get("environment") is not None:
        entry["pending_url"] = url
    else:
        webview.Source = web_workspace_layout.System.Uri(url)


def navigate_panel(entry, url, on_direct):
    wv = entry.get("webview") if entry else None
    core = getattr(wv, "CoreWebView2", None)
    if core is not None:
        on_direct()
        core.Navigate(url)
    elif wv is not None:
        if entry.get("environment") is not None:
            entry["pending_url"] = url
        else:
            on_direct()
            wv.Source = web_workspace_layout.System.Uri(url)


def move_history(entry, action):
    core = getattr(entry.get("webview") if entry else None, "CoreWebView2", None)
    if core is None:
        return
    if action == "back" and core.CanGoBack:
        core.GoBack()
    elif action == "forward" and core.CanGoForward:
        core.GoForward()
    elif action == "reload":
        core.Reload()


def release_panel(panels, service):
    entry = panels.get(service, {})
    wv = entry.get("webview")
    if wv is None:
        return
    core = getattr(wv, "CoreWebView2", None)
    if core is not None:
        core.Stop()
    container = entry["container"]
    container.Controls.Remove(wv)
    wv.Dispose()
    container.Dispose()
    panels.pop(service, None)


def dispose_panels(form, panels):
    web_workspace_layout.dispose_native_panels(form, panels)


def close_panels(form, panels, toast):
    if toast is not None:
        toast.close()
    web_popup.close_all_popups()
    dispose_panels(form, panels)
