"""Detail records backed by the original OOXML cells."""

from __future__ import annotations

import csv
from collections.abc import Iterator
from dataclasses import dataclass
from io import StringIO
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from langparse.types import ParsedDocumentResult
from langparse.workbooks.queries import iter_logical_tables
from langparse.workbooks.types import (
    CellSnapshot,
    LogicalRow,
    LogicalTable,
    SheetSnapshot,
    SourceRef,
    WorkbookIR,
)

if TYPE_CHECKING:
    from pandas import DataFrame

ValueMode = Literal["typed", "raw", "display"]
_SOURCE = "_source_range"


def _headers(table: LogicalTable) -> tuple[str, ...]:
    # Reserve the provenance column even for exports that omit it so names stay stable.
    used = {_SOURCE}
    names = []
    for column in table.columns:
        base = " / ".join(part for part in column.path if part) or column.coordinate
        name = base
        index = 1
        while name in used:
            index += 1
            name = f"{base} ({index})"
        used.add(name)
        names.append(name)
    return tuple(names)


@dataclass(frozen=True)
class TableRowView:
    """Cells are aligned with TableView.headers, including missing positions."""

    row: LogicalRow
    cells: tuple[CellSnapshot | None, ...]

    @property
    def source_ref(self) -> SourceRef:
        return self.row.source_ref


def _value(cell: CellSnapshot | None, mode: ValueMode) -> Any:
    if cell is None:
        return "" if mode == "display" else None
    if mode == "display":
        return cell.display_value
    if mode == "typed" and cell.formula is not None:
        return cell.cached_value
    return cell.raw_value


class TableView:
    """Export data rows only. The underlying table retains every row and header path."""

    def __init__(self, table: LogicalTable, sheets: dict[str, SheetSnapshot], source: Path):
        self.table = table
        self.headers = _headers(table)
        self._source = source
        self._sheets = sheets

    def iter_rows(self) -> Iterator[TableRowView]:
        """Yield detail records with the source cells, without recalculating formulas."""
        from openpyxl.utils import get_column_letter, range_boundaries

        for row in self.table.rows:
            if row.role != "data":
                continue
            ref = row.source_ref
            sheet = self._sheets[ref.sheet_name]
            # Sparse source_cells skips blanks. Each continuation may start in a
            # different column, so derive positions from this row's own range.
            left, number, right, end = range_boundaries(ref.range)
            if number != end or right - left + 1 != len(self.headers):
                raise ValueError(f"Row range does not match the logical table: {ref.key}")
            cells = tuple(
                sheet.cells.get(f"{get_column_letter(col)}{number}")
                for col in range(left, right + 1)
            )
            yield TableRowView(row, cells)

    def _columns(self, include_source: bool) -> tuple[str, ...]:
        return (*self.headers, _SOURCE) if include_source else self.headers

    def iter_records(
        self, *, values: ValueMode = "typed", include_source: bool = False
    ) -> Iterator[dict[str, Any]]:
        """Use native values and cached formula results (None if missing) by default.

        Use raw for the stored formula expression or display for snapshot text.
        """
        _validate_mode(values)
        for row in self.iter_rows():
            record = {
                key: _value(cell, values) for key, cell in zip(self.headers, row.cells, strict=True)
            }
            if include_source:
                record[_SOURCE] = row.source_ref.key
            yield record

    def to_records(
        self, *, values: ValueMode = "typed", include_source: bool = False
    ) -> list[dict[str, Any]]:
        return list(self.iter_records(values=values, include_source=include_source))

    def to_dataframe(
        self, *, values: ValueMode = "typed", include_source: bool = False
    ) -> DataFrame:
        """Build a pandas DataFrame, including column names for an empty table."""
        try:
            from pandas import DataFrame
        except ImportError as exc:
            raise ImportError('DataFrame export requires pip install "langparse[excel]"') from exc
        return DataFrame.from_records(
            self.iter_records(values=values, include_source=include_source),
            columns=self._columns(include_source),
        )

    def to_csv(
        self,
        path: str | Path,
        *,
        values: ValueMode = "typed",
        include_source: bool = False,
    ) -> Path:
        """Export UTF-8 CSV. Raw mode writes formulas verbatim."""
        from langparse.services.safe_output import atomic_write_text, validate_destinations

        validate_destinations([self._source], [path])
        stream = StringIO(newline="")
        writer = csv.DictWriter(
            stream,
            fieldnames=self._columns(include_source),
            lineterminator="\n",
            quoting=csv.QUOTE_ALL,
        )
        writer.writeheader()
        writer.writerows(self.iter_records(values=values, include_source=include_source))
        return atomic_write_text(path, stream.getvalue())


def _validate_mode(mode: ValueMode) -> None:
    if mode not in ("typed", "raw", "display"):
        raise ValueError("values must be 'typed', 'raw' or 'display'")


def iter_table_views(
    result: ParsedDocumentResult, *, merge_continuations: bool = True
) -> Iterator[TableView]:
    """Yield one exportable view per logical table, sharing workbook facts."""
    workbook = result.structure
    if not isinstance(workbook, WorkbookIR) or workbook.snapshot is None:
        raise TypeError(
            "iter_table_views requires a parsed .xlsx or .xlsm workbook with cell facts"
        )
    sheets = {sheet.name: sheet for sheet in workbook.snapshot.sheets}
    source = Path(result.source).absolute()
    for table in iter_logical_tables(result, merge_continuations=merge_continuations):
        yield TableView(table, sheets, source)
