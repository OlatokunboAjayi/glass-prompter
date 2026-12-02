import os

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
    return p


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
