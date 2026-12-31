"""Write tables as text, one line per row: "1 to 5 days | 100 EUR | 50 EUR"."""

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass
class Cell:
    text: str
    # How many columns and rows a merged cell covers.
    columns: int = 1
    rows: int = 1


def table_to_lines(table: Iterable[list[Cell]]) -> list[str]:
    """Repeat merged cells in every place they cover.

    Each value then stays under the right column title and beside the right row title.
    """
    lines = []
    # Column number -> text and remaining rows of a cell that started higher up.
    from_above: dict[int, tuple[str, int]] = {}

    for row in table:
        texts: list[str] = []
        waiting = list(row)
        while waiting or len(texts) in from_above:
            column = len(texts)
            if column in from_above:
                text, rows_left = from_above.pop(column)
                texts.append(text)
                if rows_left > 1:
                    from_above[column] = (text, rows_left - 1)
                continue
            cell = waiting.pop(0)
            text = " ".join(cell.text.split())
            for covered in range(column, column + cell.columns):
                texts.append(text)
                if cell.rows > 1:
                    from_above[covered] = (text, cell.rows - 1)
        if any(texts):
            lines.append(" | ".join(texts))

    return lines
