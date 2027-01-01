from __future__ import annotations

from functools import cache

GUI = "cocoa"
FRAME_SLACK = 2
TRACK_DELAY = 0.4
CANCEL_NAVIGATION = 0

begin_resize = None


def _view(window):
    from webview.platforms import cocoa
    return cocoa.BrowserView.instances[window.uid]


def run_on_ui(job):
    from PyObjCTools import AppHelper
    AppHelper.callAfter(job)


def prepare(window):
    pass


@cache
def _guard_class():
    import objc
    from webview.platforms import cocoa

    class MainViewGuard(cocoa.BrowserView.BrowserDelegate):
        def webView_decidePolicyForNavigationAction_decisionHandler_(self, webview, action, handler):
            frame = action.targetFrame()
            address = action.request().URL()
            url = "" if address is None else str(address.absoluteString())
            if frame is not None and frame.isMainFrame() and not self.allowed(url):
                handler(CANCEL_NAVIGATION)
                return
            objc.super(MainViewGuard, self).webView_decidePolicyForNavigationAction_decisionHandler_(
                webview, action, handler)

    return MainViewGuard


def guard_navigation(window, allowed):
    guard = _guard_class().alloc().init()
    guard.allowed = allowed
    window._navigation_guard = guard
    _view(window).webview.setNavigationDelegate_(guard)


def set_icon(window, path):
    import AppKit
    image = AppKit.NSImage.alloc().initWithContentsOfFile_(str(path))
    if image is None:
        raise OSError(str(path))
    AppKit.NSApplication.sharedApplication().setApplicationIconImage_(image)


def set_zoom(window, scale):
    _view(window).webview.setPageZoom_(scale)


def begin_move(window):
    import AppKit
    if not AppKit.NSEvent.pressedMouseButtons() & 1:
        return
    native = window.native
    event = AppKit.NSEvent.mouseEventWithType_location_modifierFlags_timestamp_windowNumber_context_eventNumber_clickCount_pressure_(
        AppKit.NSEventTypeLeftMouseDown, native.mouseLocationOutsideOfEventStream(), 0,
        AppKit.NSProcessInfo.processInfo().systemUptime(), native.windowNumber(), None, 0, 1, 1.0)
    native.performWindowDragWithEvent_(event)


def _screen_top():
    import AppKit
    return AppKit.NSScreen.screens()[0].frame().size.height


def position_known(window):
    return True


def _box(rect):
    return (round(rect.origin.x), round(_screen_top() - rect.origin.y - rect.size.height),
            round(rect.size.width), round(rect.size.height))


def read_bounds(window):
    return dict(zip(("x", "y", "width", "height"), _box(window.native.frame())))


def place(window, bounds):
    import AppKit
    bottom = _screen_top() - bounds["y"] - bounds["height"]
    window.native.setFrame_display_(
        AppKit.NSMakeRect(bounds["x"], bottom, bounds["width"], bounds["height"]), True)


def work_areas(window):
    import AppKit
    return [_box(screen.visibleFrame()) for screen in AppKit.NSScreen.screens()]


def _is_full_screen(native):
    import AppKit
    return bool(native.styleMask() & AppKit.NSWindowStyleMaskFullScreen)


def is_maximized(window):
    native = window.native
    if _is_full_screen(native):
        return True
    screen = native.screen()
    return screen is not None and all(
        abs(one - two) <= FRAME_SLACK for one, two in zip(_box(native.frame()), _box(screen.visibleFrame())))


def maximize(window):
    import AppKit
    screen = window.native.screen() or AppKit.NSScreen.mainScreen()
    window.native.setFrame_display_(screen.visibleFrame(), True)


def unmaximize(window, normal):
    if _is_full_screen(window.native):
        window.native.toggleFullScreen_(None)
    elif normal is not None:
        place(window, normal)


def track(window, remember, changed):
    import AppKit
    from PyObjCTools import AppHelper
    center = AppKit.NSNotificationCenter.defaultCenter()
    observers = []
    revision = 0
    maximized = is_maximized(window)

    def keep(ticket):
        nonlocal maximized
        if ticket != revision or not observers:
            return
        current = is_maximized(window)
        if not current:
            remember(read_bounds(window))
        if current != maximized:
            maximized = current
            changed(current)

    def moved(_notice):
        nonlocal revision
        revision += 1
        AppHelper.callLater(TRACK_DELAY, keep, revision)

    def closed(_notice):
        while observers:
            center.removeObserver_(observers.pop())

    for name, callback in ((AppKit.NSWindowDidMoveNotification, moved),
                           (AppKit.NSWindowDidResizeNotification, moved),
                           (AppKit.NSWindowWillCloseNotification, closed)):
        observers.append(center.addObserverForName_object_queue_usingBlock_(name, window.native, None, callback))


def attach_close(window):
    def close():
        if not window.events.closing.set():
            window.native.close()

    window.destroy = lambda: run_on_ui(close)


def is_foreground(window):
    return bool(window.native.isKeyWindow())


def flash(window):
    import AppKit
    AppKit.NSApplication.sharedApplication().requestUserAttention_(AppKit.NSInformationalRequest)


def activate(window):
    import AppKit
    if window.native.isMiniaturized():
        window.native.deminiaturize_(None)
    window.native.makeKeyAndOrderFront_(None)
    AppKit.NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
