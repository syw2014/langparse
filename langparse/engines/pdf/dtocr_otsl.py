"""Decode DT-OCR table tokens without interpreting model text as HTML."""

import re
from html import escape

_CELL = re.compile(r"<([felux])cel>")


def otsl_to_html(text: str) -> str:
    """Reject incomplete rows and merges that cannot form rectangular HTML cells."""
    if not isinstance(text, str) or not text.rstrip().endswith("<nl>"):
        raise ValueError("Missing OTSL row terminator")
    grid = []
    for line in text.rstrip().removesuffix("<nl>").split("<nl>"):
        parts = _CELL.split(line.strip())
        if parts[0] or len(parts) == 1:
            raise ValueError("Invalid OTSL row")
        row = list(zip(parts[1::2], parts[2::2], strict=True))
        if grid and len(row) != len(grid[0]):
            raise ValueError("Inconsistent OTSL row widths")
        if any((token == "f") != bool(value.strip()) for token, value in row):
            raise ValueError("Unexpected OTSL cell content")
        grid.append(row)

    height, width = len(grid), len(grid[0])
    covered = set()
    html = ["<table>"]
    for y, row in enumerate(grid):
        html.append("<tr>")
        for x, (token, value) in enumerate(row):
            if (y, x) in covered:
                continue
            if token not in ("f", "e"):
                raise ValueError("Orphan OTSL merge token")
            right, bottom = x + 1, y + 1
            while right < width and row[right][0] == "l":
                covered.add((y, right))
                right += 1
            while bottom < height and grid[bottom][x][0] == "u":
                covered.add((bottom, x))
                for col in range(x + 1, right):
                    if grid[bottom][col][0] != "x":
                        raise ValueError("Nonrectangular OTSL merge")
                    covered.add((bottom, col))
                bottom += 1
            colspan = f' colspan="{right - x}"' if right > x + 1 else ""
            rowspan = f' rowspan="{bottom - y}"' if bottom > y + 1 else ""
            html.append(f"<td{colspan}{rowspan}>{escape(value.strip())}</td>")
        html.append("</tr>")
    html.append("</table>")
    return "".join(html)
