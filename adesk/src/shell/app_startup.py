from __future__ import annotations

import ctypes
import faulthandler
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import traceback

STARTUP_FAILURE_EXIT_CODE = 70
SETTINGS_RECOVERY_START_EXIT_CODE = 10
SETTINGS_RECOVERY_DIALOG_FLAG = "--settings-recovery-dialog"
GTK_DIALOG_FLAG = "--gtk-dialog"
MAC_ERROR = (
    "on run argv",
    "display dialog (item 2 of argv) with title (item 1 of argv) buttons {\"OK\"} default button 1 with icon stop",
    "end run",
)
MAC_CHOICE = (
    "on run argv",
    "set chosen to button returned of (display dialog (item 2 of argv) with title (item 1 of argv)"
    " buttons {item 4 of argv, item 3 of argv} default button 2 with icon caution)",
    "if chosen is (item 3 of argv) then return \"start\"",
    "return \"exit\"",
    "end run",
)
MB_ICONERROR = 0x10
MB_ICONWARNING = 0x30
MB_ICONINFORMATION = 0x40
MB_SETFOREGROUND = 0x10000
MB_TOPMOST = 0x40000


def argv_data_dir(argv):
    for index, value in enumerate(argv):
        if value == "--data-dir" and index + 1 < len(argv):
            return Path(argv[index + 1])
        if value.startswith("--data-dir="):
            return Path(value.split("=", 1)[1])
    return None


def default_data_dir():
    return Path(__file__).resolve().parents[2] / "records"


class StartupLog:

    def __init__(self):
        self.file = None

    def open(self, directory):
        try:
            directory = Path(directory)
            directory.mkdir(parents=True, exist_ok=True)
            self.file = (directory / "startup.log").open("w", encoding="utf-8", errors="replace")
            faulthandler.enable(file=self.file)
        except (OSError, ValueError, RuntimeError):
            if self.file is not None:
                self.file.close()
            self.file = None

    def step(self, name):
        if self.file is None:
            return
        try:
            self.file.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} pid={os.getpid()} {name}\n")
            self.file.flush()
        except (OSError, ValueError):
            pass

    def failure(self, exc):
        lines = str(exc).splitlines()
        self.step(f"실패 {type(exc).__name__}: {lines[0] if lines else ''}")


def show_message_box(title, text, icon, native_api=ctypes):
    native_api.windll.user32.MessageBoxW(None, text, title, icon | MB_SETFOREGROUND | MB_TOPMOST)


def show_startup_error(text, native_api):
    if sys.platform == "win32":
        show_message_box("ADesk", text, MB_ICONERROR, native_api)
        return
    print(text, file=sys.stderr)
    try:
        subprocess.Popen(_dialog_command("ADesk", text), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass


def _dialog_command(title, text, start_label="", exit_label=""):
    if sys.platform == "darwin":
        lines = [part for line in (MAC_CHOICE if start_label else MAC_ERROR) for part in ("-e", line)]
        return ["osascript", *lines, "--", title, text, start_label, exit_label]
    return [sys.executable, "-P", "-B", str(Path(__file__).resolve()), GTK_DIALOG_FLAG,
            title, text, start_label, exit_label]


def _gtk_dialog_main(title, text, start_label, exit_label) -> int:
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk

    if not Gtk.init_check()[0]:
        return 1
    dialog = Gtk.MessageDialog(
        message_type=Gtk.MessageType.WARNING if start_label else Gtk.MessageType.ERROR,
        buttons=Gtk.ButtonsType.NONE if start_label else Gtk.ButtonsType.CLOSE, text=text)
    dialog.set_title(title)
    if start_label:
        dialog.add_button(exit_label, Gtk.ResponseType.CANCEL)
        dialog.add_button(start_label, Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)
    return SETTINGS_RECOVERY_START_EXIT_CODE if dialog.run() == Gtk.ResponseType.OK else 0


def _ask_settings_recovery(title, text, start_label, exit_label) -> bool:
    try:
        completed = subprocess.run(_dialog_command(title, text, start_label, exit_label),
                                   stdin=subprocess.DEVNULL, capture_output=True)
    except OSError:
        completed = None
    if sys.platform == "darwin" and completed is not None and completed.returncode == 0:
        return completed.stdout.decode("utf-8", errors="replace").strip() == "start"
    if completed is not None and completed.returncode in (0, SETTINGS_RECOVERY_START_EXIT_CODE):
        return completed.returncode == SETTINGS_RECOVERY_START_EXIT_CODE
    print(text, file=sys.stderr)
    return False


def _run_settings_recovery_dialog(title, text, start_label, exit_label) -> bool:
    import clr
    clr.AddReference("System.Windows.Forms")
    clr.AddReference("System.Drawing")
    import System.Drawing as drawing
    import System.Windows.Forms as forms

    forms.Application.EnableVisualStyles()
    forms.Application.SetCompatibleTextRenderingDefault(False)

    def auto_size(control):
        control.AutoSize = True
        control.AutoSizeMode = forms.AutoSizeMode.GrowAndShrink

    def make_button(text, result, margin):
        button = forms.Button()
        button.Text = text
        button.DialogResult = result
        button.AutoSize = True
        button.MinimumSize = drawing.Size(88, 30)
        button.Margin = margin
        return button

    form = forms.Form()
    icon_bitmap = drawing.SystemIcons.Warning.ToBitmap()
    try:
        form.Text = title
        form.FormBorderStyle = forms.FormBorderStyle.FixedDialog
        form.MaximizeBox = False
        form.MinimizeBox = False
        form.ShowInTaskbar = True
        form.StartPosition = forms.FormStartPosition.CenterScreen
        form.TopMost = True
        form.AutoScaleMode = forms.AutoScaleMode.Dpi
        auto_size(form)
        form.Padding = forms.Padding(20, 18, 20, 16)

        root = forms.TableLayoutPanel()
        root.ColumnCount = 1
        root.RowCount = 2
        auto_size(root)
        root.Dock = forms.DockStyle.Fill

        content = forms.TableLayoutPanel()
        content.ColumnCount = 2
        content.RowCount = 1
        auto_size(content)
        content.Margin = forms.Padding(0, 0, 0, 16)

        icon_box = forms.PictureBox()
        icon_box.Image = icon_bitmap
        icon_box.SizeMode = forms.PictureBoxSizeMode.AutoSize
        icon_box.Margin = forms.Padding(0, 2, 14, 0)

        message_label = forms.Label()
        message_label.Text = text
        message_label.AutoSize = True
        message_label.MaximumSize = drawing.Size(420, 0)
        message_label.Margin = forms.Padding(0)

        content.Controls.Add(icon_box, 0, 0)
        content.Controls.Add(message_label, 1, 0)

        buttons = forms.FlowLayoutPanel()
        buttons.FlowDirection = forms.FlowDirection.LeftToRight
        buttons.WrapContents = False
        auto_size(buttons)
        buttons.Anchor = forms.AnchorStyles.Right
        buttons.Margin = forms.Padding(0)

        start_button = make_button(start_label, forms.DialogResult.OK, forms.Padding(0, 0, 8, 0))
        exit_button = make_button(exit_label, forms.DialogResult.Cancel, forms.Padding(0))

        buttons.Controls.Add(start_button)
        buttons.Controls.Add(exit_button)

        root.Controls.Add(content, 0, 0)
        root.Controls.Add(buttons, 0, 1)
        form.Controls.Add(root)
        form.AcceptButton = start_button
        form.CancelButton = exit_button
        return form.ShowDialog() == forms.DialogResult.OK
    finally:
        form.Dispose()
        icon_bitmap.Dispose()


def show_settings_recovery_dialog(title, text, start_label, exit_label) -> bool:
    if sys.platform != "win32":
        return _ask_settings_recovery(title, text, start_label, exit_label)
    payload = json.dumps(
        {
            "title": title,
            "text": text,
            "start_label": start_label,
            "exit_label": exit_label,
        },
        ensure_ascii=True,
    ).encode("ascii")
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    completed = subprocess.run(
        [sys.executable, "-I", "-B", str(Path(__file__).resolve()), SETTINGS_RECOVERY_DIALOG_FLAG],
        input=payload,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        creationflags=creationflags,
    )
    if completed.returncode == SETTINGS_RECOVERY_START_EXIT_CODE:
        return True
    if completed.returncode == 0:
        return False
    detail = completed.stderr.decode("utf-8", errors="replace").strip().splitlines()
    summary = detail[-1] if detail else f"exit code {completed.returncode}"
    raise RuntimeError(f"Settings recovery dialog failed: {summary}")


def confirm_settings_recovery(data_dir=None, *, dialog=None) -> bool:
    from ..texts.release_messages import release_language, release_text

    with release_language(data_dir):
        title = release_text("settings_recovery_notice_title")
        body = release_text("settings_recovery_confirm_body")
        start_label = release_text("settings_recovery_start_button")
        exit_label = release_text("settings_recovery_exit_button")
    show = show_settings_recovery_dialog if dialog is None else dialog
    return bool(show(title, body, start_label, exit_label))


def report_startup_failure(exc, data_dir, *, log, get_data_dir, show_error) -> Path:
    log.failure(exc)
    details = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    directory = default_data_dir()
    try:
        directory = Path(data_dir) if data_dir is not None else get_data_dir()
        directory.mkdir(parents=True, exist_ok=True)
        log_path = directory / "startup_error.log"
        log_path.write_text(details, encoding="utf-8", errors="replace")
    except OSError:
        log_path = Path(tempfile.gettempdir()) / "startup_error.log"
        log_path.write_text(details, encoding="utf-8", errors="replace")
    cause = str(exc).splitlines()[0] if str(exc).splitlines() else type(exc).__name__
    try:
        from ..texts.release_messages import release_language, release_text
        with release_language(directory):
            message = release_text("startup_failure", cause=cause, log_path=log_path)
    except (ImportError, KeyError):
        message = f"{cause}\n\n{log_path}"
    show_error(message)
    return log_path


def _dialog_main() -> int:
    raw = sys.stdin.buffer.read().decode("utf-8")
    data = json.loads(raw)
    accepted = _run_settings_recovery_dialog(
        data["title"],
        data["text"],
        data["start_label"],
        data["exit_label"],
    )
    return SETTINGS_RECOVERY_START_EXIT_CODE if accepted else 0


if __name__ == "__main__" and len(sys.argv) == 2 and sys.argv[1] == SETTINGS_RECOVERY_DIALOG_FLAG:
    sys.exit(_dialog_main())
if __name__ == "__main__" and len(sys.argv) == 6 and sys.argv[1] == GTK_DIALOG_FLAG:
    sys.exit(_gtk_dialog_main(*sys.argv[2:]))
