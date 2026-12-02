"""Windows backend: SetWindowDisplayAffinity, RegisterHotKey, DWM acrylic, Run-key autostart, SAPI voice."""
import ctypes
import logging
import os
import subprocess
import sys
from ctypes import wintypes

from . import common
from .common import HotkeyManagerBase, launch_args

log = logging.getLogger(__name__)

OS = "windows"
MOD = "Ctrl+Alt"
CMD = "Ctrl"
TRAY = "tray (bottom-right of the taskbar)"
WDA_NONE, WDA_EXCLUDEFROMCAPTURE = 0x00, 0x11
WM_HOTKEY = 0x0312
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x4000
VK = {"SPACE": 0x20, "LEFT": 0x25, "UP": 0x26, "RIGHT": 0x27, "DOWN": 0x28,
      "E": 0x45, "H": 0x48, "R": 0x52, "V": 0x56, "G": 0x47, "PGUP": 0x21, "PGDN": 0x22,
      "LBRACKET": 0xDB, "RBRACKET": 0xDD, "ENTER": 0x0D, "M": 0x4D, "BACKSLASH": 0xDC, "N": 0x4E, "F": 0x46}
VK_CONTROL, VK_MENU = 0x11, 0x12
CREATE_NO_WINDOW = 0x08000000

user32 = ctypes.windll.user32
user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.SetWindowDisplayAffinity.restype = wintypes.BOOL
user32.GetWindowDisplayAffinity.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowDisplayAffinity.restype = wintypes.BOOL
user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.RegisterHotKey.restype = wintypes.BOOL
user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
user32.UnregisterHotKey.restype = wintypes.BOOL
user32.GetAsyncKeyState.restype = ctypes.c_short


def _hwnd(w):
    """Native window handle, or 0 under a non-Windows Qt plugin (e.g. headless 'offscreen' in CI)."""
    if not hasattr(w, "winId"):
        return int(w)
    try:
        from PySide6.QtGui import QGuiApplication
        if QGuiApplication.platformName() != "windows":
            return 0
    except Exception:
        pass
    return int(w.winId())


def set_app_id():
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("GlassPrompter.App")
    except Exception:
        pass


SCREEN_PERMISSION_MSG = "Screen capture isn't allowed on this computer."


def screen_capture_allowed():
    return True


def request_screen_capture():
    return True


def grab_screen_png(rect=None, timeout=10):
    return None                  # Qt's own grab works here


def lower_for_dialogs(w, lowered):
    return False          # Windows/Linux: Qt's stacking already keeps dialogs on top


def prepare_window(w, above_prompter=False):
    """Nothing extra needed on Windows: Qt's Tool + StaysOnTop already does the job."""
    return True


# ------------------------------------------------------------------ screen-capture exclusion
def capture_support():
    try:
        build = sys.getwindowsversion().build
    except Exception:
        build = 0
    if build >= 19041:
        return "full", "Hidden from Zoom, Teams, Meet, OBS and screenshots."
    return "none", "Hiding from screen share needs Windows 10 version 2004 or newer."


def set_capture_excluded(w, excluded=True):
    """Hide a window from screen sharing, recording and screenshots (Windows 10 2004+)."""
    if os.environ.get("GLASSPROMPTER_ALLOW_CAPTURE") == "1":      # developer flag: screenshots for docs/tests
        excluded = False
    return bool(user32.SetWindowDisplayAffinity(_hwnd(w), WDA_EXCLUDEFROMCAPTURE if excluded else WDA_NONE))


_EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [_EnumProc, wintypes.LPARAM]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.IsWindowVisible.argtypes = [wintypes.HWND]


def exclude_all_windows(skip=()):
    """Hide EVERY visible top-level window of this process from capture, including ones Qt doesn't own
    (the Windows file picker, message boxes, menus, tooltips). `skip` = windows whose state the user controls
    (the prompter when 'Hide from screen share' is off). Returns how many windows were newly hidden."""
    if os.environ.get("GLASSPROMPTER_ALLOW_CAPTURE") == "1":
        return 0
    pid = os.getpid()
    skip_h = {int(_hwnd(w)) for w in skip if w is not None}
    found = []

    def visit(hwnd, _):
        owner = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd) and int(hwnd or 0) not in skip_h:
            found.append(hwnd)
        return True
    user32.EnumWindows(_EnumProc(visit), 0)
    n = 0
    for hwnd in found:
        d = wintypes.DWORD(0)
        if user32.GetWindowDisplayAffinity(hwnd, ctypes.byref(d)) and d.value == WDA_EXCLUDEFROMCAPTURE:
            continue
        if user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE):
            n += 1
    return n


def is_capture_excluded(w):
    d = wintypes.DWORD(0)
    if not user32.GetWindowDisplayAffinity(_hwnd(w), ctypes.byref(d)):
        return False
    return d.value == WDA_EXCLUDEFROMCAPTURE


# ------------------------------------------------------------------ click-through (ghost mode)
GWL_EXSTYLE, WS_EX_TRANSPARENT, WS_EX_LAYERED = -20, 0x20, 0x80000


def set_click_through(w, on):
    hwnd = _hwnd(w)
    get, put = user32.GetWindowLongPtrW, user32.SetWindowLongPtrW
    get.restype, get.argtypes = ctypes.c_ssize_t, [wintypes.HWND, ctypes.c_int]
    put.restype, put.argtypes = ctypes.c_ssize_t, [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    style = get(hwnd, GWL_EXSTYLE)
    new = (style | WS_EX_TRANSPARENT | WS_EX_LAYERED) if on else (style & ~WS_EX_TRANSPARENT)
    if new != style:
        put(hwnd, GWL_EXSTYLE, new)
    return bool(get(hwnd, GWL_EXSTYLE) & WS_EX_TRANSPARENT) == on


# ------------------------------------------------------------------ frosted glass
class _MARGINS(ctypes.Structure):
    _fields_ = [("l", ctypes.c_int), ("r", ctypes.c_int), ("t", ctypes.c_int), ("b", ctypes.c_int)]


class _ACCENT(ctypes.Structure):
    _fields_ = [("state", ctypes.c_int), ("flags", ctypes.c_int), ("color", ctypes.c_uint), ("anim", ctypes.c_int)]


class _WCAD(ctypes.Structure):
    _fields_ = [("attr", ctypes.c_int), ("data", ctypes.c_void_p), ("size", ctypes.c_size_t)]


DWMWA_DARK, DWMWA_CORNERS, DWMWA_BORDER, DWMWA_BACKDROP = 20, 33, 34, 38
BACKDROPS = {"none": 1, "mica": 2, "acrylic": 3}


def _dwm_int(hwnd, attr, value):
    v = ctypes.c_int(value)
    return ctypes.windll.dwmapi.DwmSetWindowAttribute(wintypes.HWND(hwnd), attr, ctypes.byref(v), ctypes.sizeof(v))


def backdrop_supported():
    """System backdrops need Windows 11 22H2 (build 22621) or newer."""
    try:
        return sys.getwindowsversion().build >= 22621
    except Exception:
        return False


def apply_backdrop(w, kind="acrylic"):
    """Frosted blur behind a translucent window. Returns 'dwm', 'accent' or '' (unsupported)."""
    hwnd = _hwnd(w)
    try:
        _dwm_int(hwnd, DWMWA_DARK, 1)
        _dwm_int(hwnd, DWMWA_CORNERS, 2)                       # rounded
        _dwm_int(hwnd, DWMWA_BORDER, -2)                       # DWMWA_COLOR_NONE: we paint our own aurora rim
        if kind == "none":
            _dwm_int(hwnd, DWMWA_BACKDROP, 1)
            _accent(hwnd, 0, 0)
            return ""
        ctypes.windll.dwmapi.DwmExtendFrameIntoClientArea(wintypes.HWND(hwnd), ctypes.byref(_MARGINS(-1, -1, -1, -1)))
        if backdrop_supported() and _dwm_int(hwnd, DWMWA_BACKDROP, BACKDROPS.get(kind, 3)) == 0:
            return "dwm"
        if _accent(hwnd, 4, 0x30140C0A):                       # Windows 10 acrylic fallback
            return "accent"
    except Exception as ex:
        log.debug("backdrop failed: %s", ex)
    return ""


def _accent(hwnd, state, abgr):
    a = _ACCENT(state, 2, abgr, 0)
    d = _WCAD(19, ctypes.cast(ctypes.pointer(a), ctypes.c_void_p), ctypes.sizeof(a))
    return bool(user32.SetWindowCompositionAttribute(wintypes.HWND(hwnd), ctypes.byref(d)))


# ------------------------------------------------------------------ global hotkeys
def key_down(vk):
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def parse_hotkey_msg(message_ptr):
    """Return the hotkey id if the native MSG is WM_HOTKEY, else None."""
    try:
        msg = wintypes.MSG.from_address(int(message_ptr))
    except Exception:
        return None
    return int(msg.wParam) if msg.message == WM_HOTKEY else None


def make_hotkeys(app, callback, widget):
    from PySide6.QtCore import QAbstractNativeEventFilter, QTimer

    class _Filter(QAbstractNativeEventFilter):
        def nativeEventFilter(self, event_type, message):
            if bytes(event_type) in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
                hid = parse_hotkey_msg(message)
                if hid is not None:
                    QTimer.singleShot(0, lambda: callback(hid))
                    return True, 0
            return False, 0

    class Manager(HotkeyManagerBase):
        """RegisterHotKey; combos another app already owns fall back to keyboard polling so they still work."""

        def __init__(self):
            super().__init__(app, callback)
            self.hwnd = _hwnd(widget)
            self.filter = _Filter()
            app.installNativeEventFilter(self.filter)
            self.poll = {}
            self.prev = {}
            self.timer = QTimer(interval=30, timeout=self._poll)

        def register(self, hid, key):
            ok = bool(user32.RegisterHotKey(self.hwnd, hid, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK[key]))
            self.ok[hid] = ok
            if not ok:
                log.warning("Ctrl+Alt+%s is taken by another app (error %s); polling instead", key,
                            ctypes.GetLastError())
                self.poll[hid] = VK[key]
                if not self.timer.isActive():
                    self.timer.start()
            return ok

        def _poll(self):
            held = key_down(VK_CONTROL) and key_down(VK_MENU)
            for hid, vk in self.poll.items():
                down = held and key_down(vk)
                if down and not self.prev.get(hid):
                    callback(hid)
                self.prev[hid] = down

        def unregister_all(self):
            for hid in list(self.ok):
                user32.UnregisterHotKey(self.hwnd, hid)
            self.timer.stop()
            self.poll.clear()
            super().unregister_all()

    return Manager()


# ------------------------------------------------------------------ start at login
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "GlassPrompter"


def launch_command():
    return " ".join('"%s"' % a if " " in a or a.endswith(".exe") else a for a in launch_args())


def set_autostart(enabled):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if enabled:
                winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, launch_command())
            else:
                try:
                    winreg.DeleteValue(k, RUN_NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError as ex:
        log.error("Autostart change failed: %s", ex)
        return False


def is_autostart():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, RUN_NAME)
            return True
    except OSError:
        return False


# ------------------------------------------------------------------ files, network, speech
def documents_dir():
    """The user's real Documents folder (follows OneDrive folder redirection)."""
    try:
        buf = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:   # CSIDL_PERSONAL
            return buf.value
    except Exception:
        pass
    return os.path.join(os.path.expanduser("~"), "Documents")


def data_base():
    return os.environ.get("APPDATA") or os.path.expanduser("~")


def network_category():
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                              "(Get-NetConnectionProfile | Select-Object -First 1).NetworkCategory"],
                             capture_output=True, text=True, timeout=8, creationflags=CREATE_NO_WINDOW)
        return out.stdout.strip()
    except Exception:
        return ""


def network_note():
    if network_category() == "Public":
        return ("This Wi-Fi is set to Public in Windows. If your phone can't connect, allow Glass Prompter through "
                "the firewall when Windows asks, or set this network to Private: Settings > Network & internet > "
                "Wi-Fi > your network.")
    return ""


def tts_command(path, wpm):
    rate = max(-10, min(10, int(round((wpm - 170) / 14.0))))         # SAPI: 0 is roughly 170 wpm
    ps = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
          "$v = $s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -like 'en-*' } | "
          "Select-Object -First 1; if ($v) { $s.SelectVoice($v.VoiceInfo.Name) }; "
          "$s.Rate = %d; $s.Speak([IO.File]::ReadAllText('%s')); $s.Dispose()" % (rate, path.replace("'", "''")))
    return "powershell", ["-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", ps]


def mic_error(msg):
    return common.mic_error(msg, ("-9999", "Unanticipated host error"),
                            "Windows blocked the microphone. Allow it in Settings > Privacy & security > Microphone > "
                            "Let desktop apps access your microphone.")


def open_mic_settings():
    os.startfile("ms-settings:privacy-microphone")


# ------------------------------------------------------------------ notepad fill
_HELD = (0x10, 0x11, 0x12, 0x5B, 0x5C)              # Shift, Ctrl, Alt, both Windows keys


def send_paste():
    """Press Ctrl+V in the app that has the keyboard. Waits for the hotkey's own Ctrl/Alt to be let go first, or
    the app would get Ctrl+Alt+V (Paste Special in Word)."""
    import time
    u = ctypes.windll.user32
    end = time.monotonic() + 2.0
    while time.monotonic() < end and any(u.GetAsyncKeyState(k) & 0x8000 for k in _HELD):
        time.sleep(0.02)
    for vk, flags in ((VK_CONTROL, 0), (0x56, 0), (0x56, 2), (VK_CONTROL, 2)):     # 0x56 = V, 2 = key up
        u.keybd_event(vk, 0, flags, 0)
    return True


# ------------------------------------------------------------------ notepad: Right Shift types it out
VK_RSHIFT, VK_SHIFT, VK_RETURN, VK_ESCAPE = 0xA1, 0x10, 0x0D, 0x1B
KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x2, 0x4


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _MOUSEINPUT(ctypes.Structure):          # only here so the union has the size Windows expects
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT)]
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


def _send(*events, gap=0.004):
    """events: (vk, scan, flags) keyboard inputs, one at a time with a small gap, like a hand on a keyboard. Sent in
    one burst, apps that read Shift's state a moment later see it already released ("9" instead of "(")."""
    import time
    u = ctypes.windll.user32
    one = (_INPUT * 1)()
    one[0].type = 1                                       # INPUT_KEYBOARD
    for i, (vk, scan, flags) in enumerate(events):
        one[0].ki = _KEYBDINPUT(vk, scan, flags, 0, 0)
        u.SendInput(1, one, ctypes.sizeof(_INPUT))
        if i < len(events) - 1:
            time.sleep(gap)
    return len(events)


def _char_keys(ch, layout=None, caps=False):
    """The keys for one character: the real key on the target window's keyboard layout when there is one (Shift+9
    for "("), as a person would type it, which every app handles; otherwise (emoji, symbols the layout lacks) the
    character itself as Unicode input. With Caps Lock on, letters take the opposite Shift."""
    u = ctypes.windll.user32
    u.VkKeyScanExW.argtypes = [wintypes.WCHAR, ctypes.c_void_p]
    u.VkKeyScanExW.restype = ctypes.c_short
    scan = u.VkKeyScanExW(ch, layout) if len(ch) == 1 and ord(ch) < 0x10000 else -1
    if scan != -1 and (scan >> 8) & 0xFF in (0, 1):     # reachable with no modifier, or with Shift only
        vk, shift = scan & 0xFF, (scan >> 8) & 1
        if caps and 0x41 <= vk <= 0x5A:                  # the A-Z keys: Caps Lock flips what Shift does
            shift ^= 1
        keys = [(vk, 0, 0), (vk, 0, KEYEVENTF_KEYUP)]
        return [(VK_SHIFT, 0, 0)] + keys + [(VK_SHIFT, 0, KEYEVENTF_KEYUP)] if shift else keys
    units, events = ch.encode("utf-16-le"), []
    for i in range(0, len(units), 2):                    # emoji are two UTF-16 units
        code = int.from_bytes(units[i:i + 2], "little")
        events += [(0, code, KEYEVENTF_UNICODE), (0, code, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)]
    return events


def type_text(text, should_stop=lambda: False, pace=0.015, shift_enter=True):
    """Type `text` into the app with the keyboard, character by character (emoji and accents included), as if typed
    by hand. New lines are Shift+Enter. Returns how many characters were typed. Any sign the person wants it to stop
    stops it at once (see `typing_interrupted`)."""
    import time
    u, typed = ctypes.windll.user32, 0
    u.GetForegroundWindow.restype = ctypes.c_void_p
    u.GetKeyboardLayout.restype = ctypes.c_void_p
    target = u.GetForegroundWindow()
    layout = u.GetKeyboardLayout(u.GetWindowThreadProcessId(ctypes.c_void_p(target), None))
    start = wintypes.POINT()
    u.GetCursorPos(ctypes.byref(start))
    for vk in STOP_KEYS:
        u.GetAsyncKeyState(vk)                            # forget presses from before we started
    global last_stop
    last_stop = ""

    def interrupted():
        global last_stop
        last_stop = "stopped from Glass Prompter" if should_stop() else typing_interrupted(target, start)
        return bool(last_stop)

    try:
        for step in common.keystrokes(text):
            if interrupted():
                return typed
            if step[0] == "newline":
                enter = [(VK_RETURN, 0, 0), (VK_RETURN, 0, KEYEVENTF_KEYUP)]
                _send(*([(VK_SHIFT, 0, 0)] + enter + [(VK_SHIFT, 0, KEYEVENTF_KEYUP)] if shift_enter else enter))
                typed += 1
                time.sleep(max(0.08, pace * 4))           # a new line makes apps redraw; letters typed
                                                          # during that get dropped or repeated
                continue
            for ch in step[1]:
                if interrupted():
                    return typed
                _send(*_char_keys(ch, layout, u.GetKeyState(0x14) & 1))  # 0x14 = Caps Lock
                typed += 1
                time.sleep(pace)
        return typed
    finally:
        _send((VK_SHIFT, 0, KEYEVENTF_KEYUP))             # however it ends, never leave Shift held down


# Esc, Right Shift (the key that started it), and the Windows keys: a Windows key held while we type would turn
# letters into system shortcuts (Win+S opens Search), so that stops typing too.
STOP_KEYS = (VK_ESCAPE, VK_RSHIFT, 0x5B, 0x5C)
MOUSE_SLACK = 20                                          # pixels: a nudge of the mouse counts, a tremor doesn't
MOUSE_STOPS = True                                        # tests that measure accuracy alone switch this off


STOP_NAMES = {VK_ESCAPE: "Esc pressed", VK_RSHIFT: "Right Shift pressed", 0x5B: "a Windows key was held",
              0x5C: "a Windows key was held"}
last_stop = ""                                            # why the last typing stopped early ("" = it finished)


def stop_reason():
    return last_stop


def typing_interrupted(target, start):
    """Why the person wants typing to stop, or "" to keep going: Esc or Right Shift (held, or tapped since the last
    check), a Windows key, another window in front (they clicked away, so the rest must not land there), or the
    mouse moved or clicked."""
    u = ctypes.windll.user32
    for vk in STOP_KEYS:
        if u.GetAsyncKeyState(vk) & 0x8001:
            return STOP_NAMES[vk]
    front = u.GetForegroundWindow()
    if front != target:
        title, cls = ctypes.create_unicode_buffer(80), ctypes.create_unicode_buffer(64)
        u.GetWindowTextW(ctypes.c_void_p(front), title, 80)
        u.GetClassNameW(ctypes.c_void_p(front), cls, 64)
        name = title.value or cls.value or "a window with no name"
        return "another window came to the front (%s)" % name
    if MOUSE_STOPS and any(u.GetAsyncKeyState(b) & 0x8000 for b in (0x01, 0x02, 0x04)):
        return "a mouse button was pressed"
    pos = wintypes.POINT()
    u.GetCursorPos(ctypes.byref(pos))
    if MOUSE_STOPS and (abs(pos.x - start.x) > MOUSE_SLACK or abs(pos.y - start.y) > MOUSE_SLACK):
        return "the mouse moved"
    return ""


class _KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


_HookProc = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)


class TapWatch:
    """Calls `callback()` (on its own thread) when Right Shift is tapped on its own, from any app. Uses a low-level
    keyboard hook: it only looks at keys, passes every one through untouched, and records nothing."""

    def __init__(self, callback, key=VK_RSHIFT):
        import threading
        self.callback, self.detector = callback, common.TapDetector(key)
        self._tid = 0
        self._proc = _HookProc(self._on_key)              # kept alive: Windows calls it for every key
        self._thread = threading.Thread(target=self._run, name="right-shift-watch", daemon=True)
        self._thread.start()

    def _on_key(self, code, wparam, lparam):
        import time
        if code == 0:
            k = ctypes.cast(lparam, ctypes.POINTER(_KBDLLHOOKSTRUCT)).contents
            down = wparam in (0x0100, 0x0104)             # WM_KEYDOWN, WM_SYSKEYDOWN
            if self.detector.event(k.vkCode, down, time.monotonic()):
                try:
                    self.callback()
                except Exception as e:                    # noqa: BLE001 - never break the keyboard
                    log.warning("Right Shift action failed: %s", e)
        return ctypes.windll.user32.CallNextHookEx(None, code, wparam, lparam)

    def _run(self):
        u, k32 = ctypes.windll.user32, ctypes.windll.kernel32
        self._tid = k32.GetCurrentThreadId()
        u.SetWindowsHookExW.restype = ctypes.c_void_p
        u.SetWindowsHookExW.argtypes = [ctypes.c_int, _HookProc, ctypes.c_void_p, wintypes.DWORD]
        u.CallNextHookEx.restype = ctypes.c_ssize_t
        u.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
        k32.GetModuleHandleW.restype = ctypes.c_void_p
        hook = u.SetWindowsHookExW(13, self._proc, k32.GetModuleHandleW(None), 0)    # WH_KEYBOARD_LL
        if not hook:
            log.warning("Right Shift watch unavailable (error %d)", k32.GetLastError())
            return
        msg = wintypes.MSG()
        while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            pass
        u.UnhookWindowsHookEx(ctypes.c_void_p(hook))

    def stop(self):
        """Remove the hook (waits up to a second, so it is really gone before anything is typed)."""
        if self._tid:
            ctypes.windll.user32.PostThreadMessageW(self._tid, 0x0012, 0, 0)          # WM_QUIT
        self._thread.join(1.0)


def start_tap_watch(callback):
    return TapWatch(callback)
