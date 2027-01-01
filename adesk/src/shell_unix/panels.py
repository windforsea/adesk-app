from __future__ import annotations

import sys
import threading
from urllib.parse import urlsplit
from urllib.request import url2pathname

from ..fileio import resolve_in_root
from ..shell import external_open, web_popup
from ..texts import server_text

PROFILE = ("web-profiles", "unix-panels")
GOOGLE_HOST = "accounts.google.com"
GOOGLE_REJECTED = "/signin/rejected"


def load_viewer():
    if sys.platform == "darwin":
        from . import viewer_mac as viewer
    else:
        from . import viewer_linux as viewer
    return viewer


def is_google_rejected(url):
    parsed = urlsplit(url)
    return parsed.hostname == GOOGLE_HOST and GOOGLE_REJECTED in parsed.path


def inside_project(url, root):
    parsed = urlsplit(url)
    if parsed.scheme.lower() != "file":
        return True
    if parsed.netloc or not root:
        return False
    try:
        resolve_in_root(root, url2pathname(parsed.path))
    except (OSError, ValueError):
        return False
    return True


class PanelEvents:
    def __init__(self, navigation, viewer, service):
        self._navigation, self._viewer, self._service = navigation, viewer, service
        self._generation = navigation.generation
        self._warned = False
        self.blank = False
        self.failed_url = None

    def project_root(self):
        return self._navigation.project_root()

    def _live(self):
        return self._navigation.is_live(self._service, self._viewer, self._generation)

    def _publish(self, **values):
        if not self._live():
            return
        self._navigation.workspace.publish_panel(self._service, **values)

    def _tell(self, text):
        emit = self._navigation.workspace._emit
        if callable(emit):
            emit({"type": "ERROR", "error": text})

    def _allowed(self, url):
        return self._navigation.allowed(url) and inside_project(url, self.project_root())

    def _from_web(self):
        return urlsplit(self._viewer.state()["url"]).scheme.lower() in ("http", "https")

    def _hand_over(self, url):
        def run():
            try:
                external_open.open_url(url)
            except Exception as err:
                self._tell(str(err))

        threading.Thread(target=run, daemon=True, name="web-panel-external").start()

    def refuse(self, url):
        self._navigation.host_file_navigation = False
        inside = inside_project(url, self.project_root())
        self._publish(error=server_text(None, "web_navigation_blocked" if inside else "web_url_outside_project"),
                      loading=False, policy_rejected=inside)

    def decide(self, url, main, history, user):
        if not self._live():
            return False
        if main is False:
            in_frame = web_popup.frame_allowed(url, self._allowed)
            if not in_frame:
                web_popup.log_blocked_frame(url)
                self._publish(error=server_text(None, "web_frame_blocked"), policy_rejected=True)
            return in_frame
        navigation, from_web = self._navigation, self._from_web()
        verdict = navigation.check_navigation(url, from_web, history)
        if verdict == "dropped":
            return False
        if verdict == "allow":
            if inside_project(url, self.project_root()):
                return True
        elif main is None and web_popup.frame_allowed(url, self._allowed):
            return True
        elif navigation.open_elsewhere(url, self._service, from_web):
            return False
        self.refuse(url)
        return False

    def decide_page(self, url):
        if self._allowed(url) or url in ("", "about:blank"):
            return True
        self.refuse(url)
        return False

    def new_window(self, url, user):
        if not self._live():
            return
        navigation, from_web = self._navigation, self._from_web()
        verdict = navigation.check_new_window(url or "about:blank", from_web)
        if verdict == "open":
            self._hand_over(url)
        elif verdict == "file" and self._service == "chatgpt":
            if inside_project(url, self.project_root()):
                navigation.host_file_navigation = True
                self._viewer.open(url, self.project_root())
            else:
                self.refuse(url)
        elif verdict == "file":
            navigation.request_viewer(url)
        elif verdict == "page":
            self._tell(server_text(None, "web_new_window_unhandled"))
        elif not navigation.open_elsewhere(url, self._service, from_web):
            self._publish(error=server_text(None, "web_new_window_blocked"))

    def download(self, url):
        if not self._live():
            return
        navigation = self._navigation
        scheme = urlsplit(url).scheme.lower()
        if navigation.is_local_media(url):
            self._show_failure(server_text(None, "web_media_failed"), media_error=True)
            return
        if scheme in ("http", "https") and navigation.allowed(url):
            self._hand_over(url)
        elif scheme in ("blob", "data"):
            self._tell(server_text(None, "web_download_unhandled"))
        elif not navigation.reveal_local_file(url, self._from_web()):
            self._show_failure(server_text(None, "web_download_blocked"))
            return
        self.stopped()

    def _show_failure(self, text, url=None, **values):
        if not self._live():
            return
        self.blank = True
        self.failed_url = url
        self._viewer.hide()
        self._publish(ready=False, loading=False, error=text, **values)

    def started(self):
        if not self._live():
            return
        if self.blank:
            self.blank = False
            self.failed_url = None
            if self._navigation.workspace._panel_states[self._service]["visible"]:
                self._viewer.show()
        self._publish(ready=False, loading=True, error=None, media_error=False, policy_rejected=False)

    def moved(self):
        state = self._viewer.state()
        if not self._live() or not self._navigation.record_address(self._service, state["url"]):
            return
        self._publish(url=state["url"], can_go_back=state["can_go_back"], can_go_forward=state["can_go_forward"])
        rejected = is_google_rejected(state["url"])
        if rejected and not self._warned:
            self._tell(server_text(None, "web_google_rejected"))
        self._warned = rejected

    def finished(self):
        self.moved()
        if self._live() and self._service == "chatgpt":
            self._navigation.state.remember(self._viewer.state()["url"])
        self._publish(ready=True, loading=False)

    def stopped(self):
        if not self.blank:
            self._publish(ready=True, loading=False)

    def failed(self, reason, url):
        self._show_failure(server_text(None, "web_load_failed", status=reason),
                           url or self._navigation.urls.get(self._service))

    def retry(self, entry, load_url):
        url = self.failed_url
        if not self.blank or not url or not self._live():
            return False
        if not self._allowed(url):
            self.refuse(url)
            return True
        is_file = urlsplit(url).scheme == "file"
        if is_file:
            self._navigation.host_file_navigation = True
        try:
            load_url(entry, url)
        except Exception:
            if is_file:
                self._navigation.host_file_navigation = False
            raise
        return True

    def ended(self):
        self._show_failure(server_text(None, "web_process_ended"))


class UnixPanels:
    def __init__(self, data_dir, frame, viewer=None):
        self._folder = data_dir.joinpath(*PROFILE)
        self._frame = frame
        self._viewer = viewer or load_viewer()
        self._store = None

    def available(self):
        return self._viewer.supported()

    def import_error(self):
        return None

    def reachable(self, native):
        return native is not None

    def run_on_ui(self, _native, action):
        self._frame.run_on_ui(action)

    def viewport_ratios(self, native, width, height):
        wide, tall = self._viewer.area(native)
        return wide / width if wide > 0 else 1.0, tall / height if tall > 0 else 1.0

    def hook(self, navigation, viewer, service):
        viewer.events = PanelEvents(navigation, viewer, service)

    def show_panel(self, panels, service, form, *, bounds, corners, rgb, hook, initial_url, moving, window,
                   profile_dir):
        entry = panels.get(service)
        created = entry is None
        if created:
            if self._store is None:
                self._store = self._viewer.Store(self._folder)
            entry = dict(webview=self._viewer.Viewer(self._store, None))
        viewer = entry["webview"]
        try:
            if created:
                viewer.embed(form)
            viewer.set_color(rgb)
            viewer.place(bounds, **corners)
            reopened = entry.pop("hidden", False)
            if created or not viewer.events.blank:
                viewer.show()
            elif reopened:
                viewer.events.retry(entry, self.load_url)
            if created:
                panels[service] = entry
                hook(viewer, service)
                self.load_url(entry, initial_url())
        except Exception:
            if created:
                panels.pop(service, None)
                viewer.dispose()
            raise
        return entry

    def hide_panel(self, entry, _rgb):
        entry["hidden"] = True
        entry["webview"].hide()

    def reorder_panels(self, _form, _entries):
        pass

    def load_url(self, entry, url):
        viewer = entry["webview"]
        viewer.events.failed_url = None
        root = viewer.events.project_root()
        if inside_project(url, root):
            viewer.open(url, root)
        else:
            self._frame.run_on_ui(lambda: viewer.events.refuse(url))

    def navigate_panel(self, entry, url, on_direct):
        if entry:
            on_direct()
            self.load_url(entry, url)

    def move_history(self, entry, action):
        if entry:
            viewer = entry["webview"]
            if action == "reload" and viewer.events.retry(entry, self.load_url):
                return
            getattr(viewer, action)()

    def release_panel(self, panels, service):
        entry = panels.pop(service, None)
        if entry:
            entry["webview"].dispose()

    def dispose_panels(self, _form, panels):
        for service in list(panels):
            self.release_panel(panels, service)

    def close_panels(self, form, panels):
        self.dispose_panels(form, panels)
