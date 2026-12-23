from __future__ import annotations

import sys

from PySide6.QtCore import Qt

K = Qt.Key
M = Qt.KeyboardModifier

_ARROWS = {K.Key_Up: b"A", K.Key_Down: b"B", K.Key_Right: b"C", K.Key_Left: b"D"}
_SPECIAL = {
    K.Key_Return: b"\r",
    K.Key_Enter: b"\r",
    K.Key_Tab: b"\t",
    K.Key_Backtab: b"\x1b[Z",
    K.Key_Escape: b"\x1b",
    K.Key_Home: b"\x1b[H",
    K.Key_End: b"\x1b[F",
    K.Key_Insert: b"\x1b[2~",
    K.Key_Delete: b"\x1b[3~",
    K.Key_PageUp: b"\x1b[5~",
    K.Key_PageDown: b"\x1b[6~",
    K.Key_F1: b"\x1bOP",
    K.Key_F2: b"\x1bOQ",
    K.Key_F3: b"\x1bOR",
    K.Key_F4: b"\x1bOS",
    K.Key_F5: b"\x1b[15~",
    K.Key_F6: b"\x1b[17~",
    K.Key_F7: b"\x1b[18~",
    K.Key_F8: b"\x1b[19~",
    K.Key_F9: b"\x1b[20~",
    K.Key_F10: b"\x1b[21~",
    K.Key_F11: b"\x1b[23~",
    K.Key_F12: b"\x1b[24~",
}
_CONTROL = {
    K.Key_Space: b"\x00",
    K.Key_At: b"\x00",
    K.Key_BracketLeft: b"\x1b",
    K.Key_Backslash: b"\x1c",
    K.Key_BracketRight: b"\x1d",
    K.Key_AsciiCircum: b"\x1e",
    K.Key_Ampersand: b"\x1e",
    K.Key_6: b"\x1e",
    K.Key_Underscore: b"\x1f",
}


def key_to_bytes(
    key: int, modifiers: Qt.KeyboardModifier, text: str, app_cursor: bool, backspace_ctrl_h: bool
) -> bytes | None:
    if key == K.Key_Backspace:
        return b"\x08" if backspace_ctrl_h else b"\x7f"
    if key in _ARROWS:
        return (b"\x1bO" if app_cursor else b"\x1b[") + _ARROWS[key]
    if key in _SPECIAL:
        return _SPECIAL[key]

    ctrl = M.ControlModifier
    if sys.platform == "darwin":
        if modifiers & M.ControlModifier:
            return None
        ctrl = M.MetaModifier
    if modifiers & ctrl:
        # Windows reports AltGr as Ctrl+Alt.
        if modifiers & M.AltModifier and text and text.isprintable():
            return text.encode("utf-8")
        if modifiers & M.ShiftModifier and key in (K.Key_C, K.Key_V):
            return None
        if K.Key_A <= key <= K.Key_Z:
            return bytes([key - K.Key_A + 1])
        if key in _CONTROL:
            return _CONTROL[key]
    return text.encode("utf-8") if text else None
