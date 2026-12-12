"""Recognise two-level grouped columns with vertically merged row labels."""

from openpyxl.utils import get_column_letter

from langparse.workbooks.types import SheetSnapshot


def record_shape(sheet: SheetSnapshot, row: int, left: int, right: int) -> tuple | None:
    """Match a fully populated label and measures by position, not by wording."""
    kinds = []
    for col in range(left, right + 1):
        cell = sheet.cells.get(f"{get_column_letter(col)}{row}")
        if not cell or cell.merge_anchor or not cell.display_value.strip():
            return None
        kinds.append(cell.data_type)
    if kinds[0] != "s" or sum(k in ("n", "f") for k in kinds[1:]) < 2:
        return None
    return tuple(kinds)


def grouped_header_start(
    sheet: SheetSnapshot, left: int, top: int, right: int, bottom: int
) -> int | None:
    if right - left < 2 or not sheet.merged_ranges:
        return None
    width = right - left + 1
    # Skip only full-width captions. A spanning parent on its own could
    # also be a title, so require both vertical and horizontal header merges.
    row = top
    while row + 3 <= bottom:
        first = sheet.cells.get(f"{get_column_letter(left)}{row}")
        if not first or first.colspan != width or first.rowspan != 1:
            break
        row += 1
    if row + 3 > bottom or not first or first.rowspan != 2:
        return None
    grouped = False
    col = left
    while col <= right:
        cell = sheet.cells.get(f"{get_column_letter(col)}{row}")
        if not cell or not isinstance(cell.raw_value, str) or not cell.display_value.strip():
            return None
        if cell.rowspan == 2 and cell.colspan == 1:
            col += 1
            continue
        if cell.rowspan != 1 or cell.colspan < 2 or col + cell.colspan - 1 > right:
            return None
        for sub in range(col, col + cell.colspan):
            child = sheet.cells.get(f"{get_column_letter(sub)}{row + 1}")
            if not child or child.merge_anchor or not child.display_value.strip():
                return None
        grouped = True
        col += cell.colspan
    if grouped:
        shape = record_shape(sheet, row + 2, left, right)
        if shape and shape == record_shape(sheet, row + 3, left, right):
            return row
    return None
