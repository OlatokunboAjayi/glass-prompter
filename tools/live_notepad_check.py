"""Live check of the notepad's autofill into real apps (Windows, needs Word and pywin32).

    python tools/live_notepad_check.py

Fills a bold heading and an indented code block into a fresh Word document after text already typed there, and into
Notepad when Notepad isn't already open (so nobody's tabs are touched), then reads both back.
"""
import os
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["GLASSPROMPTER_HOME"] = tempfile.mkdtemp(prefix="gp_notepad_")

import win32api  # noqa: E402
import win32com.client  # noqa: E402
import win32con  # noqa: E402
import win32gui  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from glassprompter import app as gpapp, config  # noqa: E402
from glassprompter.ui import theme  # noqa: E402

NOTE = ("<p><b>Project summary</b></p>"
        "<pre>def total(items):\n    return sum(i.price for i in items)</pre>")
results = []


def check(name, ok, detail=""):
    results.append(ok)
    print("%-46s %s  %s" % (name, "PASS" if ok else "FAIL", detail), flush=True)


app = QApplication(sys.argv[:1])
app.setStyle("Fusion")
app.setStyleSheet(theme.app_qss())


def pump(seconds):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def to_front(hwnd):
    win32api.keybd_event(win32con.VK_MENU, 0, 0, 0)      # Windows only lets a recent-input process change focus
    win32gui.SetForegroundWindow(hwnd)
    win32api.keybd_event(win32con.VK_MENU, 0, win32con.KEYEVENTF_KEYUP, 0)
    pump(0.8)


cfg = config.Config()
cfg.load()
cfg.s.first_run_done = True
cfg.save()


class Args:
    background = True
    file = None


ctl = gpapp.Controller(app, Args())
ctl.prompter.hide_window()
pad = ctl.open_notepad()
pad.edit.setHtml(NOTE)
pad.hide()
pump(0.5)
QGuiApplication.clipboard().setText("clipboard before")

# ----------------------------------------------------------------- Word
word = win32com.client.DispatchEx("Word.Application")
word.Visible = True
doc = word.Documents.Add()
doc.Content.Text = "Name: "
word.Selection.EndKey(6)                                # wdStory: cursor after "Name: "
pump(1.0)
to_front(word.ActiveWindow.Hwnd)
ctl.on_hotkey(19)                                       # the Ctrl+Alt+F hotkey
pump(2.0)
text = doc.Content.Text.replace("\r", "\n").replace("\x0b", "\n")
check("Word: note filled where the cursor was", text.startswith("Name: Project summary"), repr(text[:40]))
check("Word: code keeps its indentation", "\n    return sum(i.price for i in items)" in text)
heading = doc.Range(doc.Content.Text.find("Project"), doc.Content.Text.find("Project") + 7)
check("Word: heading stays bold", heading.Bold == -1 or heading.Bold is True, "Bold=%s" % heading.Bold)
code_at = doc.Content.Text.find("def total")
code_font = doc.Range(code_at, code_at + 3).Font.Name
if word.Options.PasteFormatFromExternalSource == 0:    # Word only keeps fonts with "Keep source formatting"
    check("Word: code stays in a fixed-width font", any(f in code_font for f in ("Courier", "Consolas", "Mono")),
          code_font)
else:
    print("Word: code font                                 SKIP  Word is set to merge formatting (code shows as %s)"
          % code_font)
pump(1.0)
check("Clipboard put back afterwards", QGuiApplication.clipboard().text() == "clipboard before")
doc.Close(SaveChanges=0)
word.Quit()

# ----------------------------------------------------------------- Notepad (only if not already open)
running = subprocess.run(["tasklist", "/FI", "IMAGENAME eq notepad.exe"], capture_output=True, text=True).stdout
if "notepad.exe" in running.lower():
    print("Notepad                                        SKIP  already open; not touching your tabs")
else:
    proc = subprocess.Popen(["notepad.exe"])
    hwnd, end = 0, time.time() + 10
    while not hwnd and time.time() < end:
        pump(0.3)
        hwnd = win32gui.FindWindow("Notepad", None)
    pump(2.0)                                           # let Notepad finish opening (it may restore tabs)
    for _ in range(5):
        to_front(hwnd)
        if win32gui.GetForegroundWindow() == hwnd:
            break
    print("Notepad in front before filling:", win32gui.GetForegroundWindow() == hwnd, flush=True)
    win32api.keybd_event(win32con.VK_CONTROL, 0, 0, 0)  # a fresh tab, so restored tabs are never touched
    win32api.keybd_event(ord("N"), 0, 0, 0)
    win32api.keybd_event(ord("N"), 0, win32con.KEYEVENTF_KEYUP, 0)
    win32api.keybd_event(win32con.VK_CONTROL, 0, win32con.KEYEVENTF_KEYUP, 0)
    pump(1.0)
    ctl.on_hotkey(19)
    pump(2.5)                                           # fill, then the clipboard is put back
    for vk in (ord("A"), ord("C")):                     # select all, copy, read it
        win32api.keybd_event(win32con.VK_CONTROL, 0, 0, 0)
        win32api.keybd_event(vk, 0, 0, 0)
        win32api.keybd_event(vk, 0, win32con.KEYEVENTF_KEYUP, 0)
        win32api.keybd_event(win32con.VK_CONTROL, 0, win32con.KEYEVENTF_KEYUP, 0)
        pump(0.4)
    got = QGuiApplication.clipboard().text().replace("\r\n", "\n")
    check("Notepad: plain text filled", got.startswith("Project summary"), repr(got[:30]))
    check("Notepad: code keeps its indentation", "\n    return sum(i.price for i in items)" in got)
    win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
    pump(1.5)
    QGuiApplication.clipboard().setText("clipboard before")

print("\nRESULT: %s (%d/%d)" % ("OK" if all(results) else "FAIL", sum(results), len(results)))
os._exit(0 if all(results) else 1)
