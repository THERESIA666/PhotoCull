"""Custom key sequence recorder widget supporting single keys, combinations, and disabling."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QKeyEvent, QKeySequence
from PyQt6.QtWidgets import QHBoxLayout, QPushButton, QWidget


_MODIFIER_KEYS = {
    Qt.Key.Key_Control,
    Qt.Key.Key_Shift,
    Qt.Key.Key_Alt,
    Qt.Key.Key_Meta,
    Qt.Key.Key_AltGr,
    Qt.Key.Key_CapsLock,
    Qt.Key.Key_NumLock,
    Qt.Key.Key_ScrollLock,
}

# Map shifted US punctuation back to base key so Shift+1 records cleanly as Shift+1, not Shift+!
_SHIFTED_DIGIT_MAP = {
    Qt.Key.Key_Exclam: Qt.Key.Key_1,
    Qt.Key.Key_At: Qt.Key.Key_2,
    Qt.Key.Key_NumberSign: Qt.Key.Key_3,
    Qt.Key.Key_Dollar: Qt.Key.Key_4,
    Qt.Key.Key_Percent: Qt.Key.Key_5,
    Qt.Key.Key_AsciiCircum: Qt.Key.Key_6,
    Qt.Key.Key_Ampersand: Qt.Key.Key_7,
    Qt.Key.Key_Asterisk: Qt.Key.Key_8,
    Qt.Key.Key_ParenLeft: Qt.Key.Key_9,
    Qt.Key.Key_ParenRight: Qt.Key.Key_0,
    Qt.Key.Key_AsciiTilde: Qt.Key.Key_QuoteLeft,
    Qt.Key.Key_Underscore: Qt.Key.Key_Minus,
    Qt.Key.Key_Plus: Qt.Key.Key_Equal,
}


def key_event_to_portable_str(event: QKeyEvent) -> str:
    """Convert a QKeyEvent into a normalized QKeySequence PortableText string (e.g. 'Ctrl+1', 'Right')."""
    key = event.key()
    if key in _MODIFIER_KEYS or key == Qt.Key.Key_unknown or key == 0:
        return ""

    mods = event.modifiers()
    # Ignore KeypadModifier so numpad digits/arrows match cleanly
    clean_mods = Qt.KeyboardModifier(0)
    if mods & Qt.KeyboardModifier.ControlModifier:
        clean_mods |= Qt.KeyboardModifier.ControlModifier
    if mods & Qt.KeyboardModifier.ShiftModifier:
        clean_mods |= Qt.KeyboardModifier.ShiftModifier
    if mods & Qt.KeyboardModifier.AltModifier:
        clean_mods |= Qt.KeyboardModifier.AltModifier
    if mods & Qt.KeyboardModifier.MetaModifier:
        clean_mods |= Qt.KeyboardModifier.MetaModifier

    if (clean_mods & Qt.KeyboardModifier.ShiftModifier) and key in _SHIFTED_DIGIT_MAP:
        key = _SHIFTED_DIGIT_MAP[key]

    combo = Qt.Key(key) | clean_mods
    seq = QKeySequence(combo)
    return seq.toString(QKeySequence.SequenceFormat.PortableText).strip()


def normalize_shortcut_str(seq_str: str) -> str:
    """Normalize any user/config shortcut string into canonical PortableText."""
    s = (seq_str or "").strip()
    if not s:
        return ""
    return QKeySequence(s).toString(QKeySequence.SequenceFormat.PortableText).strip()


class KeyRecorderButton(QPushButton):
    """Button that enters key-recording mode on click and emits the captured shortcut."""

    shortcut_changed = pyqtSignal(str)

    def __init__(self, shortcut: str = "", parent=None) -> None:
        super().__init__(parent)
        self._shortcut = normalize_shortcut_str(shortcut)
        self._recording = False
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumWidth(105)
        self.setFixedHeight(28)
        self.clicked.connect(self._start_recording)
        self._refresh_label()

    def shortcut(self) -> str:
        return self._shortcut

    def set_shortcut(self, shortcut: str) -> None:
        self._shortcut = normalize_shortcut_str(shortcut)
        self._recording = False
        self._refresh_label()

    def _start_recording(self) -> None:
        self._recording = True
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        self._refresh_label()

    def _stop_recording(self) -> None:
        self._recording = False
        self._refresh_label()

    def _refresh_label(self) -> None:
        if self._recording:
            self.setText("按下快捷键...")
            self.setStyleSheet(
                "QPushButton { background-color: #274472; border: 1px solid #5c9aff; color: #ffffff; font-weight: 600; }"
            )
        elif self._shortcut:
            self.setText(self._shortcut)
            self.setStyleSheet(
                "QPushButton { background-color: #181b21; border: 1px solid #3c4354; color: #f0f4fa; font-family: Consolas, monospace; font-weight: 600; }"
            )
        else:
            self.setText("不使用")
            self.setStyleSheet(
                "QPushButton { background-color: #181a1f; border: 1px dashed #353a46; color: #6c7485; }"
            )

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if not self._recording:
            super().keyPressEvent(event)
            return

        if event.key() == Qt.Key.Key_Escape and event.modifiers() == Qt.KeyboardModifier.NoModifier:
            self._stop_recording()
            event.accept()
            return

        if (
            event.key() in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete)
            and event.modifiers() == Qt.KeyboardModifier.NoModifier
        ):
            self._shortcut = ""
            self._stop_recording()
            self.shortcut_changed.emit("")
            event.accept()
            return

        seq_str = key_event_to_portable_str(event)
        if seq_str:
            self._shortcut = seq_str
            self._stop_recording()
            self.shortcut_changed.emit(seq_str)
        event.accept()

    def focusOutEvent(self, event) -> None:
        if self._recording:
            self._stop_recording()
        super().focusOutEvent(event)


class KeyRecorderWidget(QWidget):
    """KeyRecorderButton paired with a quick '×' clear/disable button."""

    shortcut_changed = pyqtSignal(str)

    def __init__(self, shortcut: str = "", parent=None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        self._btn = KeyRecorderButton(shortcut, self)
        self._btn.shortcut_changed.connect(self.shortcut_changed.emit)

        self._clear_btn = QPushButton("×")
        self._clear_btn.setToolTip("清除/不使用此快捷键")
        self._clear_btn.setFixedSize(26, 28)
        self._clear_btn.clicked.connect(self.clear)

        layout.addWidget(self._btn, 1)
        layout.addWidget(self._clear_btn, 0)

    def shortcut(self) -> str:
        return self._btn.shortcut()

    def set_shortcut(self, shortcut: str) -> None:
        self._btn.set_shortcut(shortcut)

    def clear(self) -> None:
        self._btn.set_shortcut("")
        self.shortcut_changed.emit("")
