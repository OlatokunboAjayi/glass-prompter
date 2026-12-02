"""Live check of Right Shift typing the notepad into real apps (Windows, needs Word and pywin32).

    python tools/live_type_check.py

A real Right Shift tap goes through the keyboard hook. The note (a heading, indented code with a tab, accents and an
emoji) is typed into a fresh Notepad tab, a fresh Word document and a chat-style box that sends on a plain Enter
(like Claude or ChatGPT), and each is read back character for character.
"""
import os
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["GLASSPROMPTER_HOME"] = tempfile.mkdtemp(prefix="gp_type_")

import win32api  # noqa: E402
import win32com.client  # noqa: E402
import win32con  # noqa: E402
import win32gui  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from glassprompter import app as gpapp, config  # noqa: E402
from glassprompter.ui import theme  # noqa: E402

NOTE = "Résumé notes 🙂\ndef total(items):\n\treturn sum(i.price for i in items)\n\nThanks!"
WANT = NOTE.replace("\t", "    ")
results = []


def check(name, ok, detail=""):
    results.append(ok)
    print("%-48s %s  %s" % (name, "PASS" if ok else "FAIL", detail), flush=True)


app = QApplication(sys.argv[:1])
app.setStyle("Fusion")
app.setStyleSheet(theme.app_qss())


def pump(seconds):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def to_front(hwnd):
    for _ in range(5):
        win32api.keybd_event(win32con.VK_MENU, 0, 0, 0)
        win32gui.SetForegroundWindow(hwnd)
        win32api.keybd_event(win32con.VK_MENU, 0, win32con.KEYEVENTF_KEYUP, 0)
        pump(0.6)
        if win32gui.GetForegroundWindow() == hwnd:
            return True
    return False


def tap_right_shift():
    win32api.keybd_event(0xA1, 0x36, 0, 0)
    time.sleep(0.05)
    win32api.keybd_event(0xA1, 0x36, win32con.KEYEVENTF_KEYUP, 0)
    pump(0.3)
    end = time.time() + 30
    while time.time() < end and (pad.typing or not pad.status.text().startswith(("Typed", "Stopped"))):
        pump(0.2)
    pump(0.8)


def copy_all():
    for vk in (ord("A"), ord("C")):
        win32api.keybd_event(win32con.VK_CONTROL, 0, 0, 0)
        win32api.keybd_event(vk, 0, 0, 0)
        win32api.keybd_event(vk, 0, win32con.KEYEVENTF_KEYUP, 0)
        win32api.keybd_event(win32con.VK_CONTROL, 0, win32con.KEYEVENTF_KEYUP, 0)
        pump(0.4)
    return QGuiApplication.clipboard().text().replace("\r\n", "\n").replace("\r", "\n")


cfg = config.Config()
cfg.load()
cfg.s.first_run_done = True
cfg.save()


class Args:
    background = True
    file = None


ctl = gpapp.Controller(app, Args())
ctl.prompter.hide_window()
check("Right Shift watcher is on", ctl.tap_watch is not None)
pad = ctl.open_notepad()
pad.edit.setPlainText(NOTE)
pad.hide()
pump(0.5)

# ----------------------------------------------------------------- Notepad (a fresh tab)
proc = subprocess.Popen(["notepad.exe"])
hwnd, end = 0, time.time() + 10
while not hwnd and time.time() < end:
    pump(0.3)
    hwnd = win32gui.FindWindow("Notepad", None)
pump(1.5)
to_front(hwnd)
win32api.keybd_event(win32con.VK_CONTROL, 0, 0, 0)
win32api.keybd_event(ord("N"), 0, 0, 0)
win32api.keybd_event(ord("N"), 0, win32con.KEYEVENTF_KEYUP, 0)
win32api.keybd_event(win32con.VK_CONTROL, 0, win32con.KEYEVENTF_KEYUP, 0)
pump(1.0)
tap_right_shift()
got = copy_all()
check("Notepad: typed exactly", got == WANT, repr(got[:60]))
win32api.keybd_event(win32con.VK_CONTROL, 0, 0, 0)        # close just this tab, without saving
win32api.keybd_event(ord("W"), 0, 0, 0)
win32api.keybd_event(ord("W"), 0, win32con.KEYEVENTF_KEYUP, 0)
win32api.keybd_event(win32con.VK_CONTROL, 0, win32con.KEYEVENTF_KEYUP, 0)
pump(1.0)
for key in (ord("N"),):                                    # "Don't save" if Notepad asks
    win32api.keybd_event(key, 0, 0, 0)
    win32api.keybd_event(key, 0, win32con.KEYEVENTF_KEYUP, 0)
pump(0.8)

# ----------------------------------------------------------------- Word
word = win32com.client.DispatchEx("Word.Application")
word.Visible = True
doc = word.Documents.Add()
doc.Content.Text = "Name: "
word.Selection.EndKey(6)
pump(1.0)
to_front(word.ActiveWindow.Hwnd)
tap_right_shift()
text = doc.Content.Text.replace("\r", "\n").replace("\x0b", "\n").rstrip("\n")
check("Word: typed after the existing text", text.startswith("Name: Résumé notes 🙂"), repr(text[:40]))
check("Word: every line and indent exact", text == "Name: " + WANT, repr(text[-45:]))
doc.Close(SaveChanges=0)
word.Quit()
pump(1.0)

# ----------------------------------------------------------------- a chat box that sends on Enter
out = os.path.join(tempfile.mkdtemp(), "chat.txt")
CHAT = r'''
import sys
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QPlainTextEdit
out = sys.argv[1]
class Chat(QPlainTextEdit):
    sent = 0
    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and not (e.modifiers() & Qt.ShiftModifier):
            self.sent += 1                       # a plain Enter would send the message here
            return
        super().keyPressEvent(e)
a = QApplication([])
w = Chat(); w.setWindowTitle("Chat box test"); w.resize(500, 300); w.show(); w.activateWindow()
def save():
    open(out, "w", encoding="utf-8").write("%d\n%s" % (w.sent, w.toPlainText()))
t = QTimer(); t.timeout.connect(save); t.start(300)
QTimer.singleShot(40000, a.quit)
a.exec()
'''
chat = subprocess.Popen([sys.executable, "-c", CHAT, out])
hwnd, end = 0, time.time() + 15
while not hwnd and time.time() < end:
    pump(0.3)
    hwnd = win32gui.FindWindow(None, "Chat box test")
pump(1.0)
to_front(hwnd)
tap_right_shift()
pump(1.0)
sent, _, body = open(out, encoding="utf-8").read().partition("\n")
check("Chat box: nothing sent early (Shift+Enter lines)", sent == "0", "plain Enters: %s" % sent)
check("Chat box: typed exactly", body == WANT, repr(body[:60]))
chat.kill()

# ----------------------------------------------------------------- Shift for capitals never triggers it
before = pad.status.text()
win32api.keybd_event(0xA1, 0x36, 0, 0)
win32api.keybd_event(ord("A"), 0, 0, 0)
win32api.keybd_event(ord("A"), 0, win32con.KEYEVENTF_KEYUP, 0)
win32api.keybd_event(0xA1, 0x36, win32con.KEYEVENTF_KEYUP, 0)
pump(1.0)
check("Right Shift + a letter does not type the note", not pad.typing and pad.status.text() == before)

print("\nRESULT: %s (%d/%d)" % ("OK" if all(results) else "FAIL", sum(results), len(results)))
os._exit(0 if all(results) else 1)
