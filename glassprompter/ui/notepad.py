"""The invisible notepad: paste or type (or send from the phone), then fill it into whatever app has the cursor.

Like every Glass window it is hidden from screen sharing. Pasted text keeps its formatting (Word styles, code
indentation). Filling puts the note on the clipboard as rich text and plain text, presses Ctrl+V (Cmd+V on a Mac)
in the app you were typing in, then puts your old clipboard back. A selection fills only that part.
"""
import threading

from PySide6.QtCore import QMimeData, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QHBoxLayout, QTextEdit, QVBoxLayout

from .. import platform as native
from .dialogs import BaseDialog, button, label

FILL_KEY = native.hotkey_label(native.MOD, "F")
STOP_SHORT = "Esc, Right Shift or a mouse nudge stops it"
STOP_HINT = "Typing stops the moment you press Esc or Right Shift, move the mouse, click anywhere or press %s."


MONO = "font-family:'Consolas','Courier New',monospace;"


def fill_payload(edit):
    """-> (html, plain) of the selection, or of the whole note when nothing is selected."""
    cur = edit.textCursor()
    if cur.hasSelection():
        frag = cur.selection()
        html, plain = frag.toHtml(), frag.toPlainText().replace(" ", "\n")
    else:
        html, plain = edit.toHtml(), edit.toPlainText()
    # Qt names code's font just 'monospace'; Word doesn't know that name and falls back to its default font
    return html.replace("font-family:'monospace';", MONO), plain


class Notepad(BaseDialog):
    typed = Signal(int, int)                               # (characters typed, characters in the note)

    def __init__(self, controller):
        super().__init__(None, "Notepad", resizable=True)
        self.c = controller
        self.resize(520, 440)
        self.setMinimumWidth(360)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 14, 20, 16)
        lay.setSpacing(10)
        lay.addWidget(label("Paste or type here, or send from your phone. Click where it should go (a chat box, "
                            "Word, anywhere), then tap Right Shift to type it out, or press %s to paste it with "
                            "its formatting. Select part of the note to use only that. " + STOP_HINT
                            % FILL_KEY, "muted", True))
        self.edit = QTextEdit()
        self.edit.setAccessibleName("Notepad")
        self.edit.setAcceptRichText(True)                  # pasted formatting stays: Word styles, code layout
        self.edit.setTabStopDistance(4 * self.edit.fontMetrics().horizontalAdvance(" "))
        self.edit.setPlaceholderText("Paste text or code here" + chr(0x2026))
        self.edit.setStyleSheet("QTextEdit { font-size: 14px; padding: 10px; background: rgba(255,255,255,10); "
                                "border: 1px solid rgba(255,255,255,30); border-radius: 10px; }")
        lay.addWidget(self.edit, 1)
        row = QHBoxLayout()
        self.status = label("", "muted")
        row.addWidget(self.status, 1)
        row.addWidget(button("Clear", self.edit.clear))
        row.addWidget(button("Fill in 3 s", self.fill_later))
        self.stop_btn = button("Stop typing", self.stop, danger=True)
        self.stop_btn.hide()                               # only while typing
        row.addWidget(self.stop_btn)
        lay.addLayout(row)
        self._saved_clip = None
        self.typing, self._stop = False, False
        self.typed.connect(self._typed)

    def stop(self):
        """The emergency stop: Stop button, tray menu, or the fill shortcut pressed while typing."""
        if self.typing:
            self._stop = True
            self.status.setText("Stopping" + chr(0x2026))
        return self.typing

    def type_out(self):
        """Type the note (or its selection) into the app with the cursor, character by character."""
        if self.typing:
            return True
        _html, plain = fill_payload(self.edit)
        if not plain.strip():
            self.status.setText("The notepad is empty")
            return False
        self.typing, self._stop = True, False
        self.stop_btn.show()
        self.status.setText("Typing %d characters%s %s" % (len(plain), chr(0x2026), STOP_SHORT))
        # every key we type would pass through the Right Shift hook, and its small delay makes apps repeat letters:
        # take it off while typing, put it back after (Esc is read directly, without the hook)
        self._rehook = getattr(self.c, "tap_watch", None) is not None
        if self._rehook:
            self.c.tap_watch.stop()
            self.c.tap_watch = None

        def run():
            n = native.type_text(plain, lambda: self._stop)
            steps = native.keystrokes(plain)
            self.typed.emit(-1 if n is None else n, sum(len(s[1]) if s[0] == "text" else 1 for s in steps))
        threading.Thread(target=run, name="notepad-typing", daemon=True).start()
        return True

    def _typed(self, n, total):
        self.typing = False
        self.stop_btn.hide()
        if getattr(self, "_rehook", False) and self.c.cfg.s.notepad_right_shift:
            self.c.tap_watch = native.start_tap_watch(self.c.rightShiftTapped.emit)
        if n < 0:                                          # this system can't type for us: paste instead
            self.fill()
        elif n < total:
            why = native.stop_reason()
            self.status.setText("Stopped after %d of %d characters%s" % (n, total, ": " + why if why else ""))
        else:
            self.status.setText("Typed %d characters" % total)

    def add_text(self, text):
        """From the phone: added on a new line, plain, so code keeps its spacing."""
        if not text:
            return
        cur = self.edit.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        if not self.edit.document().isEmpty():
            cur.insertBlock()
        mono = any(line.startswith(("    ", "\t")) for line in text.splitlines())
        fmt = cur.charFormat()
        if mono:                                           # indented lines read as code: keep a fixed-width font
            fmt.setFontFamilies(["Cascadia Code", "Consolas", "Menlo", "monospace"])
        cur.insertText(text, fmt)
        self.status.setText("Added from your phone")

    def fill_later(self):
        """The button: there is no "app you were in" while this window has the focus, so give a moment to click."""
        for i in (3, 2, 1):
            QTimer.singleShot((3 - i) * 1000, lambda i=i: self.status.setText("Click where it goes" + chr(0x2026) +
                                                                                 " %d" % i))
        QTimer.singleShot(3000, self.fill)

    def fill(self):
        html, plain = fill_payload(self.edit)
        if not plain.strip():
            self.status.setText("The notepad is empty")
            return False
        clip = QGuiApplication.clipboard()
        old = clip.mimeData()
        self._saved_clip = _copy_mime(old) if old is not None else None
        mime = QMimeData()
        mime.setHtml(html)
        mime.setText(plain)
        clip.setMimeData(mime)
        ok = native.send_paste()
        self.status.setText("Filled %d characters" % len(plain) if ok else
                            "Couldn't press paste here. The note is on the clipboard: press Ctrl+V.")
        if ok:
            QTimer.singleShot(1200, self._restore_clipboard)  # after the target app has read it
        return ok

    def _restore_clipboard(self):
        if self._saved_clip is not None:
            QGuiApplication.clipboard().setMimeData(self._saved_clip)
            self._saved_clip = None


def _copy_mime(src):
    out = QMimeData()
    for fmt in src.formats():
        out.setData(fmt, src.data(fmt))
    return out


