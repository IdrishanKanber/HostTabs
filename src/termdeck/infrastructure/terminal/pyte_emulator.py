from __future__ import annotations

import re
from contextlib import suppress

import pyte

from termdeck.domain.screen import Cell, Color, ScreenSnapshot

_NAMES = ("black", "red", "green", "brown", "blue", "magenta", "cyan", "white")
_COLORS = {name: i for i, name in enumerate(_NAMES)}
_COLORS.update({"bright" + name: i + 8 for i, name in enumerate(_NAMES)})
_COLORS["bfightmagenta"] = 13  # pyte 0.8.2 spelling


def _color(name: str) -> Color:
    if name == "default":
        return None
    if re.fullmatch("[0-9a-fA-F]{6}", name):
        return "#" + name.lower()
    return _COLORS.get(name)


def _cell(char: pyte.screens.Char) -> Cell:
    return Cell(
        char=char.data,
        fg=_color(char.fg),
        bg=_color(char.bg),
        bold=char.bold,
        italic=char.italics,
        underline=char.underscore,
        reverse=char.reverse,
    )


class _Screen(pyte.HistoryScreen):
    def draw(self, data: str) -> None:
        if data.isascii() and data.isprintable():
            super().draw(data)
        else:
            # pyte stops drawing a whole run on an unsupported character.
            for char in data:
                super().draw(char)


class _Stream(pyte.ByteStream):
    def _send_to_parser(self, data: str) -> bool | None:
        try:
            return super()._send_to_parser(data)
        except Exception:
            # pyte has reset its parser. Resume with the next character.
            return True


class PyteEmulator:
    def __init__(self, cols: int, rows: int, history: int = 5000) -> None:
        self._cols = cols
        self._rows = rows
        self._screen = _Screen(cols, rows, history=history + rows, ratio=1e-9)
        self._stream = _Stream(self._screen)

    def feed(self, data: bytes) -> None:
        with suppress(Exception):
            self.reset_scroll()
            self._stream.feed(data)
        if self._screen.columns != self._cols:
            with suppress(Exception):
                self.resize(self._cols, self._rows)

    def scroll_history(self, lines: int) -> None:
        screen = self._screen
        move = screen.prev_page if lines < 0 else screen.next_page
        for _ in range(abs(lines)):
            before = screen.history.position
            move()
            if screen.history.position == before:
                break

    def reset_scroll(self) -> None:
        history = self._screen.history
        self.scroll_history(history.size - history.position)

    def resize(self, cols: int, rows: int) -> None:
        self.reset_scroll()
        screen = self._screen
        screen.set_margins()
        missing = self._rows - rows
        if missing > 0:
            # Move only the lines needed to keep the cursor visible into history.
            x, y = screen.cursor.x, screen.cursor.y
            up = max(0, y - rows + 1)
            screen.cursor.y = self._rows - 1
            for _ in range(up):
                screen.index()
            # Supply blank lines for pyte to discard from the top.
            screen.cursor.y = 0
            screen.insert_lines(missing)
            screen.cursor.x, screen.cursor.y = x, y - up

        screen.resize(rows, cols)
        self._cols, self._rows = cols, rows
        screen.cursor.x = max(0, min(screen.cursor.x, cols - 1))
        screen.cursor.y = max(0, min(screen.cursor.y, rows - 1))
        for history in (screen.history.top, screen.history.bottom):
            for line in history:
                for x in [key for key in line if key >= cols]:
                    del line[x]

    def snapshot(self) -> ScreenSnapshot:
        screen = self._screen
        lines = tuple(
            tuple(_cell(screen.buffer[y][x]) for x in range(self._cols)) for y in range(self._rows)
        )
        dirty = frozenset(y for y in screen.dirty if 0 <= y < self._rows)
        screen.dirty.clear()
        return ScreenSnapshot(
            cols=self._cols,
            rows=self._rows,
            lines=lines,
            cursor_x=max(0, min(screen.cursor.x, self._cols - 1)),
            cursor_y=max(0, min(screen.cursor.y, self._rows - 1)),
            cursor_visible=not screen.cursor.hidden,
            app_cursor=(1 << 5) in screen.mode,
            dirty=dirty,
            in_history=screen.history.position < screen.history.size,
        )
