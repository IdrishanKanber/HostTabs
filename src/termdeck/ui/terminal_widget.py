from __future__ import annotations

import re
import sys
from itertools import product

from PySide6.QtCore import QEvent, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QGuiApplication,
    QInputMethodEvent,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QResizeEvent,
    QWheelEvent,
)
from PySide6.QtWidgets import QMessageBox, QWidget

from termdeck.domain.screen import Color, ScreenSnapshot
from termdeck.ui.keymap import key_to_bytes
from termdeck.ui.selection import Selection, extract_text

DEFAULT_FG = QColor("#d0d0d0")
DEFAULT_BG = QColor("#101010")
_SELECTION_BG = QColor("#365985")
_ANSI = (
    "000000 cd0000 00cd00 cdcd00 0000ee cd00cd 00cdcd e5e5e5 "
    "7f7f7f ff0000 00ff00 ffff00 5c5cff ff00ff 00ffff ffffff"
)
_PALETTE = (
    [QColor("#" + value) for value in _ANSI.split()]
    + [QColor(*rgb) for rgb in product((0, 95, 135, 175, 215, 255), repeat=3)]
    + [QColor(n, n, n) for n in range(8, 239, 10)]
)


def to_qcolor(color: Color, default: QColor) -> QColor:
    if color is None:
        return default
    return _PALETTE[color] if isinstance(color, int) else QColor(color)


class TerminalWidget(QWidget):
    data_typed = Signal(bytes)
    size_changed = Signal(int, int)
    scroll_requested = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._snapshot: ScreenSnapshot | None = None
        self._selection: Selection | None = None
        self._anchor: tuple[int, int] | None = None
        self._backspace_ctrl_h = False
        self._wheel_delta = 0
        self._last_size: tuple[int, int] | None = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._report_size)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled)
        self.set_font("", 11)

    def set_backspace_ctrl_h(self, on: bool) -> None:
        self._backspace_ctrl_h = on

    def set_font(self, family: str, size: int) -> None:
        font = (
            QFont(family)
            if family
            else QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        )
        font.setPointSize(size)
        self.setFont(font)
        metrics = self.fontMetrics()
        self._width = max(1, metrics.horizontalAdvance("M"))
        self._height = max(1, metrics.height())
        self._ascent = metrics.ascent()
        self.updateGeometry()
        self.update()
        self._timer.start()

    def sizeHint(self) -> QSize:
        return QSize(80 * self._width, 24 * self._height)

    def grid_size(self) -> tuple[int, int]:
        return max(1, self.width() // self._width), max(1, self.height() // self._height)

    def cell_rect(self, col: int, row: int) -> QRect:
        return QRect(col * self._width, row * self._height, self._width, self._height)

    def resizeEvent(self, event: QResizeEvent) -> None:
        self._timer.start()

    def _report_size(self) -> None:
        size = self.grid_size()
        if size != self._last_size:
            self._last_size = size
            self.size_changed.emit(*size)

    def set_snapshot(self, s: ScreenSnapshot) -> None:
        old = self._snapshot
        self._snapshot = s
        if old is None or (old.cols, old.rows) != (s.cols, s.rows):
            self._selection = self._anchor = None
            self.update()
            return
        rows = {old.cursor_y, s.cursor_y, *s.dirty}
        if self._selection:
            (_, first), (_, last) = self._selection.normalized()
            if any(first <= y <= last for y in s.dirty):
                self._selection = self._anchor = None
                rows.update(range(first, last + 1))
        for row in rows:
            self.update(0, row * self._height, self.width(), self._height)

    def paintEvent(self, event: QPaintEvent) -> None:
        area = event.rect()
        s = self._snapshot
        with QPainter(self) as painter:
            painter.fillRect(area, DEFAULT_BG)
            if s is None:
                return
            stop = min(s.rows, area.bottom() // self._height + 1)
            for row in range(area.top() // self._height, stop):
                self._paint_row(painter, s, row)

    def _paint_row(self, painter: QPainter, s: ScreenSnapshot, row: int) -> None:
        # Paint backgrounds first so wide glyphs can extend into the next cell.
        glyphs = []
        for col, cell in enumerate(s.lines[row]):
            if col * self._width >= self.width():
                break
            fg = to_qcolor(cell.fg, DEFAULT_FG)
            bg = to_qcolor(cell.bg, DEFAULT_BG)
            cursor = s.cursor_visible and s.cursor_y == row and s.cursor_x == col
            if cell.reverse != cursor:
                fg, bg = bg, fg
            if self._selection and self._selection.contains(col, row):
                bg = _SELECTION_BG
            if bg != DEFAULT_BG:
                painter.fillRect(self.cell_rect(col, row), bg)
            if cell.char and cell.char != " ":
                glyphs.append((col, cell, fg))

        font = self.font()
        for col, cell, fg in glyphs:
            font.setBold(cell.bold)
            font.setItalic(cell.italic)
            font.setUnderline(cell.underline)
            painter.setFont(font)
            painter.setPen(fg)
            painter.drawText(col * self._width, row * self._height + self._ascent, cell.char)

    def focusNextPrevChild(self, next: bool) -> bool:
        return False

    def _key_action(self, event: QKeyEvent) -> bytes | str | None:
        key, mods = event.key(), event.modifiers()
        ctrl = Qt.KeyboardModifier.ControlModifier
        if mods & ctrl and key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            return None
        if mods == ctrl | Qt.KeyboardModifier.ShiftModifier or (
            sys.platform == "darwin" and mods == ctrl
        ):
            if key == Qt.Key.Key_C:
                return "copy"
            if key == Qt.Key.Key_V:
                return "paste"
        app_cursor = self._snapshot is not None and self._snapshot.app_cursor
        return key_to_bytes(key, mods, event.text(), app_cursor, self._backspace_ctrl_h)

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.ShortcutOverride and isinstance(event, QKeyEvent):
            event.setAccepted(self._key_action(event) is not None)
            return True
        return super().event(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        action = self._key_action(event)
        event.setAccepted(action is not None)
        if isinstance(action, bytes):
            self.data_typed.emit(action)
        elif action == "paste":
            self._paste()
        elif action == "copy" and self._selection and self._snapshot:
            QGuiApplication.clipboard().setText(extract_text(self._selection, self._snapshot))

    def inputMethodEvent(self, event: QInputMethodEvent) -> None:
        if text := event.commitString():
            self.data_typed.emit(text.encode())

    def _paste(self) -> None:
        text = QGuiApplication.clipboard().text().replace("\r\n", "\n").replace("\r", "\n")
        text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", "", text)
        if not text:
            return
        if "\n" in text:
            button = QMessageBox.StandardButton
            answer = QMessageBox.question(
                self,
                "Çok satırlı yapıştırma",
                f"{len(text.splitlines())} satır yapıştırılacak. Devam edilsin mi?",
                button.Yes | button.No,
                button.No,
            )
            if answer != button.Yes:
                return
        self.data_typed.emit(text.replace("\n", "\r").encode())

    def _cell_at(self, event: QMouseEvent) -> tuple[int, int]:
        cols, rows = self.grid_size()
        if self._snapshot:
            cols = min(cols, self._snapshot.cols)
            rows = min(rows, self._snapshot.rows)
        pos = event.position()
        return (
            min(cols - 1, max(0, int(pos.x()) // self._width)),
            min(rows - 1, max(0, int(pos.y()) // self._height)),
        )

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            self._paste()
        elif event.button() == Qt.MouseButton.LeftButton and self._snapshot:
            self._anchor = self._cell_at(event)
            self._selection = None
            self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._anchor is not None:
            end = self._cell_at(event)
            self._selection = Selection(self._anchor, end) if end != self._anchor else None
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.mouseMoveEvent(event)
            self._anchor = None

    def wheelEvent(self, event: QWheelEvent) -> None:
        self._wheel_delta -= event.angleDelta().y()
        lines = int(self._wheel_delta / 40)
        if lines:
            self._wheel_delta -= lines * 40
            self.scroll_requested.emit(lines)
