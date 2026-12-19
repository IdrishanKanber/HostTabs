from __future__ import annotations

from termdeck.domain.screen import Cell, ScreenSnapshot


def test_default_cell() -> None:
    c = Cell()
    assert c == Cell(" ", None, None, False, False, False, False)


def test_line_text() -> None:
    row0 = tuple(Cell(ch) for ch in "ab  ")
    row1 = (Cell("x", fg=1, bg="#102030", bold=True),)
    snap = ScreenSnapshot(
        cols=4,
        rows=2,
        lines=(row0, row1),
        cursor_x=0,
        cursor_y=1,
        cursor_visible=True,
        app_cursor=False,
        dirty=frozenset({0, 1}),
        in_history=False,
    )
    assert snap.line_text(0) == "ab"
    assert snap.line_text(1) == "x"
    assert snap.lines[1][0].fg == 1
