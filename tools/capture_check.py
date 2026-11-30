"""Live check that no Glass Prompter window can be seen on a screen share (Windows).

    python tools/capture_check.py

Opens every kind of window the app has (each dialog, the copilot, the AI assistant, settings, menus, a dropdown, a
tooltip, a message box and the Windows file picker), then asks Windows for the display affinity of every visible
window this process owns. Each must be WDA_EXCLUDEFROMCAPTURE, which keeps it out of screen shares, recordings and
screenshots.
"""
import ctypes
import ctypes.wintypes as wt
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["GLASSPROMPTER_HOME"] = tempfile.mkdtemp(prefix="gp_capture_")
os.environ.pop("GLASSPROMPTER_ALLOW_CAPTURE", None)

from PySide6.QtCore import QPoint, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QToolTip  # noqa: E402

from glassprompter import app as gpapp, config  # noqa: E402
from glassprompter.ui import theme  # noqa: E402

user32 = ctypes.windll.user32
EXCLUDED = 0x11
seen, leaks = {}, []


def windows_of_this_process():
    pid, out = os.getpid(), []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def visit(hwnd, _):
        owner = wt.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd):
            out.append(hwnd)
        return True
    user32.EnumWindows(visit, 0)
    return out


def audit(moment, expect=""):
    """Check every visible window. `expect` (a window class or title) waits until that window is really up."""
    before = set(int(h or 0) for h in windows_of_this_process())
    end = time.time() + 4
    while expect and time.time() < end and not any(expect in _name(h) for h in windows_of_this_process()):
        pump(0.1)
    pump(0.45)                                     # longer than the app's 250 ms capture sweep
    found = [h for h in windows_of_this_process()]
    if expect and not any(expect in _name(h) for h in found):
        leaks.append("%s: never appeared, so it wasn't checked" % moment)
    print("%-48s %d windows (%d new)" % (moment, len(found), len(set(int(h or 0) for h in found) - before)), flush=True)
    for hwnd in found:
        title = ctypes.create_unicode_buffer(200)
        user32.GetWindowTextW(hwnd, title, 200)
        cls = ctypes.create_unicode_buffer(100)
        user32.GetClassNameW(hwnd, cls, 100)
        aff = wt.DWORD(0)
        user32.GetWindowDisplayAffinity(hwnd, ctypes.byref(aff))
        name = "%s [%s]" % (title.value or "(untitled)", cls.value)
        seen[name] = aff.value
        if aff.value != EXCLUDED:
            leaks.append("%s: %s (affinity %#x)" % (moment, name, aff.value))


def _name(hwnd):
    title, cls = ctypes.create_unicode_buffer(200), ctypes.create_unicode_buffer(100)
    user32.GetWindowTextW(hwnd, title, 200)
    user32.GetClassNameW(hwnd, cls, 100)
    return "%s [%s]" % (title.value, cls.value)


app = QApplication(sys.argv[:1])
app.setStyle("Fusion")
app.setStyleSheet(theme.app_qss())


def pump(seconds):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.015)


cfg = config.Config()
cfg.load()
check_default = cfg.s.hide_from_capture
cfg.s.first_run_done = True
cfg.save()


class Args:
    background = True
    file = None


ctl = gpapp.Controller(app, Args())
ctl.prompter.show_window()
ctl.open_settings()
ctl.open_copilot()
ctl.open_ai()
ctl.open_meetings()
audit("prompter, settings, copilot, assistant, meeting history open")

box = getattr(ctl.settings_win, "glass_box", None)
if box is not None:
    box.showPopup()
    audit("a dropdown list open")
    box.hidePopup()
QToolTip.showText(ctl.prompter.mapToGlobal(QPoint(40, 40)), "tooltip")
audit("a tooltip showing", "ToolTip")
QToolTip.hideText()
if getattr(ctl, "tray", None) is not None and ctl.tray.contextMenu() is not None:
    menu = ctl.tray.contextMenu()
    menu.popup(ctl.prompter.mapToGlobal(QPoint(60, 60)))
    audit("the tray menu open", "Popup")
    menu.hide()


def inside_modal(moment, closer, expect=""):
    def run():
        audit(moment, expect)
        closer()
    QTimer.singleShot(300, run)


for label, opener in (("library", ctl.open_library), ("phone remote", ctl.open_phone), ("about", ctl.open_about)):
    inside_modal("the %s dialog open" % label, lambda: ctl.dialog.reject() if ctl.dialog else None, "Glass Prompter")
    opener()
cop = ctl.copilot
inside_modal("copilot context open", lambda: [w.reject() for w in app.topLevelWidgets()
                                               if type(w).__name__ == "Setup" and w.isVisible()], "Copilot context")
cop.open_setup()
inside_modal("a message box open", lambda: [w.reject() for w in app.topLevelWidgets() if isinstance(w, QMessageBox)], "Capture check box")
QMessageBox.information(None, "Capture check box", "Capture check")


def close_file_picker():
    for hwnd in windows_of_this_process():
        cls = ctypes.create_unicode_buffer(100)
        user32.GetClassNameW(hwnd, cls, 100)
        if cls.value == "#32770":                  # the Windows file picker
            user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE


inside_modal("the Windows file picker open", close_file_picker, "#32770")
QFileDialog.getOpenFileName(None, "Capture check")

print("'Hide from screen share' on by default:", check_default)
for name, aff in sorted(seen.items()):
    print("%-60s %s" % (name[:60], "hidden" if aff == EXCLUDED else "VISIBLE (%#x)" % aff))
print("\nRESULT: %s - %d windows checked, %d visible on a screen share"
      % ("OK" if not leaks and check_default else "FAIL", len(seen), len(leaks)))
for leak in leaks:
    print("  LEAK", leak)
os._exit(0 if not leaks and check_default else 1)
