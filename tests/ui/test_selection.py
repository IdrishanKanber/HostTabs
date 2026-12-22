from __future__ import annotations

import pytest

from termdeck.domain.screen import Cell, ScreenSnapshot
from termdeck.ui.selection import Selection, extract_text

COLS = 8


def snapshot(*lines: str) -> ScreenSnapshot:
    return ScreenSnapshot(
        cols=COLS,
        rows=len(lines),
        lines=tuple(tuple(Cell(ch) for ch in line.ljust(COLS)) for line in lines),
        cursor_x=0,
        cursor_y=0,
        cursor_visible=True,
        app_cursor=False,
        dirty=frozenset(),
        in_history=False,
    )


SCREEN = snapshot("show ver", "abc", "", "  xyz")


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        ((1, 0), (3, 0), ((1, 0), (3, 0))),
        ((3, 0), (1, 0), ((1, 0), (3, 0))),
        ((5, 0), (2, 1), ((5, 0), (2, 1))),
        ((2, 1), (5, 0), ((5, 0), (2, 1))),
    ],
)
def test_normalized(
    start: tuple[int, int],
    end: tuple[int, int],
    expected: tuple[tuple[int, int], tuple[int, int]],
) -> None:
    assert Selection(start, end).normalized() == expected


@pytest.mark.parametrize("selection", [Selection((5, 0), (2, 2)), Selection((2, 2), (5, 0))])
def test_contains_is_like_a_text_editor(selection: Selection) -> None:
    selected = [[selection.contains(col, row) for col in range(COLS)] for row in range(4)]
    assert selected == [
        [False] * 5 + [True] * 3,
        [True] * 8,
        [True] * 3 + [False] * 5,
        [False] * 8,
    ]


def test_contains_one_cell() -> None:
    selection = Selection((2, 1), (2, 1))
    assert selection.contains(2, 1)
    assert not selection.contains(1, 1)
    assert not selection.contains(3, 1)
    assert not selection.contains(2, 0)


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        ((0, 0), (3, 0), "show"),
        ((3, 0), (0, 0), "show"),
        ((5, 0), (1, 1), "ver\nab"),
        ((1, 1), (5, 0), "ver\nab"),
        ((0, 1), (7, 1), "abc"),
        ((5, 0), (7, 3), "ver\nabc\n\n  xyz"),
        ((5, 1), (7, 1), ""),
        ((0, 1), (100, 1), "abc"),
        ((0, 3), (7, 9), "  xyz"),
        ((0, 8), (7, 9), ""),
    ],
)
def test_extract_text(start: tuple[int, int], end: tuple[int, int], expected: str) -> None:
    assert extract_text(Selection(start, end), SCREEN) == expected


def test_extract_wide_characters() -> None:
    line = (Cell("日"), Cell(""), Cell("ş"), Cell(" "))
    screen = ScreenSnapshot(4, 1, (line,), 0, 0, True, False, frozenset(), False)
    assert extract_text(Selection((0, 0), (3, 0)), screen) == "日ş"


def test_selection_is_a_value() -> None:
    assert Selection((1, 2), (3, 4)) == Selection((1, 2), (3, 4))
    with pytest.raises(AttributeError):
        Selection((1, 2), (3, 4)).start = (0, 0)  # type: ignore[misc]
