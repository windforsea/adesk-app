import logging

from ..texts import server_text
from . import app_window, web_workspace_layout

logger = logging.getLogger(__name__)


def activate_window(window):
    native = getattr(window, "native", None)
    if native is None:
        return
    try:
        if native.WindowState == web_workspace_layout.WinForms.FormWindowState.Minimized:
            window.restore()
        native.Activate()
    except Exception as exc:
        logger.warning("Failed to activate notification window: %s", exc)


class WebToast:
    def __init__(self):
        self._tray = None
        self._icon = None
        self._on_click = None

    def show(self, title, body, on_click):
        if not web_workspace_layout.WINFORMS_AVAILABLE:
            return False
        forms = web_workspace_layout.WinForms
        app_name = server_text(None, "web_toast_app_name")
        creating = self._tray is None
        try:
            if creating:
                self._tray = forms.NotifyIcon()
                self._icon = web_workspace_layout.Drawing.Icon(str(app_window.APP_ICON))
                self._tray.Icon = self._icon
                self._tray.Text = app_name
                self._tray.BalloonTipClicked += self._clicked
                self._tray.Click += self._clicked
                self._tray.Visible = True
            self._tray.ShowBalloonTip(10000, (title or app_name)[:63], (body or " ")[:255], getattr(forms.ToolTipIcon, "None"))
        except Exception as exc:
            logger.warning("Failed to show web notification: %s", exc)
            if creating:
                self.close()
            return False
        self._on_click = on_click
        return True

    def _clicked(self, sender, args):
        if self._on_click is not None:
            self._on_click()

    def close(self):
        tray, icon = self._tray, self._icon
        self._tray = self._icon = self._on_click = None
        try:
            if tray is not None:
                try:
                    tray.Visible = False
                finally:
                    tray.Dispose()
        except Exception as exc:
            logger.warning("Failed to dispose web notification tray: %s", exc)
        finally:
            if icon is not None:
                icon.Dispose()
