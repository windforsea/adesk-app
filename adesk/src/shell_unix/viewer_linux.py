from __future__ import annotations

import json
from types import SimpleNamespace

SUPPORTED_MINOR = 40
FAILED_STATUS = 400


def _kit():
    import gi
    for name, version in (("Gtk", "3.0"), ("Gdk", "3.0"), ("WebKit2", "4.1")):
        gi.require_version(name, version)
    from gi.repository import Gdk, GLib, Gtk, WebKit2
    return SimpleNamespace(Gdk=Gdk, GLib=GLib, Gtk=Gtk, WebKit=WebKit2)


def supported():
    try:
        webkit = _kit().WebKit
    except (ImportError, ValueError):
        return False
    return (webkit.get_major_version(), webkit.get_minor_version()) >= (2, SUPPORTED_MINOR)


def area(native):
    box = native.get_child().get_allocation()
    return box.width, box.height


class Store:
    def __init__(self, folder=None):
        self.kit = _kit()
        self.viewers = {}
        webkit = self.kit.WebKit
        if folder is None:
            self.context = webkit.WebContext.new_ephemeral()
        else:
            folder.mkdir(parents=True, exist_ok=True)
            manager = webkit.WebsiteDataManager(base_data_directory=str(folder / "data"),
                                                base_cache_directory=str(folder / "cache"))
            self.context = webkit.WebContext.new_with_website_data_manager(manager)
            self.context.get_cookie_manager().set_persistent_storage(
                str(folder / "cookies.sqlite"), webkit.CookiePersistentStorage.SQLITE)
        self._watch = self.context.connect("download-started", self._download)

    def close(self):
        if self.context is not None:
            self.context.disconnect(self._watch)
            self.context = None

    def _download(self, _context, download):
        viewer = self.viewers.get(download.get_web_view())
        url = download.get_request().get_uri()
        download.cancel()
        if viewer is not None:
            viewer.events.download(url)


def compile_rules(folder, rules, done):
    kit = _kit()
    folder.mkdir(parents=True, exist_ok=True)
    filters = kit.WebKit.UserContentFilterStore.new(str(folder))

    def saved(store, result):
        try:
            done(store.save_finish(result), None)
        except kit.GLib.Error as err:
            done(None, err.message)

    filters.save("rules", kit.GLib.Bytes.new(json.dumps(rules).encode()), None, saved)


class Viewer:
    def __init__(self, store, events, rules=None):
        self.kit, self.store, self.events = store.kit, store, events
        self.box = self.window = None
        self._url = ""
        self._clip_top = 0
        self._outside = False
        self._moving = self._broken = self._stopped = False
        webkit = self.kit.WebKit
        self._content = webkit.UserContentManager()
        if rules is not None:
            self.set_rules(rules)
        self.view = webkit.WebView(web_context=store.context, user_content_manager=self._content)
        settings = self.view.get_settings()
        settings.set_enable_fullscreen(False)
        settings.set_javascript_can_open_windows_automatically(False)
        store.viewers[self.view] = self
        for name, handler in (("decide-policy", self._decide), ("create", self._create),
                              ("load-changed", self._load_changed), ("load-failed", self._load_failed),
                              ("notify::uri", self._moved), ("notify::is-loading", self._settled),
                              ("permission-request", self._deny), ("web-process-terminated", self._ended)):
            self.view.connect(name, handler)

    def set_rules(self, rules):
        self._content.remove_all_filters()
        self._content.add_filter(rules)

    def embed(self, native):
        self.box = self.kit.Gtk.Layout()
        self.box.set_halign(self.kit.Gtk.Align.START)
        self.box.set_valign(self.kit.Gtk.Align.START)
        self.box.put(self.view, 0, 0)
        self.box.connect("draw", self._draw)
        self.view.show()
        native.get_child().add_overlay(self.box)

    def open_window(self, title, size, minimum, closed):
        Gdk, Gtk = self.kit.Gdk, self.kit.Gtk
        self.window = Gtk.Window(title=title)
        monitor = Gdk.Display.get_default().get_monitor(0).get_workarea()
        width, height = (min(value, limit) for value, limit in zip(size, (monitor.width, monitor.height)))
        self.window.set_default_size(width, height)
        self.window.set_size_request(*(min(value, limit) for value, limit in zip(minimum, (width, height))))
        self.window.set_position(Gtk.WindowPosition.CENTER)
        self.window.add(self.view)
        self.window.connect("destroy", lambda *_: self._forget(closed))
        self.window.show_all()

    def set_title(self, title):
        self.window.set_title(title)

    def set_color(self, rgb):
        color = self.kit.Gdk.RGBA(*(channel / 255 for channel in rgb), 1)
        self.view.set_background_color(color)

    def place(self, bounds, clip_top=0, **_corners):
        left, top, width, height = bounds
        if top < 0:
            height += top
            clip_top = max(0, clip_top + top)
            top = 0
        self._outside = height <= 0
        if self._outside:
            self.hide()
            return
        self.box.set_margin_start(left)
        self.box.set_margin_top(top)
        self.box.set_size_request(width, height)
        self.view.set_size_request(width, height)
        if clip_top != self._clip_top:
            self._clip_top = clip_top
            self.box.queue_draw()

    def _draw(self, box, canvas):
        if not self._clip_top:
            return False
        size = box.get_allocation()
        canvas.push_group()
        box.propagate_draw(self.view, canvas)
        canvas.pop_group_to_source()
        canvas.rectangle(0, self._clip_top, size.width, max(0, size.height - self._clip_top))
        canvas.fill()
        return True

    def show(self):
        if not self._outside:
            self.box.show()

    def hide(self):
        self.box.hide()

    def open(self, url, _folder=None):
        self.view.load_uri(url)

    def back(self):
        self.view.go_back()

    def forward(self):
        self.view.go_forward()

    def reload(self):
        self.view.reload()

    def state(self):
        return dict(url=self._url, can_go_back=self.view.can_go_back(),
                    can_go_forward=self.view.can_go_forward())

    def _forget(self, closed=None):
        if self.view is None:
            return
        self.store.viewers.pop(self.view, None)
        self.box = self.view = self.window = self._content = None
        if closed is not None:
            closed()

    def dispose(self):
        if self.view is None:
            return
        self.view.stop_loading()
        top = self.window or self.box or self.view
        top.destroy()
        self._forget()

    def _decide(self, _view, decision, kind):
        kinds = self.kit.WebKit.PolicyDecisionType
        if kind == kinds.RESPONSE:
            return self._decide_response(decision)
        action = decision.get_navigation_action()
        url, user = action.get_request().get_uri(), action.is_user_gesture()
        if kind == kinds.NEW_WINDOW_ACTION:
            return False
        history = action.get_navigation_type() == self.kit.WebKit.NavigationType.BACK_FORWARD
        if self.events.decide(url, main=None, history=history, user=user):
            return False
        decision.ignore()
        return True

    def _decide_response(self, decision):
        response = decision.get_response()
        url = response.get_uri()
        main = decision.is_main_frame_main_resource()
        if main and not self.events.decide_page(url):
            decision.ignore()
            return True
        headers = response.get_http_headers()
        disposition = headers.get_one("Content-Disposition") if headers is not None else None
        attached = (disposition or "").strip().lower().startswith("attachment")
        if not attached and decision.is_mime_type_supported():
            return False
        decision.ignore()
        if response.get_status_code() >= FAILED_STATUS:
            if main:
                self._broken = True
                self.events.failed(f"HTTP {response.get_status_code()}", url)
        else:
            self.events.download(url)
        return True

    def _create(self, _view, action):
        self.events.new_window(action.get_request().get_uri(), action.is_user_gesture())
        return None

    def _load_changed(self, view, event):
        phases = self.kit.WebKit.LoadEvent
        if event == phases.STARTED:
            self._moving, self._broken, self._stopped = True, False, False
            self.events.started()
        elif event == phases.COMMITTED:
            self._moving = False
            self._url = view.get_uri() or ""
            self.events.moved()
        elif event == phases.FINISHED and not self._broken:
            self._moving = False
            self._url = view.get_uri() or self._url
            self.events.stopped() if self._stopped else self.events.finished()

    def _load_failed(self, _view, _event, url, error):
        webkit = self.kit.WebKit
        self._moving = False
        if (error.matches(webkit.NetworkError.quark(), webkit.NetworkError.CANCELLED)
                or error.matches(webkit.PolicyError.quark(), webkit.PolicyError.FRAME_LOAD_INTERRUPTED_BY_POLICY_CHANGE)):
            self._stopped = True
        elif not error.matches(webkit.PluginError.quark(), webkit.PluginError.WILL_HANDLE_LOAD):
            self._broken = True
            self.events.failed(error.message, url)
        return True

    def _moved(self, view, _property):
        if not self._moving and not view.is_loading() and view.get_uri():
            self._url = view.get_uri()
            self.events.moved()
            self.events.stopped()

    def _settled(self, view, prop):
        if view.get_uri() != self._url:
            self._moved(view, prop)

    def _deny(self, _view, request):
        request.deny()
        return True

    def _ended(self, _view, _reason):
        self._broken = True
        self.events.ended()
