from __future__ import annotations

from functools import cache
import json
from urllib.parse import quote, urlsplit
import uuid

CANCEL, ALLOW = 0, 1
DENY = 2
FAILED_STATUS = 400
BACK_FORWARD = 2
LINK_ACTIVATED = 0
OBSERVED = ("URL", "loading")
CANCELLED = ("NSURLErrorDomain", -999)
INTERRUPTED = ("WebKitErrorDomain", 102)
HANDLED = ("WebKitErrorDomain", 204)


def supported():
    try:
        import WebKit
    except ImportError:
        return False
    return hasattr(WebKit.WKWebsiteDataStore, "dataStoreForIdentifier_")


def area(native):
    size = native.contentView().bounds().size
    return size.width, size.height


def ascii_url(url):
    parsed = urlsplit(url)
    host = parsed.netloc if parsed.netloc.isascii() else parsed.netloc.encode("idna").decode("ascii")
    return quote(parsed._replace(netloc=host).geturl(), safe="%/:=&?~#+!$,;'@()*[]")


def _text(address):
    return "" if address is None else str(address.absoluteString())


class Store:
    def __init__(self, folder=None):
        import Foundation
        import WebKit
        if folder is None:
            self.data = WebKit.WKWebsiteDataStore.nonPersistentDataStore()
            return
        marker = folder / "store-id"
        if not marker.is_file():
            folder.mkdir(parents=True, exist_ok=True)
            marker.write_text(str(uuid.uuid4()), encoding="utf-8")
        identifier = Foundation.NSUUID.alloc().initWithUUIDString_(marker.read_text(encoding="utf-8").strip())
        self.data = WebKit.WKWebsiteDataStore.dataStoreForIdentifier_(identifier)

    def close(self):
        self.data = None


def compile_rules(_folder, rules, done):
    import WebKit

    def compiled(found, error):
        done(found, None if error is None else str(error.localizedDescription()))

    WebKit.WKContentRuleListStore.defaultStore() \
        .compileContentRuleListForIdentifier_encodedContentRuleList_completionHandler_(
            "adesk-remote", json.dumps(rules), compiled)


@cache
def _delegate_class():
    import Foundation

    class ViewerDelegate(Foundation.NSObject):
        def webView_decidePolicyForNavigationAction_decisionHandler_(self, _view, action, handler):
            handler(ALLOW if self.viewer.decide(action) else CANCEL)

        def webView_decidePolicyForNavigationResponse_decisionHandler_(self, _view, answer, handler):
            handler(ALLOW if self.viewer.decide_response(answer) else CANCEL)

        def webView_didStartProvisionalNavigation_(self, _view, _navigation):
            self.viewer.started()

        def webView_didCommitNavigation_(self, _view, _navigation):
            self.viewer.committed()

        def webView_didFinishNavigation_(self, _view, _navigation):
            self.viewer.finished()

        def webView_didFailProvisionalNavigation_withError_(self, _view, _navigation, error):
            self.viewer.failed(error)

        def webView_didFailNavigation_withError_(self, _view, _navigation, error):
            self.viewer.failed(error)

        def webViewWebContentProcessDidTerminate_(self, _view):
            self.viewer.events.ended()

        def webView_createWebViewWithConfiguration_forNavigationAction_windowFeatures_(
                self, _view, _config, action, _features):
            self.viewer.events.new_window(_text(action.request().URL()), True)
            return None

        def webView_requestMediaCapturePermissionForOrigin_initiatedByFrame_type_decisionHandler_(
                self, _view, _origin, _frame, _kind, handler):
            handler(DENY)

        def webView_runOpenPanelWithParameters_initiatedByFrame_completionHandler_(
                self, _view, parameters, _frame, handler):
            urls = None
            try:
                if self.viewer is not None and self.viewer.window is not None:
                    import AppKit
                    panel = AppKit.NSOpenPanel.openPanel()
                    panel.setAllowsMultipleSelection_(parameters.allowsMultipleSelection())
                    if panel.runModal() == AppKit.NSModalResponseOK:
                        urls = panel.URLs()
            except Exception:
                urls = None
            handler(urls)

        def webView_runJavaScriptAlertPanelWithMessage_initiatedByFrame_completionHandler_(
                self, _view, message, _frame, handler):
            try:
                if self.viewer is not None and self.viewer.window is not None:
                    import AppKit
                    alert = AppKit.NSAlert.alloc().init()
                    alert.setMessageText_(message)
                    alert.runModal()
            except Exception:
                pass
            handler()

        def observeValueForKeyPath_ofObject_change_context_(self, path, _view, _change, _context):
            if path == "loading":
                self.viewer.settled()
            else:
                self.viewer.address_changed()

        def windowWillClose_(self, _notice):
            self.viewer.forget()

    return ViewerDelegate


class Viewer:
    def __init__(self, store, events, rules=None):
        import AppKit
        import WebKit
        self.events = events
        self.box = self.window = self._closed = None
        self._url = ""
        self._moving = False
        config = WebKit.WKWebViewConfiguration.alloc().init()
        config.setWebsiteDataStore_(store.data)
        config.preferences().setJavaScriptCanOpenWindowsAutomatically_(False)
        self._content = config.userContentController()
        if rules is not None:
            self.set_rules(rules)
        self.view = WebKit.WKWebView.alloc().initWithFrame_configuration_(AppKit.NSMakeRect(0, 0, 10, 10), config)
        self._delegate = _delegate_class().alloc().init()
        self._delegate.viewer = self
        self.view.setNavigationDelegate_(self._delegate)
        self.view.setUIDelegate_(self._delegate)
        for path in OBSERVED:
            self.view.addObserver_forKeyPath_options_context_(self._delegate, path, 0, None)

    def set_rules(self, rules):
        self._content.removeAllContentRuleLists()
        self._content.addContentRuleList_(rules)

    def embed(self, native):
        import AppKit
        import Quartz
        self.box = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 10, 10))
        self.box.setWantsLayer_(True)
        self.box.layer().setMasksToBounds_(True)
        self.box.layer().setMaskedCorners_(0)
        self._corners = Quartz.kCALayerMinXMinYCorner, Quartz.kCALayerMaxXMinYCorner
        self.view.setValue_forKey_(False, "drawsBackground")
        self.box.addSubview_(self.view)
        native.contentView().addSubview_(self.box)

    def open_window(self, title, size, minimum, closed):
        import AppKit
        room = AppKit.NSScreen.mainScreen().visibleFrame().size
        width, height = min(size[0], room.width), min(size[1], room.height)
        style = (AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable
                 | AppKit.NSWindowStyleMaskMiniaturizable | AppKit.NSWindowStyleMaskResizable)
        self.window = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            AppKit.NSMakeRect(0, 0, width, height), style, AppKit.NSBackingStoreBuffered, False)
        self.window.setReleasedWhenClosed_(False)
        self.window.setContentMinSize_(AppKit.NSMakeSize(*minimum))
        self.window.setTitle_(title)
        self.window.setContentView_(self.view)
        self._closed = closed
        self.window.setDelegate_(self._delegate)
        self.window.center()
        self.window.makeKeyAndOrderFront_(None)

    def set_title(self, title):
        self.window.setTitle_(title)

    def set_color(self, rgb):
        import AppKit
        color = AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(*(channel / 255 for channel in rgb), 1)
        self.box.layer().setBackgroundColor_(color.CGColor())

    def place(self, bounds, clip_top=0, radius=0, round_left=False, round_right=False):
        import AppKit
        left, top, width, height = bounds
        seen = max(0, height - clip_top)
        parent = self.box.superview()
        room = parent.bounds().size.height
        self.box.setFrame_(AppKit.NSMakeRect(
            left, top + clip_top if parent.isFlipped() else room - top - height, width, seen))
        self.view.setFrame_(AppKit.NSMakeRect(0, 0, width, height))
        layer = self.box.layer()
        layer.setCornerRadius_(radius)
        layer.setMaskedCorners_(sum(corner for corner, wanted in zip(self._corners, (round_left, round_right)) if wanted))

    def show(self):
        self.box.setHidden_(False)

    def hide(self):
        self.box.setHidden_(True)

    def open(self, url, folder=None):
        import Foundation
        address = Foundation.NSURL.URLWithString_(ascii_url(url))
        if address.isFileURL() and folder:
            self.view.loadFileURL_allowingReadAccessToURL_(
                address, Foundation.NSURL.fileURLWithPath_isDirectory_(str(folder), True))
        else:
            self.view.loadRequest_(Foundation.NSURLRequest.requestWithURL_(address))

    def back(self):
        self.view.goBack()

    def forward(self):
        self.view.goForward()

    def reload(self):
        self.view.reload()

    def state(self):
        return dict(url=self._url, can_go_back=bool(self.view.canGoBack()),
                    can_go_forward=bool(self.view.canGoForward()))

    def forget(self):
        if self.view is None:
            return
        for path in OBSERVED:
            self.view.removeObserver_forKeyPath_(self._delegate, path)
        self.view.setNavigationDelegate_(None)
        self.view.setUIDelegate_(None)
        self._delegate.viewer = None
        self.view.stopLoading()
        if self.window is not None:
            self.window.setDelegate_(None)
            self.window.setContentView_(None)
        self.box = self.view = self.window = self._content = None
        closed, self._closed = self._closed, None
        if closed is not None:
            closed()

    def dispose(self):
        box, window = self.box, self.window
        self.forget()
        if box is not None:
            box.removeFromSuperview()
        if window is not None:
            window.close()

    def decide(self, action):
        url, user = _text(action.request().URL()), action.navigationType() == LINK_ACTIVATED
        if action.shouldPerformDownload():
            self.events.download(url)
            return False
        frame = action.targetFrame()
        if frame is None:
            return True
        history = action.navigationType() == BACK_FORWARD
        return self.events.decide(url, main=bool(frame.isMainFrame()), history=history, user=user)

    def decide_response(self, answer):
        response = answer.response()
        headers = response.allHeaderFields() if hasattr(response, "allHeaderFields") else {}
        kind = next((str(headers[name]) for name in headers if str(name).lower() == "content-disposition"), "")
        if answer.canShowMIMEType() and not kind.strip().lower().startswith("attachment"):
            return True
        if hasattr(response, "statusCode") and response.statusCode() >= FAILED_STATUS:
            if answer.isForMainFrame():
                self.events.failed(f"HTTP {response.statusCode()}", _text(response.URL()))
        else:
            self.events.download(_text(response.URL()))
        return False

    def started(self):
        self._moving = True
        self.events.started()

    def committed(self):
        self._moving = False
        self._url = _text(self.view.URL())
        self.events.moved()

    def finished(self):
        self._url = _text(self.view.URL()) or self._url
        self.events.finished()

    def failed(self, error):
        self._moving = False
        found = str(error.domain()), int(error.code())
        if found in (CANCELLED, INTERRUPTED):
            self.events.stopped()
        elif found == HANDLED:
            self.events.finished()
        else:
            info = error.userInfo() or {}
            self.events.failed(str(error.localizedDescription()), str(info.get("NSErrorFailingURLStringKey") or ""))

    def settled(self):
        if _text(self.view.URL()) != self._url:
            self.address_changed()

    def address_changed(self):
        if not self._moving and not self.view.isLoading() and self.view.URL() is not None:
            self._url = _text(self.view.URL())
            self.events.moved()
            self.events.stopped()
