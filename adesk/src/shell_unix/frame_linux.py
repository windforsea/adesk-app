from __future__ import annotations

import struct

GUI = "gtk"
PNG_MARK = b"\x89PNG"
TRACK_DELAY_MS = 400


def _kit():
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, GLib, Gtk
    return Gdk, GLib, Gtk


def _view(window):
    from webview.platforms import gtk
    return gtk.BrowserView.instances[window.uid].webview


def run_on_ui(job):
    _, GLib, _ = _kit()

    def run():
        job()
        return False

    GLib.idle_add(run)


def prepare(window):
    _, _, Gtk = _kit()
    view = _view(window)
    evaluate = view.evaluate_javascript
    view.evaluate_javascript = lambda length=-1, **options: evaluate(length=-1, **options)
    base = window.native.get_child()
    window.native.remove(base)
    overlay = Gtk.Overlay()
    overlay.add(base)
    window.native.add(overlay)
    overlay.show()


def guard_navigation(window, allowed):
    def decide(_view, decision, _kind):
        action = getattr(decision, "get_navigation_action", None)
        if action is None or allowed(action().get_request().get_uri()):
            return False
        decision.ignore()
        return True

    _view(window).connect("decide-policy", decide)


def largest_png(data):
    count, = struct.unpack_from("<H", data, 4)
    places = (struct.unpack_from("<II", data, 6 + 16 * index + 8) for index in range(count))
    images = (data[start:start + size] for size, start in places)
    return max((image for image in images if image.startswith(PNG_MARK)), key=len)


def set_icon(window, path):
    from gi.repository import GdkPixbuf
    loader = GdkPixbuf.PixbufLoader()
    loader.write(largest_png(path.read_bytes()))
    loader.close()
    window.native.set_icon(loader.get_pixbuf())


def set_zoom(window, scale):
    _view(window).set_zoom_level(scale)


def _release(window, pointer, x, y):
    Gdk, _, _ = _kit()
    view = _view(window)
    event = Gdk.Event.new(Gdk.EventType.BUTTON_RELEASE)
    event.window = view.get_window()
    event.button.button = 1
    event.button.state = Gdk.ModifierType.BUTTON1_MASK
    event.button.x_root, event.button.y_root = x, y
    event.set_device(pointer)
    view.event(event)


def _press(window):
    Gdk, _, Gtk = _kit()
    native = window.native
    pointer = native.get_display().get_default_seat().get_pointer()
    _, x, y = pointer.get_position()
    if not native.get_window().get_device_position(pointer)[3] & Gdk.ModifierType.BUTTON1_MASK:
        return None
    _release(window, pointer, x, y)
    return x, y, Gtk.get_current_event_time()


def begin_move(window):
    press = _press(window)
    if press:
        window.native.begin_move_drag(1, *press)


def begin_resize(window, direction):
    Gdk, _, _ = _kit()
    edges = Gdk.WindowEdge
    edge = dict(n=edges.NORTH, s=edges.SOUTH, e=edges.EAST, w=edges.WEST, ne=edges.NORTH_EAST,
                nw=edges.NORTH_WEST, se=edges.SOUTH_EAST, sw=edges.SOUTH_WEST)[direction]
    press = _press(window)
    if press:
        window.native.begin_resize_drag(edge, 1, *press)


def position_known(window):
    return "Wayland" not in type(window.native.get_display()).__name__


def read_bounds(window):
    left, top = window.native.get_position() if position_known(window) else (0, 0)
    width, height = window.native.get_size()
    return dict(x=left, y=top, width=width, height=height)


def place(window, bounds):
    window.native.resize(bounds["width"], bounds["height"])
    if position_known(window):
        window.native.move(bounds["x"], bounds["y"])


def work_areas(window):
    display = window.native.get_display()
    areas = (display.get_monitor(index).get_workarea() for index in range(display.get_n_monitors()))
    return [(area.x, area.y, area.width, area.height) for area in areas]


def is_maximized(window):
    return window.native.is_maximized()


def maximize(window):
    window.native.maximize()


def unmaximize(window, _normal):
    window.native.unmaximize()


def track(window, remember, changed):
    Gdk, GLib, _ = _kit()
    pending = []

    def keep():
        pending.clear()
        if window.native.get_window() is not None and not is_maximized(window):
            remember(read_bounds(window))
        return False

    def moved(*_):
        if pending:
            GLib.source_remove(pending.pop())
        pending.append(GLib.timeout_add(TRACK_DELAY_MS, keep))
        return False

    def state_changed(_native, event):
        if event.changed_mask & Gdk.WindowState.MAXIMIZED:
            changed(bool(event.new_window_state & Gdk.WindowState.MAXIMIZED))
        return False

    def focused(native, _event):
        native.set_urgency_hint(False)
        return False

    window.native.connect("configure-event", moved)
    window.native.connect("window-state-event", state_changed)
    window.native.connect("focus-in-event", focused)


def attach_close(window):
    pass


def is_foreground(window):
    return bool(window.native.is_active())


def flash(window):
    window.native.set_urgency_hint(True)


def activate(window):
    window.native.deiconify()
    window.native.present()
