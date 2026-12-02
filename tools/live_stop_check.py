"""Live check that every emergency stop halts Right Shift typing at once (Windows, pywin32).

    python tools/live_stop_check.py

Safety first: it types only into chat-box test windows it opens itself (unique titles), checks before every key it
presses that one of them is in front and aborts otherwise, sends no Ctrl shortcuts, never uses Notepad or any of
your windows, saves nothing, and puts the mouse back after the mouse test.
"""
import os
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["GLASSPROMPTER_HOME"] = tempfile.mkdtemp(prefix="gp_stop_")

import win32api  # noqa: E402
import win32con  # noqa: E402
import win32gui  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from glassprompter import app as gpapp, config  # noqa: E402
from glassprompter.ui import theme  # noqa: E402

NOTE = "\n".join("line %02d: total = sum(x * 2 for x in range(%d))  # check" % (i, i) for i in range(40))
results, ours = [], set()


def check(name, ok, detail=""):
    results.append(ok)
    print("%-50s %s  %s" % (name, "PASS" if ok else "FAIL", detail), flush=True)


app = QApplication(sys.argv[:1])
app.setStyle("Fusion")
app.setStyleSheet(theme.app_qss())


def pump(seconds):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def guard():
    """Never press a key unless one of our own test windows is in front."""
    if win32gui.GetForegroundWindow() not in ours:
        print("ABORT: a window that isn't ours came to the front; stopping the test", flush=True)
        os._exit(2)


def press(vk, scan=0):
    guard()
    win32api.keybd_event(vk, scan, 0, 0)
    time.sleep(0.05)
    win32api.keybd_event(vk, scan, win32con.KEYEVENTF_KEYUP, 0)


CHAT = r'''
import sys
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QPlainTextEdit
title, out = sys.argv[1], sys.argv[2]
class Chat(QPlainTextEdit):
    sent = 0
    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and not (e.modifiers() & Qt.ShiftModifier):
            self.sent += 1
            return
        super().keyPressEvent(e)
a = QApplication([])
w = Chat(); w.setWindowTitle(title); w.resize(640, 420); w.move(%d, 120); w.show()
def save():
    open(out, "w", encoding="utf-8").write("%%d\n%%s" %% (w.sent, w.toPlainText()))
t = QTimer(); t.timeout.connect(save); t.start(150)
QTimer.singleShot(120000, a.quit)
a.exec()
'''


def chat_window(n, x=160):
    title = "Glass stop test %d" % n
    out = os.path.join(tempfile.mkdtemp(), "chat.txt")
    proc = subprocess.Popen([sys.executable, "-c", CHAT % x, title, out])
    end, h = time.time() + 15, 0
    while not h and time.time() < end:
        pump(0.2)
        h = win32gui.FindWindow(None, title)
    ours.add(h)
    pump(0.6)
    return proc, h, out


def to_front(h):
    for _ in range(6):
        win32api.keybd_event(win32con.VK_MENU, 0, 0, 0)
        try:
            win32gui.SetForegroundWindow(h)
        except Exception:                                   # noqa: BLE001
            pass
        win32api.keybd_event(win32con.VK_MENU, 0, win32con.KEYEVENTF_KEYUP, 0)
        pump(0.4)
        if win32gui.GetForegroundWindow() == h:
            return True
    return False


def read(out):
    pump(0.4)
    sent, _, body = open(out, encoding="utf-8").read().partition("\n")
    return int(sent), body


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
pad.edit.setPlainText(NOTE)
pad.hide()
pump(0.5)


def diff(body):
    for i, (x, y) in enumerate(zip(body, NOTE)):
        if x != y:
            return "differs at %d: typed %r, note has %r" % (i, body[max(0, i - 8):i + 8], NOTE[max(0, i - 8):i + 8])
    return "exact prefix" if NOTE.startswith(body) else "longer than the note"


def scenario(n, label, do_stop):
    proc, h, out = chat_window(n)
    if not to_front(h):
        check(label, False, "couldn't bring the test window to the front")
        proc.kill()
        return
    press(0xA1, 0x36)                                       # Right Shift: start typing
    pump(2.0)
    started = read(out)[1]
    t0 = time.time()
    do_stop()
    end = time.time() + 5
    while pad.typing and time.time() < end:
        pump(0.05)
    took = time.time() - t0
    pump(0.8)
    sent, body = read(out)
    after = len(body) - len(started)
    check("%s: typing stops" % label, not pad.typing and pad.status.text().startswith("Stopped"),
          "%.2f s, %s" % (took, pad.status.text()))
    check("%s: text so far is exact, nothing sent" % label,
          0 < len(body) < len(NOTE) and NOTE.startswith(body) and sent == 0, "%d chars, +%d after the stop; %s"
          % (len(body), after, diff(body)))
    proc.kill()
    ours.discard(h)
    pump(0.5)


scenario(1, "Esc", lambda: press(win32con.VK_ESCAPE))
scenario(2, "Right Shift again", lambda: press(0xA1, 0x36))
scenario(3, "Stop button", pad.stop)
scenario(4, "Ctrl+Alt+F", lambda: ctl.on_hotkey(19))

home = win32api.GetCursorPos()
scenario(5, "Mouse nudge", lambda: win32api.SetCursorPos((home[0] + 60, home[1] + 40)))
win32api.SetCursorPos(home)

other_proc, other_h, other_out = chat_window(9, x=860)    # a second test window to click into
pump(2.0)                                                 # let it finish opening before the test starts
scenario(6, "Clicking another window", lambda: to_front(other_h))
_, leaked = read(other_out)
check("Clicking another window: nothing lands there", leaked == "", repr(leaked[:30]))
other_proc.kill()

held = [hex(vk) for vk in (0x10, 0xA0, 0xA1, 0x11, 0x12, 0x5B, 0x5C) if win32api.GetAsyncKeyState(vk) & 0x8000]
check("No key left held down afterwards", not held, ", ".join(held) or "none")

print("\nRESULT: %s (%d/%d)" % ("OK" if all(results) else "FAIL", sum(results), len(results)))
os._exit(0 if all(results) else 1)
