from __future__ import annotations

from dataclasses import dataclass

from termdeck.domain.screen import ScreenSnapshot


@dataclass(frozen=True, slots=True)
class Selection:
    start: tuple[int, int]
    end: tuple[int, int]

    def normalized(self) -> tuple[tuple[int, int], tuple[int, int]]:
        x1, y1 = self.start
        x2, y2 = self.end
        if (y1, x1) > (y2, x2):
            return self.end, self.start
        return self.start, self.end

    def contains(self, col: int, row: int) -> bool:
        (x1, y1), (x2, y2) = self.normalized()
        return (y1, x1) <= (row, col) <= (y2, x2)


def extract_text(sel: Selection, snapshot: ScreenSnapshot) -> str:
    (x1, y1), (x2, y2) = sel.normalized()
    lines = []
    for row in range(max(0, y1), min(snapshot.rows, y2 + 1)):
        start = max(0, x1) if row == y1 else 0
        stop = max(0, x2 + 1) if row == y2 else snapshot.cols
        lines.append("".join(cell.char for cell in snapshot.lines[row][start:stop]).rstrip())
    return "\n".join(lines)
