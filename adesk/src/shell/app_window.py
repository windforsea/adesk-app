from __future__ import annotations

from ..texts import server_text
import json
import os
from pathlib import Path
import sys
import threading
import time

APP_ID = "ADesk.ADesk"
APP_NAME = "ADesk"
APP_ICON = Path(__file__).resolve().parents[2] / "static" / "images" / "adesk.ico"
APP_NAME_KEY = r"Software\Classes\AppUserModelId"
EXIT_TIMEOUT = 10


def end_process(code, timeout=EXIT_TIMEOUT):
    deadline = time.monotonic() + timeout
    current = threading.current_thread()
    for thread in threading.enumerate():
        if thread is current or thread.daemon:
            continue
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        thread.join(remaining)
    for stream in (sys.stdout, sys.stderr):
        if stream is not None:
            try:
                stream.flush()
            except Exception:
                pass
    os._exit(code)


def make_error_reporter(controller, kind):
    reported = set()

    def report(message):
        if message not in reported:
            reported.add(message)
            controller.core.store.records.error(kind, message, project_root=controller.core.root)

    return report


def set_app_id(report, native_api, app_id):
    if sys.platform != "win32":
        return
    try:
        result = native_api.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
        if result != 0:
            raise OSError(f"HRESULT {result & 0xFFFFFFFF:#010x}")
    except Exception as exc:
        report(f"작업 표시줄 앱 ID를 설정하지 못했습니다: {type(exc).__name__}: {exc}")
        return
    try:
        import winreg

        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, rf"{APP_NAME_KEY}\{app_id}", 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
            winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, str(APP_ICON))
    except Exception as exc:
        report(f"알림에 표시할 앱 이름을 등록하지 못했습니다: {type(exc).__name__}: {exc}")


def apply_window_icon(window, report, path=APP_ICON):
    if sys.platform != "win32":
        return

    def failed(exc):
        report(f"창 아이콘을 바꾸지 못했습니다: {type(exc).__name__}: {exc}")

    try:
        from System import Action
        from System.Drawing import Icon
        native = window.native

        def assign():
            try:
                native.Icon = Icon(str(path))
            except Exception as exc:
                failed(exc)

        native.BeginInvoke(Action(assign))
    except Exception as exc:
        failed(exc)


def apply_page_zoom(window, scale):
    from adesk.src.storage.store import normalize_text_scale

    if sys.platform != "win32":
        return {"ok": False, "unsupported": True}
    try:
        from System import Action
        native = window.native
        if native is None or not callable(getattr(native, "BeginInvoke", None)):
            return {"ok": False, "unsupported": True}
    except (ImportError, AttributeError):
        return {"ok": False, "unsupported": True}
    scale = normalize_text_scale(scale)
    result = {}
    completed = threading.Event()

    def assign():
        try:
            webview = native.browser.webview
            if not hasattr(webview, "ZoomFactor") or not hasattr(webview, "CoreWebView2"):
                result.update(ok=False, unsupported=True)
                return
            webview.CoreWebView2.Settings.IsZoomControlEnabled = False
            webview.ZoomFactor = scale
            result.update(ok=True, scale=scale)
        except Exception as exc:
            result.update(ok=False, error=str(exc))
        finally:
            completed.set()

    try:
        native.BeginInvoke(Action(assign))
        if not completed.wait(5):
            return {"ok": False, "error": server_text(None, "window_scale_timeout")}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    return result


class AppClose:

    def __init__(self, controller, window, workspace, stopped, timeout=30, force_timeout=EXIT_TIMEOUT):
        self.controller, self.window, self.workspace = controller, window, workspace
        self.stopped = stopped
        self.timeout, self.force_timeout = timeout, force_timeout
        self.complete = threading.Event()
        self.forced = threading.Event()
        self._lock = threading.Lock()
        self._running = False
        self._confirmation = False
        self._error = None
        self._updating = False
        self._close_after_update = False
        self._update_cancelled = threading.Event()

    def _request_confirmation(self, error):
        with self._lock:
            if self.complete.is_set() or self.forced.is_set() or self._confirmation:
                return
            self._error = str(error)
            self._confirmation = True
        self.controller.core.events.put({"type": "CLOSE_CONFIRM", "error": str(error)})

    def closing(self):
        if self.complete.is_set():
            return True
        with self._lock:
            if self._updating:
                self._update_cancelled.set()
                self._close_after_update = True
                return False
            if self.forced.is_set():
                return False
            if self._confirmation:
                self.controller.core.events.put({"type": "CLOSE_CONFIRM", "error": self._error})
                return False
            running, error = self._running, self._error
            if not running:
                self._running = True
                self._error = None
        if running:
            if error:
                self._request_confirmation(error)
        else:
            threading.Thread(target=self._close, daemon=True, name="app-close").start()
        return False

    def update_close(self, cancelled):
        try:
            self._update_close(cancelled)
        except Exception as err:
            self.controller.update_failed(str(err))
            raise

    def _update_close(self, cancelled):
        with self._lock:
            if self._running or self._confirmation or self.complete.is_set() or self.forced.is_set():
                raise RuntimeError(server_text(None, "window_update_other_close"))
            self._running = self._updating = True
            self._close_after_update = False
            self._update_cancelled.clear()
        try:
            self.controller.core.call(self.controller.parts.window.begin_update())
            shown = []
            while True:
                if cancelled() or self._update_cancelled.is_set():
                    raise RuntimeError(server_text(None, "window_update_close_cancelled"))
                blockers = self.controller.core.call(self.controller.parts.window.update_blockers())
                if blockers != shown:
                    self.controller.update_waiting(blockers)
                    shown = blockers
                if not blockers and self.controller.core.call(self.controller.parts.window.update_ready()):
                    break
                self._update_cancelled.wait(.1)
            if cancelled() or self._update_cancelled.is_set():
                raise RuntimeError(server_text(None, "window_update_close_cancelled"))
            self.controller.close()
            self.workspace.close()
            with self._lock:
                was_cancelled = cancelled() or self._update_cancelled.is_set()
                self.complete.set()
            self.stopped.set()
            self.window.destroy()
            if was_cancelled:
                raise RuntimeError(server_text(None, "window_update_cancelled_on_close"))
        except Exception:
            if not self.controller.core.closed:
                self.controller.core.call(self.controller.parts.window.end_update())
            raise
        finally:
            with self._lock:
                self._running = self._updating = False
                close_now = self._close_after_update and not (
                    self.complete.is_set() or self.forced.is_set() or self._confirmation)
                self._close_after_update = False
                if close_now:
                    self._running = True
                    self._error = None
            if close_now:
                threading.Thread(target=self._close, daemon=True, name="app-close").start()

    def _finish_close(self):
        self.workspace.close()
        self.complete.set()
        self.stopped.set()
        self.window.destroy()

    def _close(self):
        timer = threading.Timer(self.timeout, self._request_confirmation,
                                args=(server_text(None, "window_close_timeout"),))
        timer.daemon = True
        timer.start()
        try:
            self.controller.close()
            if self.forced.is_set():
                return
            self._finish_close()
        except Exception as err:
            self._request_confirmation(err)
        finally:
            timer.cancel()
            with self._lock:
                self._running = False

    def smoke_close(self, output, result):
        Path(output).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        with self._lock:
            self._running = True
        deadline = time.monotonic() + self.timeout
        try:
            while True:
                try:
                    self.controller.close()
                    break
                except Exception as err:
                    if time.monotonic() >= deadline:
                        self.forced.set()
                        self.controller.force_close()
                        result = {**result, "ok": False, "close_error": str(err)}
                        Path(output).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
                        break
                    time.sleep(.2)
            self._finish_close()
        finally:
            with self._lock:
                self._running = False

    def window_confirm_close(self, force):
        if type(force) is not bool:
            return {"ok": False, "error": server_text(None, "window_close_confirm_bool")}
        with self._lock:
            if not self._confirmation or self.forced.is_set() or self.complete.is_set():
                return {"ok": True}
            self._confirmation = False
            if not force:
                return {"ok": True}
            self.forced.set()
        threading.Thread(target=self._force_close, daemon=True, name="app-force-close").start()
        return {"ok": True}

    def _force_close(self):
        watchdog = threading.Timer(self.force_timeout, os._exit, args=(1,))
        watchdog.daemon = True
        watchdog.start()
        try:
            self.controller.force_close()
            self._finish_close()
        finally:
            os._exit(0)
            watchdog.cancel()
