from __future__ import annotations

from ..texts import server_text
import threading
import re
from urllib.parse import unquote, urlsplit

from . import external_open, web_popup, web_workspace_layout
from .artifact_preview import local_view_kind, resolve_target
from .web_workspace_state import WebWorkspaceState

def _file_url_path(parsed):
    path = parsed.path
    return path[1:] if re.match(r"^/[A-Za-z](?::|%3[Aa])", path) else path


def _local_file_path(parsed, *, decode=True, lower_scheme=True):
    scheme = parsed.scheme.lower() if lower_scheme else parsed.scheme
    if scheme != "file" or parsed.netloc:
        return None
    path = _file_url_path(parsed)
    return unquote(path) if decode else path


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
        self.workspace.engine.release_panel(self.workspace._native_panels, "chatgpt")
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
            ws.engine.run_on_ui(native, action)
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

                    def direct():
                        nonlocal set_host_file
                        self.host_file_navigation = set_host_file = is_file

                    ws.engine.navigate_panel(entry, url, direct)
                    with ws._lock:
                        ws._panel_states["chatgpt"].update(url=url, ready=False, loading=True, error=None, media_error=False, policy_rejected=False)
                    ws._emit_state()
                else:
                    ws.engine.move_history(entry, action)
            except Exception as exc:
                if set_host_file:
                    self.host_file_navigation = False
                with ws._lock:
                    ws._panel_states["chatgpt"].update(error=server_text(None, "web_navigation_failed", detail=exc), loading=False)
                ws._emit_state()

        result = self._dispatch(apply)
        return dict(result, target=target) if target else result

    def is_live(self, service, wv, generation):
        ws = self.workspace
        return (not ws._closed and ws._native_panels.get(service, {}).get("webview") is wv
                and (service != "chatgpt" or (generation == self.generation
                                              and self.root == self.project_root())))

    def record_address(self, service, url):
        if not self.allowed(url):
            return False
        if len(url) <= external_open.MAX_URL_CHARS:
            self.urls[service] = url
        state = self.workspace._panel_states[service]
        if service == "chatgpt" and state.get("ready") and not state.get("loading"):
            self.state.remember(url)
        return True

    def is_local_media(self, url):
        return self._local_file_kind(urlsplit(url)) in ("audio", "video")

    def check_navigation(self, url, from_web_page, back_or_forward):
        if url.lower().startswith("file:"):
            requested, self.host_file_navigation = self.host_file_navigation, False
            if not requested and from_web_page and not back_or_forward:
                return "dropped"
        return "allow" if self.allowed(url) else "blocked"

    def check_new_window(self, url, from_web_page):
        page_window = web_popup.page_window_allowed(url, from_web_page, self.allowed)
        if not page_window and not self.allowed(url):
            return "blocked"
        if urlsplit(url).scheme.lower() == "file":
            return "file"
        return "page" if page_window else "open"

    def request_viewer(self, url):
        if callable(self.workspace._emit):
            self.workspace._emit({"type": "WEB_OPEN_REQUEST", "url": _file_url_path(urlsplit(url))})

    def open_elsewhere(self, url, service, from_web_page):
        return self._open_text_document(url, service) or self.reveal_local_file(url, from_web_page)

    def _open_text_document(self, url, service):
        ws = self.workspace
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

    def reveal_local_file(self, url, from_web_page):
        if from_web_page:
            return False
        try:
            path = _local_file_path(urlsplit(url))
            if path is None:
                return False
            external_open.reveal_path(path, self.project_root())
        except (OSError, ValueError, RuntimeError):
            return False
        return True
