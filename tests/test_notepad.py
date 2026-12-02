import os
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtGui import QGuiApplication, QTextCursor  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from glassprompter import platform as native  # noqa: E402
from glassprompter.ui import notepad  # noqa: E402


@pytest.fixture
def pad(monkeypatch):
    QApplication.instance() or QApplication([])
    pressed = []
    monkeypatch.setattr(native, "send_paste", lambda: pressed.append(1) or True)
    p = notepad.Notepad(None)
    p.pressed = pressed
    yield p
    # leave nothing behind: a window or clipboard data still alive when Qt shuts down crashes the test process
    p.close()
    p.deleteLater()
    QGuiApplication.clipboard().clear()
    QApplication.processEvents()


def test_fill_pastes_the_whole_note_with_formatting_then_restores_the_clipboard(pad):
    clip = QGuiApplication.clipboard()
    clip.setText("what I had copied")
    pad.edit.setHtml("<p><b>Bold heading</b></p><pre>def hi():\n    return 1</pre>")
    assert pad.fill() is True and pad.pressed == [1]
    mime = clip.mimeData()
    assert "def hi():\n    return 1" in mime.text()              # code keeps its indentation for plain editors
    assert "font-weight" in mime.html() or "<b>" in mime.html()  # and Word gets the formatting
    pad._restore_clipboard()
    assert clip.text() == "what I had copied"


def test_a_selection_fills_only_that_part(pad):
    pad.edit.setPlainText("first line\nsecond line")
    cur = pad.edit.textCursor()
    cur.movePosition(QTextCursor.MoveOperation.Start)
    cur.movePosition(QTextCursor.MoveOperation.EndOfLine, QTextCursor.MoveMode.KeepAnchor)
    pad.edit.setTextCursor(cur)
    html, plain = notepad.fill_payload(pad.edit)
    assert plain == "first line" and "second" not in html


def test_empty_note_presses_nothing(pad):
    assert pad.fill() is False and pad.pressed == []


def test_phone_text_is_appended_and_code_stays_monospaced(pad):
    pad.add_text("Intro paragraph")
    pad.add_text("if x:\n    run()")
    assert pad.edit.toPlainText() == "Intro paragraph\nif x:\n    run()"
    fam = pad.edit.document().lastBlock().charFormat().fontFamilies() or []
    cur = pad.edit.textCursor()
    cur.movePosition(QTextCursor.MoveOperation.End)
    assert any("Consolas" in f or "monospace" in f for f in (cur.charFormat().fontFamilies() or fam))


def test_notepad_hotkeys_are_registered():
    from glassprompter import app
    actions = dict((a, k) for k, a in app.HOTKEYS.values())
    assert actions["notepad"] == "N" and actions["fill"] == "F"
    assert {"N", "F"} <= set(native.HOTKEY_KEYS)


def test_keystrokes_keep_every_character_and_make_new_lines_safe_for_chat_boxes():
    from glassprompter.platform.common import keystrokes
    assert keystrokes("Hi\nthere") == [("text", "Hi"), ("newline",), ("text", "there")]
    assert keystrokes("a\r\n\r\nb") == [("text", "a"), ("newline",), ("newline",), ("text", "b")]
    assert keystrokes("def f():\n\treturn 1") == [("text", "def f():"), ("newline",), ("text", "    return 1")]
    assert keystrokes("emoji \U0001F600 ok") == [("text", "emoji \U0001F600 ok")]


def test_only_a_lone_right_shift_tap_counts():
    from glassprompter.platform.common import TapDetector
    RS, A = 0xA1, 0x41
    t = TapDetector(RS)
    assert t.event(RS, True, 0.0) is False and t.event(RS, False, 0.1) is True          # tap
    assert t.event(RS, True, 1.0) is False and t.event(A, True, 1.05) is False          # Shift+A for a capital
    assert t.event(A, False, 1.1) is False and t.event(RS, False, 1.2) is False
    assert t.event(RS, True, 2.0) is False and t.event(RS, True, 2.03) is False         # held: key repeat
    assert t.event(RS, False, 3.0) is False                                              # held too long


@pytest.mark.skipif(not sys.platform.startswith("win"), reason="Windows typing")
def test_every_stop_signal_interrupts_typing(monkeypatch):
    import ctypes
    from glassprompter.platform import windows as w

    class Fake:
        held, front, pos, buttons = set(), 1, (100, 100), set()

        def GetAsyncKeyState(self, vk):
            return 0x8000 if vk in self.held or vk in self.buttons else 0

        def GetForegroundWindow(self):
            return self.front

        def GetCursorPos(self, ref):
            ref._obj.x, ref._obj.y = self.pos
            return 1

        def GetWindowTextW(self, hwnd, buf, n):
            buf.value = "Other app"
            return 9

        def GetClassNameW(self, hwnd, buf, n):
            buf.value = "OtherClass"
            return 10
    fake = Fake()
    monkeypatch.setattr(ctypes, "windll", type("W", (), {"user32": fake})())
    start = w.wintypes.POINT(100, 100)
    assert w.typing_interrupted(1, start) == ""                          # nothing touched: keep typing
    for vk in (w.VK_ESCAPE, w.VK_RSHIFT, 0x5B, 0x5C):                    # Esc, Right Shift, both Windows keys
        fake.held = {vk}
        assert w.typing_interrupted(1, start) == w.STOP_NAMES[vk], hex(vk)
    fake.held = set()
    fake.front = 2                                                       # clicked into another window
    assert w.typing_interrupted(1, start) == "another window came to the front (Other app)"
    fake.front = 1
    fake.pos = (100 + w.MOUSE_SLACK + 5, 100)                            # grabbed the mouse
    assert w.typing_interrupted(1, start)
    fake.pos = (103, 98)                                                 # a tremor is not a stop
    assert not w.typing_interrupted(1, start)
    fake.buttons = {0x01}                                                # clicked
    assert w.typing_interrupted(1, start)


@pytest.mark.skipif(not sys.platform.startswith("win"), reason="Windows typing")
def test_stopped_typing_sends_nothing_but_releases_shift(monkeypatch):
    from glassprompter.platform import windows as w
    sent = []
    monkeypatch.setattr(w, "_send", lambda *ev, **kw: sent.append(ev))
    assert w.type_text("hello\nworld", should_stop=lambda: True) == 0
    assert sent == [((w.VK_SHIFT, 0, w.KEYEVENTF_KEYUP),)]               # only the safety Shift release


def test_stop_button_and_shortcut_stop_typing(pad):
    pad.edit.setPlainText("x" * 50)
    pad.typing = True
    pad.stop_btn.show()
    assert pad.stop() is True and pad._stop is True
    pad._typed(10, 50)
    assert not pad.typing and pad.status.text().startswith("Stopped after 10 of 50 characters")
    assert pad.stop() is False                                           # nothing to stop any more
