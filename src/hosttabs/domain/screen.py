from __future__ import annotations

from dataclasses import dataclass

Color = int | str | None


@dataclass(frozen=True, slots=True)
class Cell:
    char: str = " "
    fg: Color = None
    bg: Color = None
    bold: bool = False
    italic: bool = False
    underline: bool = False
    reverse: bool = False


@dataclass(frozen=True, slots=True)
class ScreenSnapshot:
    cols: int
    rows: int
    lines: tuple[tuple[Cell, ...], ...]
    cursor_x: int
    cursor_y: int
    cursor_visible: bool
    app_cursor: bool
    dirty: frozenset[int]
    in_history: bool

    def line_text(self, y: int) -> str:
        return "".join(cell.char for cell in self.lines[y]).rstrip()
