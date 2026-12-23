from __future__ import annotations

import sys

import pytest
from PySide6.QtCore import Qt

from hosttabs.ui.keymap import key_to_bytes

K = Qt.Key
M = Qt.KeyboardModifier
NONE = M.NoModifier
CTRL = M.ControlModifier
SHIFT = M.ShiftModifier
ALT = M.AltModifier


@pytest.fixture(autouse=True)
def not_macos(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")


def press(
    key: int,
    modifiers: Qt.KeyboardModifier = NONE,
    text: str = "",
    app_cursor: bool = False,
    backspace_ctrl_h: bool = False,
) -> bytes | None:
    return key_to_bytes(int(key), modifiers, text, app_cursor, backspace_ctrl_h)


@pytest.mark.parametrize(
    ("key", "text", "expected"),
    [
        (K.Key_Return, "\r", b"\r"),
        (K.Key_Enter, "\r", b"\r"),
        (K.Key_Backspace, "\x08", b"\x7f"),
        (K.Key_Tab, "\t", b"\t"),
        (K.Key_Escape, "\x1b", b"\x1b"),
        (K.Key_Up, "", b"\x1b[A"),
        (K.Key_Down, "", b"\x1b[B"),
        (K.Key_Right, "", b"\x1b[C"),
        (K.Key_Left, "", b"\x1b[D"),
        (K.Key_Home, "", b"\x1b[H"),
        (K.Key_End, "", b"\x1b[F"),
        (K.Key_Insert, "", b"\x1b[2~"),
        (K.Key_Delete, "\x7f", b"\x1b[3~"),
        (K.Key_PageUp, "", b"\x1b[5~"),
        (K.Key_PageDown, "", b"\x1b[6~"),
        (K.Key_F1, "", b"\x1bOP"),
        (K.Key_F2, "", b"\x1bOQ"),
        (K.Key_F3, "", b"\x1bOR"),
        (K.Key_F4, "", b"\x1bOS"),
        (K.Key_F5, "", b"\x1b[15~"),
        (K.Key_F6, "", b"\x1b[17~"),
        (K.Key_F7, "", b"\x1b[18~"),
        (K.Key_F8, "", b"\x1b[19~"),
        (K.Key_F9, "", b"\x1b[20~"),
        (K.Key_F10, "", b"\x1b[21~"),
        (K.Key_F11, "", b"\x1b[23~"),
        (K.Key_F12, "", b"\x1b[24~"),
    ],
)
def test_special_keys(key: Qt.Key, text: str, expected: bytes) -> None:
    assert press(key, text=text) == expected
    assert press(key, M.KeypadModifier, text) == expected


def test_backspace_as_ctrl_h() -> None:
    assert press(K.Key_Backspace, text="\x08", backspace_ctrl_h=True) == b"\x08"


def test_shift_tab() -> None:
    assert press(K.Key_Backtab, SHIFT) == b"\x1b[Z"


@pytest.mark.parametrize(
    ("key", "letter"),
    [(K.Key_Up, b"A"), (K.Key_Down, b"B"), (K.Key_Right, b"C"), (K.Key_Left, b"D")],
)
def test_application_cursor_keys(key: Qt.Key, letter: bytes) -> None:
    assert press(key, app_cursor=True) == b"\x1bO" + letter


@pytest.mark.parametrize("number", range(26))
def test_ctrl_letters(number: int) -> None:
    control = bytes([number + 1])
    assert press(K.Key_A + number, CTRL, control.decode()) == control
    assert press(K.Key_A + number, CTRL) == control


@pytest.mark.parametrize(
    ("key", "modifiers", "expected"),
    [
        (K.Key_Space, CTRL, b"\x00"),
        (K.Key_At, CTRL | SHIFT, b"\x00"),
        (K.Key_BracketLeft, CTRL, b"\x1b"),
        (K.Key_Backslash, CTRL, b"\x1c"),
        (K.Key_BracketRight, CTRL, b"\x1d"),
        (K.Key_Underscore, CTRL | SHIFT, b"\x1f"),
        # Cisco stops ping and traceroute with Ctrl+Shift+6. Which key Qt reports
        # depends on the layout: US "^", Turkish "&", some systems "6".
        (K.Key_AsciiCircum, CTRL | SHIFT, b"\x1e"),
        (K.Key_Ampersand, CTRL | SHIFT, b"\x1e"),
        (K.Key_6, CTRL | SHIFT, b"\x1e"),
        (K.Key_6, CTRL, b"\x1e"),
    ],
)
def test_ctrl_symbols(key: Qt.Key, modifiers: Qt.KeyboardModifier, expected: bytes) -> None:
    assert press(key, modifiers) == expected


@pytest.mark.parametrize("key", [K.Key_C, K.Key_V])
def test_copy_and_paste_are_left_to_the_widget(key: Qt.Key) -> None:
    assert press(key, CTRL | SHIFT, "\x03") is None


@pytest.mark.parametrize(
    ("key", "modifiers", "text"),
    [
        (K.Key_A, NONE, "a"),
        (K.Key_A, SHIFT, "A"),
        (K.Key_Space, NONE, " "),
        (K.Key_6, NONE, "6"),
        (K.Key_Ampersand, SHIFT, "&"),
        (0x11E, NONE, "ğ"),
        (0x130, SHIFT, "İ"),
        (K.Key_unknown, NONE, "€"),
    ],
)
def test_text(key: int, modifiers: Qt.KeyboardModifier, text: str) -> None:
    assert press(key, modifiers, text) == text.encode()


@pytest.mark.parametrize(
    ("key", "text"),
    [
        (K.Key_At, "@"),
        (K.Key_Q, "@"),
        (K.Key_BracketLeft, "["),
        (K.Key_BracketRight, "]"),
        (K.Key_Backslash, "\\"),
        (K.Key_BraceLeft, "{"),
        (K.Key_Bar, "|"),
        (K.Key_E, "€"),
    ],
)
def test_alt_gr_on_windows(key: Qt.Key, text: str) -> None:
    # Windows reports AltGr as Ctrl+Alt. A Turkish keyboard needs it for these characters.
    assert press(key, CTRL | ALT, text) == text.encode()


@pytest.mark.parametrize(
    "key", [K.Key_Shift, K.Key_Control, K.Key_Alt, K.Key_AltGr, K.Key_CapsLock]
)
def test_modifier_keys_send_nothing(key: Qt.Key) -> None:
    assert press(key) is None


def test_macos_control_key(monkeypatch: pytest.MonkeyPatch) -> None:
    # On macOS, Qt reports the Control key as Meta and the Command key as Control.
    monkeypatch.setattr(sys, "platform", "darwin")
    assert press(K.Key_C, M.MetaModifier, "\x03") == b"\x03"
    assert press(K.Key_AsciiCircum, M.MetaModifier | SHIFT) == b"\x1e"
    assert press(K.Key_C, CTRL, "c") is None
    assert press(K.Key_A, NONE, "a") == b"a"
    assert press(K.Key_Up) == b"\x1b[A"
