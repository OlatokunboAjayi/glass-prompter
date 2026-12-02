"""Shared, Qt-free helpers for the platform backends."""
import os
import sys

# Global shortcut keys (same letters on every OS; the modifier differs: Ctrl+Alt / Control+Option).
HOTKEY_KEYS = ("SPACE", "UP", "DOWN", "LEFT", "RIGHT", "R", "H", "E", "V", "G", "PGUP", "PGDN",
               "LBRACKET", "RBRACKET", "ENTER", "M", "BACKSLASH", "N", "F")
KEY_NAMES = {"SPACE": "Space", "UP": "Up", "DOWN": "Down", "LEFT": "Left", "RIGHT": "Right",
             "PGUP": "PgUp", "PGDN": "PgDn", "LBRACKET": "[", "RBRACKET": "]", "ENTER": "Enter",
             "BACKSLASH": "\\"}


def hotkey_label(mod, key):
    return "%s+%s" % (mod, KEY_NAMES.get(key, key))


def home_documents():
    return os.path.join(os.path.expanduser("~"), "Documents")


def mic_error(msg, blocked_markers=(), blocked_text=""):
    """Plain-English reason for a PortAudio error; each OS passes its own "blocked by privacy settings" wording."""
    if "Error querying device" in msg or "Invalid device" in msg or "-9996" in msg:
        return "No microphone found. Plug one in or pick another in Settings."
    if blocked_text and any(m in msg for m in blocked_markers):
        return blocked_text
    return msg


def launch_args(background=True):
    """Command line that starts this app again (frozen bundle or source checkout)."""
    extra = ["--background"] if background else []
    if getattr(sys, "frozen", False):
        return [sys.executable] + extra
    exe = sys.executable
    if exe.lower().endswith("python.exe"):
        exe = exe[:-len("python.exe")] + "pythonw.exe"
    return [exe, os.path.abspath(sys.argv[0])] + extra


def hard_exit(code=0):
    """End the process now, skipping all library teardown. Call it only after everything is saved and flushed.

    Python's interpreter teardown can destroy Qt objects in an unsafe order, and on Windows even os._exit()
    runs every DLL's shutdown code, which crashed (access violation) while worker threads were still busy.
    TerminateProcess skips that; elsewhere _exit() already does."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream and stream.flush()
        except Exception:                                # noqa: BLE001 - closed or missing console
            pass
    if sys.platform == "win32":
        import ctypes
        k32 = ctypes.windll.kernel32
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        k32.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        k32.TerminateProcess(k32.GetCurrentProcess(), int(code) & 0xFFFFFFFF)
    os._exit(int(code))


class HotkeyManagerBase:
    """register(hid, key) -> bool; unregister_all(); taken() -> list of keys that fell back or failed."""

    def __init__(self, app, callback):
        self.app, self.callback = app, callback
        self.ok = {}

    def register(self, hid, key):
        self.ok[hid] = False
        return False

    def unregister_all(self):
        self.ok.clear()

    def failed(self):
        return [h for h, ok in self.ok.items() if not ok]


# ------------------------------------------------------------------ notepad: type it out
TAB_SPACES = "    "
# paragraph and soft line breaks: Word's \x0b, Qt's \u2028 / \u2029, form feed, NEL; all become new lines
_BREAKS = {0x0B: "\n", 0x0C: "\n", 0x85: "\n", 0x2028: "\n", 0x2029: "\n"}


def keystrokes(text):
    """The note as what to type: [("text", run) | ("newline",)]. New lines are Shift+Enter, because a plain Enter
    sends a chat message halfway through; tabs are spaces, because Tab jumps to the next button in a browser."""
    out, run = [], []
    for ch in text.replace("\r\n", "\n").replace("\r", "\n").translate(_BREAKS).replace("\t", TAB_SPACES):
        if ch == "\n":
            if run:
                out.append(("text", "".join(run)))
                run = []
            out.append(("newline",))
        else:
            run.append(ch)
    if run:
        out.append(("text", "".join(run)))
    return out


class TapDetector:
    """A lone tap of one key: pressed and let go with no other key in between, within `max_hold` seconds.
    Holding it for capital letters (Shift+A) never counts."""

    def __init__(self, key, max_hold=0.5):
        self.key, self.max_hold = key, max_hold
        self.down_at = None

    def event(self, key, down, t):
        """Feed every key event; True when this one completes a lone tap."""
        if key == self.key:
            if down:
                if self.down_at is None:                    # key repeat sends more downs: keep the first
                    self.down_at = t
                return False
            tapped = self.down_at is not None and t - self.down_at <= self.max_hold
            self.down_at = None
            return tapped
        if down:
            self.down_at = None                             # another key while it was held: Shift+letter
        return False
