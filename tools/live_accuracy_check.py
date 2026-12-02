"""Accuracy check of Right Shift typing with complex code (Windows, pywin32, Edge).

    python tools/live_accuracy_check.py [runs]

Safety first: it types only into windows it opens itself: a desktop chat box and an Edge chat page in a throwaway
profile, both sending on a plain Enter like Claude. Before every key it presses it checks that one of its own
windows is in front, and aborts otherwise. No Notepad, no Ctrl shortcuts, nothing saved.

Each run reports whether typing finished and whether the result matches the note character for character. A run the
typist stopped (the mouse moved, a window popped up) is reported as interrupted, separately from a wrong character.
"""
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["GLASSPROMPTER_HOME"] = tempfile.mkdtemp(prefix="gp_acc_")

import win32api  # noqa: E402
import win32con  # noqa: E402
import win32gui  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from glassprompter import app as gpapp, config  # noqa: E402
from glassprompter.platform import windows as typist  # noqa: E402
from glassprompter.platform.common import TAB_SPACES  # noqa: E402

typist.MOUSE_STOPS = False      # accuracy only: someone using the mouse meanwhile must not cut runs short
from glassprompter.ui import theme  # noqa: E402

CODE = (
    "@dataclass(frozen=True)\n"
    "class Order:\n"
    "    id: int\n"
    "    items: list[dict[str, float]] = field(default_factory=list)\n"
    "\n"
    "    def total(self, tax: float = 0.0825) -> float:\n"
    "        \"\"\"Sum with tax; skips {\"void\": True} lines.\"\"\"\n"
    "        s = sum(i[\"price\"] * i.get(\"qty\", 1) for i in self.items if not i.get(\"void\"))\n"
    "        return round(s * (1 + tax), 2)\n"
    "\n"
    "\n"
    "PATTERN = re.compile(r\"^(?P<k>[\\w.-]+)\\s*=\\s*'(?P<v>[^']*)'$\")\n"
    "print(f\"{Order(1).total():>10.2f} | {PATTERN.pattern!r}\")\n"
    "\n"
    "const fetchAll = async (urls, {retries = 3} = {}) => {\n"
    "  // back off on 429; `${u}` keeps the query\n"
    "  for (const u of urls) {\n"
    "\tlet n = 0;\n"
    "\twhile (n++ < retries) { if ((await fetch(`${u}?t=${Date.now()}`)).status !== 429) break; }\n"
    "  }\n"
    "};\n"
    "{\"name\": \"glass\", \"tags\": [\"a\", \"b\"], \"nested\": {\"ok\": true, \"n\": -1.5e-3}}\n"
    "SELECT o.id, SUM(l.qty * l.price) AS total FROM orders o JOIN lines l ON l.order_id = o.id GROUP BY o.id;\n"
    "grep -E '^[a-z]+$' words.txt | sort -u > \"$HOME/out list.txt\" && echo \"done: $?\"   \n"
    "      \n"
    "~!@#$%^&*()_+-=[]{}\\|;:'\",.<>/?`\n"
    "naïve café — 中文 العربية ✓ 👨‍👩‍👧\n"
    "long: " + "abcdefghij" * 21 + "\n"
    "end")
WANT = CODE.replace("\t", TAB_SPACES)
RUNS = int(sys.argv[1]) if len(sys.argv) > 1 else 3
ours, rows = set(), []

app = QApplication(sys.argv[:1])
app.setStyle("Fusion")
app.setStyleSheet(theme.app_qss())


def pump(seconds):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def first_diff(got):
    for i, (x, y) in enumerate(zip(got, WANT)):
        if x != y:
            return "at %d: typed %r, note has %r" % (i, got[max(0, i - 10):i + 10], WANT[max(0, i - 10):i + 10])
    return "" if got == WANT else "%d of %d characters" % (len(got), len(WANT))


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


def tap_right_shift():
    if win32gui.GetForegroundWindow() not in ours:
        print("ABORT: a window that isn't ours is in front; stopping", flush=True)
        os._exit(2)
    win32api.keybd_event(0xA1, 0x36, 0, 0)
    time.sleep(0.05)
    win32api.keybd_event(0xA1, 0x36, win32con.KEYEVENTF_KEYUP, 0)
    events, stop_rec = [], threading.Event()
    threading.Thread(target=record, args=(events, stop_rec), daemon=True).start()
    pump(0.4)
    end = time.time() + 180
    while pad.typing and time.time() < end:
        pump(0.2)
    stop_rec.set()
    pump(0.8)
    if events:
        print("    what happened during this run (seconds after the start):", flush=True)
        for line in events[:12]:
            print("      " + line, flush=True)
        if len(events) > 12:
            print("      ... %d more" % (len(events) - 12), flush=True)
    return pad.status.text()


def program_of(hwnd):
    """The program that owns a window, by file name (read-only)."""
    import win32process
    try:
        _tid, pid = win32process.GetWindowThreadProcessId(hwnd)
        h = win32api.OpenProcess(0x1000, False, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
        try:
            return os.path.basename(win32process.GetModuleFileNameEx(h, 0)) + " (pid %d)" % pid
        finally:
            win32api.CloseHandle(h)
    except Exception:                                     # noqa: BLE001
        return "unknown program"


def record(events, stop):
    """Every 50 ms: note a new window in front (title and program) and any mouse movement, for the report."""
    t0, front, pos = time.time(), win32gui.GetForegroundWindow(), win32api.GetCursorPos()
    while not stop.is_set():
        time.sleep(0.05)
        f, p = win32gui.GetForegroundWindow(), win32api.GetCursorPos()
        if f != front:
            events.append("%5.2f  window in front: %r from %s" % (time.time() - t0, win32gui.GetWindowText(f)[:50],
                                                                  program_of(f)))
            front = f
        if p != pos:
            events.append("%5.2f  mouse moved %+d,%+d to %s" % (time.time() - t0, p[0] - pos[0], p[1] - pos[1], p))
            pos = p


def wait_window(title, secs=30):
    end = time.time() + secs
    while time.time() < end:
        h = win32gui.FindWindow(None, title)
        if h:
            return h
        pump(0.3)
    return 0


# ----------------------------------------------------------------- targets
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
w = Chat(); w.setWindowTitle(title); w.resize(760, 520); w.show()
def save():
    open(out, "w", encoding="utf-8").write("%d\n%s" % (w.sent, w.toPlainText()))
t = QTimer(); t.timeout.connect(save); t.start(200)
QTimer.singleShot(300000, a.quit)
a.exec()
'''


def desktop_run(n):
    title = "Glass accuracy test %d" % n
    out = os.path.join(tempfile.mkdtemp(), "chat.txt")
    proc = subprocess.Popen([sys.executable, "-c", CHAT, title, out])
    h = wait_window(title)
    ours.add(h)
    pump(1.0)
    to_front(h)
    status = tap_right_shift()
    pump(0.5)
    sent, _, got = open(out, encoding="utf-8").read().partition("\n")
    proc.kill()
    ours.discard(h)
    return status, int(sent) if sent.strip().isdigit() else 0, got


PAGE = b"""<!doctype html><title>%s</title>
<textarea id=t autofocus style="width:96vw;height:90vh" spellcheck=false></textarea><script>
let sent = 0;
t.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sent++; } });
setInterval(() => fetch('/save', {method: 'POST', body: JSON.stringify({sent, v: t.value})}), 200);
</script>"""
seen = {}
page_title = ["Glass accuracy browser"]


class Page(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(PAGE % page_title[0].encode())

    def do_POST(self):
        seen.update(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(204)
        self.end_headers()

    def log_message(self, *args):
        pass


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
threading.Thread(target=srv.serve_forever, daemon=True).start()
EDGE = next((p for p in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                         r"C:\Program Files\Microsoft\Edge\Application\msedge.exe") if os.path.exists(p)), None)


def browser_run(n):
    page_title[0] = "Glass accuracy browser %d" % n
    seen.clear()
    profile = tempfile.mkdtemp(prefix="gp_edge_")
    proc = subprocess.Popen([EDGE, "--user-data-dir=" + profile, "--no-first-run", "--no-default-browser-check",
                             "--disable-features=msEdgeAutofill", "--app=http://127.0.0.1:%d/" % srv.server_address[1]])
    h = wait_window(page_title[0])
    ours.add(h)
    pump(2.5)
    to_front(h)
    status = tap_right_shift()
    pump(1.0)
    got = seen.get("v", "").replace("\r\n", "\n")
    sent = seen.get("sent", -1)
    # close Edge and everything it opened (only this test's own profile), so no leftover window steals focus later
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
    ours.discard(h)
    pump(1.5)
    shutil.rmtree(profile, ignore_errors=True)
    return status, sent, got


# ----------------------------------------------------------------- run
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
pad.edit.setPlainText(CODE)
pad.hide()
pump(0.5)
targets = [("desktop chat box", desktop_run)] + ([("Edge chat box", browser_run)] if EDGE else [])
for n in range(1, RUNS + 1):
    for name, run in targets:
        status, sent, got = run(n)
        finished = status.startswith("Typed")
        exact = got == WANT
        rows.append((name, finished, exact, sent))
        print("run %d %-17s %-11s %-6s early sends: %s  %s" % (
            n, name, "finished" if finished else "INTERRUPTED", "EXACT" if exact else "WRONG", sent,
            status if not finished else first_diff(got)), flush=True)

done = [r for r in rows if r[1]]
wrong = [r for r in done if not r[2] or r[3] != 0]
print("\n%d runs: %d finished, %d interrupted, %d finished with a wrong character or an early send"
      % (len(rows), len(done), len(rows) - len(done), len(wrong)))
print("RESULT: %s" % ("OK" if done and not wrong and len(done) == len(rows) else "NOT YET"))
os._exit(0 if done and not wrong and len(done) == len(rows) else 1)
