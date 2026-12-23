from __future__ import annotations

import random

import pytest

from hosttabs.application.ports import TerminalEmulator
from hosttabs.domain.screen import Cell, ScreenSnapshot
from hosttabs.infrastructure.terminal.pyte_emulator import PyteEmulator


def shown(data: bytes, cols: int = 20, rows: int = 5) -> ScreenSnapshot:
    emulator = PyteEmulator(cols, rows)
    emulator.feed(data)
    return emulator.snapshot()


def text(snapshot: ScreenSnapshot) -> list[str]:
    return [snapshot.line_text(y) for y in range(snapshot.rows)]


def numbered(count: int, cols: int = 20, rows: int = 5, history: int = 100) -> PyteEmulator:
    """Lines 0, 1, 2 ... and an empty last row with the cursor."""
    emulator = PyteEmulator(cols, rows, history)
    for number in range(count):
        emulator.feed(b"%d\r\n" % number)
    return emulator


def test_implements_port() -> None:
    assert isinstance(PyteEmulator(80, 24), TerminalEmulator)


# --- text and cursor ---


def test_empty_screen() -> None:
    snapshot = PyteEmulator(4, 2).snapshot()
    assert (snapshot.cols, snapshot.rows) == (4, 2)
    assert snapshot.lines == ((Cell(),) * 4,) * 2
    assert (snapshot.cursor_x, snapshot.cursor_y) == (0, 0)
    assert snapshot.cursor_visible
    assert not snapshot.app_cursor
    assert not snapshot.in_history


def test_text_and_cursor() -> None:
    snapshot = shown(b"hello\r\nSW1>")
    assert text(snapshot) == ["hello", "SW1>", "", "", ""]
    assert (snapshot.cursor_x, snapshot.cursor_y) == (4, 1)


def test_cursor_stays_inside_a_full_line() -> None:
    snapshot = shown(b"x" * 20)
    assert (snapshot.cursor_x, snapshot.cursor_y) == (19, 0)


def test_utf8_split_over_two_feeds() -> None:
    emulator = PyteEmulator(20, 5)
    data = "ş€".encode()
    for value in data:
        emulator.feed(bytes([value]))
    assert emulator.snapshot().line_text(0) == "ş€"


def test_invalid_utf8_is_replaced() -> None:
    assert text(shown(b"a\xffb"))[0] == "a\ufffdb"


def test_escape_sequence_split_over_two_feeds() -> None:
    emulator = PyteEmulator(20, 5)
    for value in b"\x1b[31mX":
        emulator.feed(bytes([value]))
    assert emulator.snapshot().lines[0][0] == Cell("X", fg=1)


def test_wide_character_uses_two_cells() -> None:
    line = shown("日x".encode()).lines[0]
    assert [cell.char for cell in line[:3]] == ["日", "", "x"]


def test_combining_character() -> None:
    assert text(shown("s\u0327x".encode()))[0] == "şx"


def test_more_prompt_is_erased() -> None:
    # Switches remove "--More--" with backspaces and spaces.
    data = b"line\r\n --More-- " + b"\x08" * 10 + b" " * 10 + b"\x08" * 10 + b"next"
    assert text(shown(data))[:2] == ["line", "next"]


# --- colours and styles ---


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        *[(30 + number, {"fg": number}) for number in range(8)],
        *[(40 + number, {"bg": number}) for number in range(8)],
        *[(90 + number, {"fg": 8 + number}) for number in range(8)],
        *[(100 + number, {"bg": 8 + number}) for number in range(8)],
        (1, {"bold": True}),
        (3, {"italic": True}),
        (4, {"underline": True}),
        (7, {"reverse": True}),
        (39, {}),
        (49, {}),
    ],
)
def test_sgr(code: int, expected: dict[str, object]) -> None:
    line = shown(b"\x1b[%dmX\x1b[0mY" % code).lines[0]
    assert line[0] == Cell("X", **expected)  # type: ignore[arg-type]
    assert line[1] == Cell("Y")


def test_extended_colours() -> None:
    line = shown(b"\x1b[38;5;196mA\x1b[48;2;16;32;48mB").lines[0]
    assert line[0] == Cell("A", fg="#ff0000")
    assert line[1] == Cell("B", fg="#ff0000", bg="#102030")


# --- modes ---


def test_cursor_visibility() -> None:
    emulator = PyteEmulator(20, 5)
    emulator.feed(b"\x1b[?25l")
    assert not emulator.snapshot().cursor_visible
    emulator.feed(b"\x1b[?25h")
    assert emulator.snapshot().cursor_visible


def test_application_cursor_keys() -> None:
    emulator = PyteEmulator(20, 5)
    emulator.feed(b"\x1b[?1h")
    assert emulator.snapshot().app_cursor
    emulator.feed(b"\x1b[?1l")
    assert not emulator.snapshot().app_cursor


def test_device_cannot_change_the_size() -> None:
    # DECCOLM asks for 132 columns, but the window decides the size.
    emulator = PyteEmulator(20, 5)
    emulator.feed(b"\x1b[?3hX")
    snapshot = emulator.snapshot()
    assert (snapshot.cols, snapshot.rows) == (20, 5)
    assert all(len(line) == 20 for line in snapshot.lines)
    emulator.feed(b"\r" + b"y" * 25)
    assert text(emulator.snapshot())[:2] == ["y" * 20, "y" * 5]  # wraps at our width
    emulator.feed(b"\x1b[?3lZ")
    assert emulator.snapshot().cols == 20


# --- input that pyte itself cannot handle ---


@pytest.mark.parametrize(
    "sequence",
    [
        b"\x1b[?6n",
        b"\x1b[?1;2r",
        b"\x1b[1;1;1m\x1b[0m",
        b"\x1b[0;0;0C",
        b"\x1b[" + b"9" * 5000 + b"n",
        b"\x1b[>c",
        b"\x1b[?2004h",
        b"\x1bQ",
    ],
    ids=["DSR", "margins", "SGR", "extra arguments", "huge number", "DA2", "paste mode", "escape"],
)
def test_strange_sequences_are_ignored(sequence: bytes) -> None:
    assert text(shown(b"ab" + sequence + b"cd\r\nnext"))[:2] == ["abcd", "next"]


@pytest.mark.parametrize("strange", ["\x01", "\x1f", "\u200b", "\ufe0f", "\x00", "\x7f"])
def test_invisible_characters_do_not_swallow_text(strange: str) -> None:
    assert text(shown(f"ab{strange}cd".encode()))[0] == "abcd"


def test_random_bytes_never_raise() -> None:
    source = random.Random(1)
    emulator = PyteEmulator(20, 5, 50)
    alphabet = b"\x1b\x1b\x1b[[[]?;;0123456789hlmrnJKHABCDLMPX#(%c \r\n\x07\x08\x9b\xc5\x9f"
    for _ in range(300):
        emulator.feed(bytes(source.choice(alphabet) for _ in range(40)))
        emulator.scroll_history(source.randint(-10, 10))
        if source.random() < 0.2:
            emulator.resize(source.randint(1, 30), source.randint(1, 10))
        snapshot = emulator.snapshot()
        assert len(snapshot.lines) == snapshot.rows
        assert all(len(line) == snapshot.cols for line in snapshot.lines)
        assert 0 <= snapshot.cursor_x < snapshot.cols
        assert 0 <= snapshot.cursor_y < snapshot.rows


# --- dirty rows ---


def test_dirty_rows() -> None:
    emulator = PyteEmulator(20, 5)
    assert emulator.snapshot().dirty == frozenset(range(5))
    assert emulator.snapshot().dirty == frozenset()
    emulator.feed(b"\r\n\nx")
    assert 2 in emulator.snapshot().dirty
    emulator.resize(20, 3)
    assert emulator.snapshot().dirty == frozenset(range(3))


# --- history ---


def test_scroll_is_line_by_line() -> None:
    emulator = numbered(20)
    assert text(emulator.snapshot()) == ["16", "17", "18", "19", ""]
    emulator.scroll_history(-3)
    snapshot = emulator.snapshot()
    assert text(snapshot) == ["13", "14", "15", "16", "17"]
    assert snapshot.in_history
    assert not snapshot.cursor_visible
    assert snapshot.dirty == frozenset(range(5))
    emulator.scroll_history(2)
    assert text(emulator.snapshot()) == ["15", "16", "17", "18", "19"]
    emulator.scroll_history(1000)
    snapshot = emulator.snapshot()
    assert text(snapshot) == ["16", "17", "18", "19", ""]
    assert not snapshot.in_history
    assert snapshot.cursor_visible


def test_scroll_stops_at_the_oldest_line() -> None:
    emulator = numbered(20)
    emulator.scroll_history(-1000)
    assert text(emulator.snapshot()) == ["0", "1", "2", "3", "4"]


@pytest.mark.parametrize("history", [2, 30])
def test_history_limit(history: int) -> None:
    emulator = numbered(200, history=history)
    emulator.scroll_history(-1000)
    assert emulator.snapshot().line_text(0) == str(196 - history)


def test_scroll_without_history() -> None:
    emulator = PyteEmulator(20, 5)
    emulator.feed(b"x")
    emulator.scroll_history(-3)
    snapshot = emulator.snapshot()
    assert not snapshot.in_history
    assert text(snapshot)[0] == "x"


def test_reset_scroll() -> None:
    emulator = numbered(20)
    emulator.scroll_history(-7)
    emulator.reset_scroll()
    snapshot = emulator.snapshot()
    assert not snapshot.in_history
    assert text(snapshot) == ["16", "17", "18", "19", ""]


def test_new_data_returns_to_the_bottom() -> None:
    emulator = numbered(20)
    emulator.scroll_history(-7)
    emulator.feed(b"new")
    snapshot = emulator.snapshot()
    assert not snapshot.in_history
    assert text(snapshot) == ["16", "17", "18", "19", "new"]


# --- resize ---


def test_resize() -> None:
    emulator = PyteEmulator(20, 5)
    emulator.feed(b"abcdef")
    emulator.resize(4, 7)
    snapshot = emulator.snapshot()
    assert (snapshot.cols, snapshot.rows) == (4, 7)
    assert snapshot.line_text(0) == "abcd"
    assert snapshot.cursor_x == 3
    emulator.resize(30, 7)
    emulator.feed(b"\r" + b"x" * 30)
    assert emulator.snapshot().line_text(0) == "x" * 30


def test_fewer_rows_keep_a_prompt_at_the_top() -> None:
    emulator = PyteEmulator(20, 24)
    emulator.feed(b"\x1b[2J\x1b[Hbanner\r\nSW1>")
    emulator.snapshot()
    emulator.resize(20, 5)
    emulator.feed(b"x")
    snapshot = emulator.snapshot()
    assert text(snapshot) == ["banner", "SW1>x", "", "", ""]
    emulator.scroll_history(-1)
    assert not emulator.snapshot().in_history


def test_fewer_rows_move_old_lines_to_the_history() -> None:
    emulator = numbered(20)
    emulator.resize(20, 3)
    snapshot = emulator.snapshot()
    assert text(snapshot) == ["18", "19", ""]
    assert (snapshot.cursor_x, snapshot.cursor_y) == (0, 2)
    emulator.scroll_history(-4)
    assert text(emulator.snapshot()) == ["14", "15", "16"]


def test_scroll_after_getting_narrower() -> None:
    emulator = PyteEmulator(20, 5)
    for number in range(20):
        emulator.feed(b"%018d\r\n" % number)
    emulator.resize(8, 5)
    emulator.scroll_history(-10)
    snapshot = emulator.snapshot()
    assert text(snapshot) == ["0" * 8] * 5
    assert all(len(line) == 8 for line in snapshot.lines)


def test_resize_while_scrolled_up_returns_to_the_bottom() -> None:
    emulator = numbered(20)
    emulator.scroll_history(-7)
    emulator.resize(10, 5)
    snapshot = emulator.snapshot()
    assert not snapshot.in_history
    assert text(snapshot) == ["16", "17", "18", "19", ""]


def test_resize_clears_the_scrolling_region() -> None:
    emulator = PyteEmulator(20, 5)
    emulator.feed(b"\x1b[1;2r")
    emulator.resize(20, 4)
    for number in range(6):
        emulator.feed(b"%d\r\n" % number)
    assert text(emulator.snapshot()) == ["3", "4", "5", ""]
