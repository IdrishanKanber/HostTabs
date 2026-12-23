from __future__ import annotations

import dataclasses
import sys
from collections.abc import Callable

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import (
    QColor,
    QGuiApplication,
    QInputMethodEvent,
    QKeyEvent,
    QPaintEvent,
    QRegion,
    QWheelEvent,
)
from PySide6.QtWidgets import QApplication, QMessageBox
from pytestqt.qtbot import QtBot

from hosttabs.domain.screen import Cell, ScreenSnapshot
from hosttabs.ui.terminal_widget import DEFAULT_BG, DEFAULT_FG, TerminalWidget, to_qcolor

K = Qt.Key
M = Qt.KeyboardModifier
CTRL = M.ControlModifier
SHIFT = M.ShiftModifier
LEFT = Qt.MouseButton.LeftButton
RED = QColor("#cd0000")
GREEN = QColor("#00cd00")


@pytest.fixture(autouse=True)
def not_macos(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")


@pytest.fixture
def widget(qtbot: QtBot) -> TerminalWidget:
    """A shown 20x6 terminal."""
    terminal = TerminalWidget()
    qtbot.addWidget(terminal)
    set_grid(terminal, 20, 6)
    with qtbot.waitExposed(terminal):
        terminal.show()
    return terminal


@pytest.fixture
def typed(widget: TerminalWidget) -> list[bytes]:
    data: list[bytes] = []
    widget.data_typed.connect(data.append)
    return data


def set_grid(terminal: TerminalWidget, cols: int, rows: int) -> None:
    cell = terminal.cell_rect(0, 0)
    terminal.resize(cell.width() * cols, cell.height() * rows)


def screen(*lines: str, cols: int = 20, rows: int = 6, **changes: object) -> ScreenSnapshot:
    texts = [*lines, *[""] * (rows - len(lines))]
    snapshot = ScreenSnapshot(
        cols=cols,
        rows=rows,
        lines=tuple(tuple(Cell(ch) for ch in line.ljust(cols)) for line in texts),
        cursor_x=cols - 1,
        cursor_y=rows - 1,
        cursor_visible=False,
        app_cursor=False,
        dirty=frozenset(range(rows)),
        in_history=False,
    )
    return dataclasses.replace(snapshot, **changes)  # type: ignore[arg-type]


def with_cell(snapshot: ScreenSnapshot, col: int, row: int, cell: Cell) -> ScreenSnapshot:
    lines = [list(line) for line in snapshot.lines]
    lines[row][col] = cell
    return dataclasses.replace(snapshot, lines=tuple(tuple(line) for line in lines))


def pixel(terminal: TerminalWidget, col: int, row: int) -> QColor:
    """The colour of a corner of a cell, where no blank cell has text."""
    rect = terminal.cell_rect(col, row)
    return terminal.grab().toImage().pixelColor(rect.left(), rect.top())


def center(terminal: TerminalWidget, col: int, row: int) -> QPoint:
    return terminal.cell_rect(col, row).center()


def drag(qtbot: QtBot, terminal: TerminalWidget, start: QPoint, end: QPoint) -> None:
    qtbot.mousePress(terminal, LEFT, pos=start)
    qtbot.mouseMove(terminal, end)
    qtbot.mouseRelease(terminal, LEFT, pos=end)


def key_event(
    terminal: TerminalWidget,
    key: int,
    modifiers: Qt.KeyboardModifier = M.NoModifier,
    text: str = "",
    kind: QEvent.Type = QEvent.Type.KeyPress,
) -> bool:
    """Sends the event and returns whether the terminal accepted it."""
    event = QKeyEvent(kind, int(key), modifiers, text)
    event.ignore()
    QApplication.sendEvent(terminal, event)
    return event.isAccepted()


def clipboard(text: str | None = None) -> str:
    board = QGuiApplication.clipboard()
    if text is not None:
        board.setText(text)
    return board.text()


# --- colours ---


@pytest.mark.parametrize(
    ("color", "expected"),
    [
        (0, "#000000"),
        (1, "#cd0000"),
        (4, "#0000ee"),
        (7, "#e5e5e5"),
        (8, "#7f7f7f"),
        (15, "#ffffff"),
        (16, "#000000"),
        (17, "#00005f"),
        (196, "#ff0000"),
        (231, "#ffffff"),
        (232, "#080808"),
        (255, "#eeeeee"),
        ("#102030", "#102030"),
        (None, "#123456"),
    ],
)
def test_to_qcolor(color: int | str | None, expected: str) -> None:
    assert to_qcolor(color, QColor("#123456")).name() == expected


# --- size ---


def test_grid_size(widget: TerminalWidget) -> None:
    assert widget.grid_size() == (20, 6)
    cell = widget.cell_rect(0, 0)
    widget.resize(cell.width() * 11 - 1, cell.height() * 4 - 1)
    assert widget.grid_size() == (10, 3)
    widget.resize(1, 1)
    assert widget.grid_size() == (1, 1)


def test_cell_rects_are_a_grid(widget: TerminalWidget) -> None:
    cell = widget.cell_rect(0, 0)
    assert cell.width() > 0 and cell.height() > 0
    assert widget.cell_rect(3, 2) == cell.translated(3 * cell.width(), 2 * cell.height())


def test_size_changed_once_after_resizing(qtbot: QtBot, widget: TerminalWidget) -> None:
    sizes: list[tuple[int, int]] = []
    qtbot.wait(200)  # the size of the first show
    widget.size_changed.connect(lambda cols, rows: sizes.append((cols, rows)))
    for cols in (21, 25, 30):
        set_grid(widget, cols, 8)
    assert sizes == []
    qtbot.waitUntil(lambda: bool(sizes), timeout=2000)
    qtbot.wait(200)
    assert sizes == [(30, 8)]


def test_size_changed_only_if_the_grid_changed(qtbot: QtBot, widget: TerminalWidget) -> None:
    sizes: list[tuple[int, int]] = []
    qtbot.wait(200)
    widget.size_changed.connect(lambda cols, rows: sizes.append((cols, rows)))
    widget.resize(widget.width(), widget.height() + 1)
    qtbot.wait(250)
    assert sizes == []


def test_first_size_is_reported(qtbot: QtBot) -> None:
    terminal = TerminalWidget()
    qtbot.addWidget(terminal)
    set_grid(terminal, 33, 7)
    with qtbot.waitSignal(terminal.size_changed, timeout=2000) as signal:
        terminal.show()
    assert signal.args == [33, 7]


def test_bigger_font_reports_a_smaller_grid(qtbot: QtBot, widget: TerminalWidget) -> None:
    qtbot.wait(200)
    with qtbot.waitSignal(widget.size_changed, timeout=2000) as signal:
        widget.set_font("", 40)
    cols, rows = widget.grid_size()
    assert signal.args == [cols, rows]
    assert cols < 20 and rows < 6


# --- painting ---


def test_paints_without_a_snapshot(widget: TerminalWidget) -> None:
    assert pixel(widget, 0, 0) == DEFAULT_BG


@pytest.mark.parametrize(("cols", "rows"), [(1, 1), (20, 6), (80, 24)])
def test_paints_any_snapshot_size(widget: TerminalWidget, cols: int, rows: int) -> None:
    widget.set_snapshot(screen("ş日"[:cols], cols=cols, rows=rows))
    widget.grab()


def test_text_is_drawn(widget: TerminalWidget) -> None:
    empty = widget.grab().toImage()
    widget.set_snapshot(screen("SW1>"))
    assert widget.grab().toImage() != empty


def test_background_and_reverse(widget: TerminalWidget) -> None:
    snapshot = with_cell(screen(), 1, 0, Cell(" ", bg=1))
    snapshot = with_cell(snapshot, 2, 0, Cell(" ", fg=1, bg=2, reverse=True))
    snapshot = with_cell(snapshot, 3, 0, Cell(" ", reverse=True))
    widget.set_snapshot(snapshot)
    assert pixel(widget, 0, 0) == DEFAULT_BG
    assert pixel(widget, 1, 0) == RED
    assert pixel(widget, 2, 0) == RED
    assert pixel(widget, 3, 0) == DEFAULT_FG
    assert pixel(widget, 4, 0) == DEFAULT_BG


def test_cursor(widget: TerminalWidget) -> None:
    widget.set_snapshot(screen(cursor_x=3, cursor_y=2, cursor_visible=True))
    assert pixel(widget, 3, 2) == DEFAULT_FG
    widget.set_snapshot(screen(cursor_x=3, cursor_y=2, cursor_visible=False))
    assert pixel(widget, 3, 2) == DEFAULT_BG


def test_moved_cursor_repaints_both_rows(qtbot: QtBot) -> None:
    painted = QRegion()

    class Recorder(TerminalWidget):
        def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
            nonlocal painted
            painted = painted.united(event.region())
            super().paintEvent(event)

    terminal = Recorder()
    qtbot.addWidget(terminal)
    set_grid(terminal, 20, 6)
    with qtbot.waitExposed(terminal):
        terminal.show()
    terminal.set_snapshot(screen(cursor_x=0, cursor_y=1, cursor_visible=True))
    qtbot.wait(50)
    painted = QRegion()
    # pyte does not report rows as dirty when only the cursor moves.
    terminal.set_snapshot(screen(cursor_x=0, cursor_y=4, cursor_visible=True, dirty=frozenset({3})))
    qtbot.wait(50)
    for row in (1, 3, 4):
        assert painted.contains(terminal.cell_rect(0, row)), row


# --- keyboard ---


def test_typing(qtbot: QtBot, widget: TerminalWidget, typed: list[bytes]) -> None:
    qtbot.keyClicks(widget, "show")
    qtbot.keyClick(widget, K.Key_Return)
    qtbot.keyClick(widget, K.Key_C, CTRL)
    key_event(widget, 0x11E, text="ğ")
    assert typed == [b"s", b"h", b"o", b"w", b"\r", b"\x03", "ğ".encode()]


def test_tab_is_sent_and_keeps_the_focus(
    qtbot: QtBot, widget: TerminalWidget, typed: list[bytes]
) -> None:
    assert widget.focusPolicy() == Qt.FocusPolicy.StrongFocus
    qtbot.keyClick(widget, K.Key_Tab)
    key_event(widget, K.Key_Backtab, SHIFT)
    assert typed == [b"\t", b"\x1b[Z"]
    assert not widget.focusNextPrevChild(True)


@pytest.mark.parametrize("key", [K.Key_Tab, K.Key_Backtab])
def test_ctrl_tab_is_left_to_the_tabs(
    widget: TerminalWidget, typed: list[bytes], key: Qt.Key
) -> None:
    modifiers = CTRL if key == K.Key_Tab else CTRL | SHIFT
    assert not key_event(widget, key, modifiers, "\t")
    assert not key_event(widget, key, modifiers, "\t", QEvent.Type.ShortcutOverride)
    assert typed == []


def test_application_cursor_keys(qtbot: QtBot, widget: TerminalWidget, typed: list[bytes]) -> None:
    qtbot.keyClick(widget, K.Key_Up)
    widget.set_snapshot(screen(app_cursor=True))
    qtbot.keyClick(widget, K.Key_Up)
    assert typed == [b"\x1b[A", b"\x1bOA"]


def test_backspace_setting(qtbot: QtBot, widget: TerminalWidget, typed: list[bytes]) -> None:
    qtbot.keyClick(widget, K.Key_Backspace)
    widget.set_backspace_ctrl_h(True)
    qtbot.keyClick(widget, K.Key_Backspace)
    assert typed == [b"\x7f", b"\x08"]


def test_window_shortcuts_do_not_steal_terminal_keys(widget: TerminalWidget) -> None:
    # Ctrl+W deletes a word on a switch; it must not close a window or a tab.
    kind = QEvent.Type.ShortcutOverride
    assert key_event(widget, K.Key_W, CTRL, "\x17", kind)
    assert key_event(widget, K.Key_C, CTRL | SHIFT, "\x03", kind)
    assert not key_event(widget, K.Key_Shift, SHIFT, "", kind)


def test_unused_key_is_not_accepted(widget: TerminalWidget, typed: list[bytes]) -> None:
    assert not key_event(widget, K.Key_Shift, SHIFT)
    assert typed == []


def test_composed_characters(widget: TerminalWidget, typed: list[bytes]) -> None:
    # Dead keys such as ^ + a arrive as input method events.
    assert widget.testAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled)
    event = QInputMethodEvent()
    event.setCommitString("â")
    QApplication.sendEvent(widget, event)
    QApplication.sendEvent(widget, QInputMethodEvent())
    assert typed == ["â".encode()]


# --- selection and copy ---


def test_copy_selection(qtbot: QtBot, widget: TerminalWidget, typed: list[bytes]) -> None:
    clipboard("old")
    widget.set_snapshot(screen("show version", "Cisco IOS"))
    drag(qtbot, widget, center(widget, 5, 0), center(widget, 4, 1))
    assert clipboard() == "old"  # selecting alone does not copy
    qtbot.keyClick(widget, K.Key_C, CTRL | SHIFT)
    assert clipboard() == "version\nCisco"
    assert typed == []


def test_copy_backwards_and_outside_the_widget(qtbot: QtBot, widget: TerminalWidget) -> None:
    widget.set_snapshot(screen("show version", "Cisco IOS"))
    drag(qtbot, widget, center(widget, 4, 1), QPoint(-50, -50))
    qtbot.keyClick(widget, K.Key_C, CTRL | SHIFT)
    assert clipboard() == "show version\nCisco"


def test_copy_without_selection_keeps_the_clipboard(
    qtbot: QtBot, widget: TerminalWidget, typed: list[bytes]
) -> None:
    clipboard("old")
    qtbot.keyClick(widget, K.Key_C, CTRL | SHIFT)
    widget.set_snapshot(screen("show version"))
    qtbot.keyClick(widget, K.Key_C, CTRL | SHIFT)
    drag(qtbot, widget, center(widget, 0, 0), center(widget, 3, 0))
    qtbot.mouseClick(widget, LEFT, pos=center(widget, 1, 0))  # a click removes the selection
    qtbot.keyClick(widget, K.Key_C, CTRL | SHIFT)
    assert clipboard() == "old"
    assert typed == []


def test_selection_is_visible(qtbot: QtBot, widget: TerminalWidget) -> None:
    widget.set_snapshot(screen())
    drag(qtbot, widget, center(widget, 1, 1), center(widget, 3, 1))
    assert pixel(widget, 0, 1) == DEFAULT_BG
    assert pixel(widget, 1, 1) == pixel(widget, 3, 1) != DEFAULT_BG
    assert pixel(widget, 4, 1) == DEFAULT_BG


def test_changed_text_removes_the_selection(qtbot: QtBot, widget: TerminalWidget) -> None:
    widget.set_snapshot(screen("show version"))
    drag(qtbot, widget, center(widget, 0, 0), center(widget, 3, 0))
    widget.set_snapshot(screen("show version", "x", dirty=frozenset({1})))
    clipboard("old")
    qtbot.keyClick(widget, K.Key_C, CTRL | SHIFT)
    assert clipboard() == "show"
    widget.set_snapshot(screen("other text", dirty=frozenset({0})))
    clipboard("old")
    qtbot.keyClick(widget, K.Key_C, CTRL | SHIFT)
    assert clipboard() == "old"


# --- paste ---


class Question:
    def __init__(self, answer: QMessageBox.StandardButton) -> None:
        self.answer = answer
        self.calls: list[tuple[object, ...]] = []

    def __call__(self, *args: object) -> QMessageBox.StandardButton:
        self.calls.append(args)
        return self.answer


@pytest.fixture
def ask(monkeypatch: pytest.MonkeyPatch) -> Question:
    question = Question(QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "question", question)
    return question


def by_key(qtbot: QtBot, widget: TerminalWidget) -> None:
    qtbot.keyClick(widget, K.Key_V, CTRL | SHIFT)


def by_right_click(qtbot: QtBot, widget: TerminalWidget) -> None:
    qtbot.mouseClick(widget, Qt.MouseButton.RightButton, pos=QPoint(3, 3))


@pytest.mark.parametrize("paste", [by_key, by_right_click])
def test_paste_one_line(
    qtbot: QtBot,
    widget: TerminalWidget,
    typed: list[bytes],
    ask: Question,
    paste: Callable[[QtBot, TerminalWidget], None],
) -> None:
    clipboard("show ğ")
    paste(qtbot, widget)
    assert typed == ["show ğ".encode()]
    assert ask.calls == []


@pytest.mark.parametrize("text", ["conf t\nvlan 10\nend", "conf t\r\nvlan 10\r\nend"])
def test_paste_lines_after_confirmation(
    qtbot: QtBot, widget: TerminalWidget, typed: list[bytes], ask: Question, text: str
) -> None:
    clipboard(text)
    by_key(qtbot, widget)
    assert typed == [b"conf t\rvlan 10\rend"]
    [(parent, title, message, *rest)] = ask.calls
    assert parent is widget
    assert title == "Çok satırlı yapıştırma"
    assert message == "3 satır yapıştırılacak. Devam edilsin mi?"
    assert rest[-1] == QMessageBox.StandardButton.No  # the default button


def test_paste_lines_refused(
    qtbot: QtBot, widget: TerminalWidget, typed: list[bytes], ask: Question
) -> None:
    ask.answer = QMessageBox.StandardButton.No
    clipboard("reload\n")
    by_key(qtbot, widget)
    assert len(ask.calls) == 1
    assert typed == []


def test_paste_removes_control_characters(
    qtbot: QtBot, widget: TerminalWidget, typed: list[bytes], ask: Question
) -> None:
    # Text copied from a web page must not press Ctrl+C or Esc on the device.
    clipboard("a\x03\x1b[Ab\tc\x7f")
    by_key(qtbot, widget)
    assert typed == [b"a[Ab\tc"]


def test_paste_nothing(
    qtbot: QtBot, widget: TerminalWidget, typed: list[bytes], ask: Question
) -> None:
    QGuiApplication.clipboard().clear()
    by_key(qtbot, widget)
    assert typed == []


# --- mouse wheel ---


def wheel(widget: TerminalWidget, delta: int) -> None:
    position = QPointF(5, 5)
    event = QWheelEvent(
        position,
        widget.mapToGlobal(position),
        QPoint(),
        QPoint(0, delta),
        Qt.MouseButton.NoButton,
        M.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(widget, event)


@pytest.mark.parametrize(
    ("deltas", "total"),
    [([120], -3), ([-120], 3), ([240], -6), ([60, 60], -3), ([15] * 8, -3), ([-15] * 8, 3)],
)
def test_wheel(widget: TerminalWidget, deltas: list[int], total: int) -> None:
    # Negative is up, as in TerminalEmulator.scroll_history. Touchpads send small steps.
    steps: list[int] = []
    widget.scroll_requested.connect(steps.append)
    for delta in deltas:
        wheel(widget, delta)
    assert sum(steps) == total
    assert 0 not in steps
