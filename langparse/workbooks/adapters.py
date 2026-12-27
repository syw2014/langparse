from __future__ import annotations

import hashlib
import json
import re
import warnings as python_warnings
from copy import copy
from dataclasses import asdict
from datetime import date, datetime, time
from pathlib import Path
from typing import Any, Protocol
from zipfile import ZipFile

from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.utils import get_column_letter, range_boundaries

from langparse.workbooks.reference_types import (
    DefinedNameFact,
    ExcelTableFact,
    WorkbookReferenceFacts,
)
from langparse.workbooks.references import extract_reference_facts
from langparse.workbooks.types import (
    CellSnapshot,
    RegionAnchor,
    SheetSnapshot,
    SourceRef,
    WorkbookSnapshot,
)


class WorkbookAdapter(Protocol):
    def snapshot(self, path: str | Path) -> WorkbookSnapshot: ...


class OOXMLWorkbookAdapter:
    """Extract OOXML workbook facts without interpreting table semantics."""

    def snapshot(self, path: str | Path) -> WorkbookSnapshot:
        workbook_path = Path(path)
        keep_vba = workbook_path.suffix.lower() == ".xlsm"
        # File-like input intentionally bypasses openpyxl's extension gate.
        # LangParse routes by content, so a valid OOXML workbook renamed to
        # ``.csv`` must still be readable as a workbook.
        formula_stream = workbook_path.open("rb")
        value_stream = workbook_path.open("rb")
        warnings: list[str] = []
        try:
            with python_warnings.catch_warnings(record=True) as emitted:
                python_warnings.simplefilter("always")
                formula_book, cache, value_sheets = _read_sheets(
                    formula_stream, value_stream, keep_vba
                )
            read_warnings = list(dict.fromkeys(str(item.message) for item in emitted))
            warnings.extend(read_warnings)
            drawing_read_errors = [
                message for message in read_warnings if _drawing_read_loss(message)
            ]
            reference_facts = WorkbookReferenceFacts()
            for owner, scope in [
                (formula_book, None),
                *[(s, s.title) for s in formula_book.worksheets],
            ]:
                reference_facts.defined_names.extend(
                    DefinedNameFact(name, definition.attr_text or "", scope)
                    for name, definition in sorted(owner.defined_names.items())
                )
            for sheet in formula_book.worksheets:
                reference_facts.tables.extend(
                    ExcelTableFact(
                        table.name,
                        SourceRef(sheet.title, table.ref),
                        [column.name for column in table.tableColumns],
                        table.headerRowCount if table.headerRowCount is not None else 1,
                        table.totalsRowCount or 0,
                    )
                    for table in sorted(sheet.tables.values(), key=lambda t: t.name)
                )
            defined_name_anchors = _defined_name_region_anchors(
                formula_book,
                warnings,
                scope="workbook",
            )
            local_defined_name_anchors = {
                sheet.title: _defined_name_region_anchors(
                    sheet,
                    warnings,
                    scope="worksheet",
                ).get(sheet.title, [])
                for sheet in formula_book.worksheets
            }
            local_defined_names = {
                sheet.title: {name.casefold() for name in sheet.defined_names}
                for sheet in formula_book.worksheets
            }
            sheets = [
                self._snapshot_sheet(
                    formula_sheet,
                    value_sheets[formula_sheet.title],
                    index,
                    warnings,
                    _merge_defined_name_anchors(
                        defined_name_anchors.get(formula_sheet.title, []),
                        local_defined_name_anchors.get(formula_sheet.title, []),
                        local_defined_names.get(formula_sheet.title, set()),
                    ),
                )
                for index, formula_sheet in enumerate(formula_book.worksheets)
            ]
        finally:
            if "formula_book" in locals():
                formula_book.close()
            if "cache" in locals():
                cache.close()
            formula_stream.close()
            value_stream.close()

        snapshot = WorkbookSnapshot(
            source=str(workbook_path),
            filename=workbook_path.name,
            sheets=sheets,
            reference_facts=reference_facts,
            metadata={
                "format": workbook_path.suffix.lower(),
                "warnings": warnings,
                "drawing_read_errors": drawing_read_errors,
            },
        )

        extract_reference_facts(snapshot)
        return snapshot

    def _snapshot_sheet(
        self,
        formula_sheet: Any,
        value_sheet: Any,
        index: int,
        warnings: list[str],
        defined_name_anchors: list[RegionAnchor],
    ) -> SheetSnapshot:
        hidden_rows = sorted(
            row_index
            for row_index, dimension in formula_sheet.row_dimensions.items()
            if dimension.hidden
        )
        hidden_columns = sorted(
            column
            for column, dimension in formula_sheet.column_dimensions.items()
            if dimension.hidden
        )
        row_heights = {
            row_index: float(dimension.height)
            for row_index, dimension in formula_sheet.row_dimensions.items()
            if dimension.height is not None
        }
        column_widths = {
            column: float(dimension.width)
            for column, dimension in formula_sheet.column_dimensions.items()
            if dimension.width is not None
        }

        # Openpyxl style IDs are local to a workbook. Keep the cache scoped
        # to this sheet so unrelated workbooks cannot share fingerprints.
        styles: dict[int, tuple[str, str]] = {}

        def fingerprints(cell: Any) -> tuple[str, str]:
            style = cell.style_id
            if style not in styles:
                styles[style] = _style_fingerprint(cell), _style_fingerprint(cell, visual_only=True)
            return styles[style]

        # Normal-mode openpyxl iter_rows() creates a Cell for every empty position
        # up to max_row * max_column. Only visit materialized worksheet cells.
        stored = getattr(formula_sheet, "_cells", None)
        if stored is None:
            stored = {(c.row, c.column): c for row in formula_sheet.iter_rows() for c in row}
        captured: dict[tuple[int, int], CellSnapshot] = {}
        hidden_row_set = set(hidden_rows)
        hidden_column_set = set(hidden_columns)
        formulas = []
        for position, cell in stored.items():
            if isinstance(cell, MergedCell) or not _should_capture(cell):
                continue
            coordinate = cell.coordinate
            formula = cell.value if cell.data_type == "f" else None
            cached_value = None if formula is not None else cell.value
            style_id, visual_style_id = fingerprints(cell)
            captured[position] = CellSnapshot(
                coordinate=coordinate,
                raw_value=cell.value,
                display_value=_display_value(
                    cached_value if cached_value is not None else cell.value
                ),
                formula=formula,
                cached_value=cached_value,
                data_type=str(cell.data_type or ""),
                number_format=cell.number_format or "General",
                style_id=style_id,
                visual_style_id=visual_style_id,
                hyperlink=_hyperlink_value(cell.hyperlink),
                comment=cell.comment.text if cell.comment is not None else None,
                hidden=cell.row in hidden_row_set or cell.column_letter in hidden_column_set,
            )

            if formula is not None:
                formulas.append(position)

        if formulas:
            _apply_formula_cache(value_sheet, formulas, captured)

        merged_ranges = sorted(str(cell_range) for cell_range in formula_sheet.merged_cells.ranges)
        for merged_range in formula_sheet.merged_cells.ranges:
            min_col, min_row, max_col, max_row = range_boundaries(str(merged_range))
            anchor = f"{get_column_letter(min_col)}{min_row}"
            anchor_cell = formula_sheet[anchor]
            style_id, visual_style_id = fingerprints(anchor_cell)
            anchor_snapshot = captured.setdefault(
                (min_row, min_col),
                CellSnapshot(
                    coordinate=anchor,
                    raw_value=anchor_cell.value,
                    display_value=_display_value(anchor_cell.value),
                    data_type=str(anchor_cell.data_type or ""),
                    number_format=anchor_cell.number_format or "General",
                    style_id=style_id,
                    visual_style_id=visual_style_id,
                ),
            )
            anchor_snapshot.rowspan = max_row - min_row + 1
            anchor_snapshot.colspan = max_col - min_col + 1
            for row_index in range(min_row, max_row + 1):
                for column_index in range(min_col, max_col + 1):
                    coordinate = f"{get_column_letter(column_index)}{row_index}"
                    if coordinate == anchor:
                        continue
                    captured.setdefault(
                        (row_index, column_index),
                        CellSnapshot(coordinate=coordinate, merge_anchor=anchor),
                    ).merge_anchor = anchor

        from langparse.workbooks.objects import extract_objects

        objects = [asdict(obj) for obj in extract_objects(formula_sheet)]
        warnings.extend(note for obj in objects for note in obj["diagnostics"])

        region_anchors = [
            RegionAnchor(
                kind="excel_table",
                source_ref=SourceRef(
                    sheet_name=formula_sheet.title,
                    range=_normalize_anchor_range(table.ref),
                ),
                name=table.name,
                scope="worksheet",
            )
            for table in sorted(formula_sheet.tables.values(), key=lambda item: item.name)
        ]
        region_anchors.extend(defined_name_anchors)
        region_anchors.sort(
            key=lambda item: (
                {"excel_table": 0, "defined_name": 1}.get(item.kind, 99),
                item.source_ref.range,
                item.name or "",
            )
        )

        return SheetSnapshot(
            name=formula_sheet.title,
            index=index,
            visibility=formula_sheet.sheet_state,
            used_range=_used_range(captured, region_anchors),
            print_area=_print_areas(formula_sheet.print_area),
            row_heights=row_heights,
            column_widths=column_widths,
            hidden_rows=hidden_rows,
            hidden_columns=hidden_columns,
            merged_ranges=merged_ranges,
            cells={captured[k].coordinate: captured[k] for k in sorted(captured)},
            objects=objects,
            region_anchors=region_anchors,
        )


def _defined_name_region_anchors(
    owner: Any,
    warnings: list[str],
    *,
    scope: str,
) -> dict[str, list[RegionAnchor]]:
    anchors: dict[str, list[RegionAnchor]] = {}
    for name, definition in sorted(owner.defined_names.items()):
        try:
            destinations = list(definition.destinations)
        except (AttributeError, TypeError, ValueError):
            warnings.append("defined_name_anchor_unsupported")
            continue
        for sheet_name, target in destinations:
            try:
                normalized = _normalize_anchor_range(target)
            except ValueError:
                warnings.append("defined_name_anchor_unsupported")
                continue
            anchors.setdefault(sheet_name, []).append(
                RegionAnchor(
                    kind="defined_name",
                    source_ref=SourceRef(sheet_name=sheet_name, range=normalized),
                    name=name,
                    scope=scope,
                )
            )
    return anchors


def _merge_defined_name_anchors(
    workbook_anchors: list[RegionAnchor],
    worksheet_anchors: list[RegionAnchor],
    worksheet_names: set[str],
) -> list[RegionAnchor]:
    return [
        *[
            anchor
            for anchor in workbook_anchors
            if anchor.name is None or anchor.name.casefold() not in worksheet_names
        ],
        *worksheet_anchors,
    ]


def _normalize_anchor_range(value: str) -> str:
    normalized = value.replace("$", "")
    if "," in normalized or "!" in normalized:
        raise ValueError("region anchor must be a single local range")
    boundaries = range_boundaries(normalized)
    if any(boundary is None for boundary in boundaries):
        raise ValueError("region anchor must have finite row and column bounds")
    return normalized


def _should_capture(cell: Any) -> bool:
    return (
        cell.value is not None
        or cell.has_style
        or cell.comment is not None
        or cell.hyperlink is not None
    )


def _display_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    return str(value)


def _hyperlink_value(hyperlink: Any) -> str | None:
    if hyperlink is None:
        return None
    return hyperlink.target or hyperlink.location


def _color_payload(color: Any) -> dict[str, Any] | None:
    if color is None:
        return None
    return {
        "type": color.type,
        "rgb": color.rgb if color.type == "rgb" else None,
        "indexed": color.indexed if color.type == "indexed" else None,
        "theme": color.theme if color.type == "theme" else None,
        "tint": color.tint,
    }


def _side_payload(side: Any) -> dict[str, Any]:
    return {"style": side.style, "color": _color_payload(side.color)}


def _style_fingerprint(cell: Any, *, visual_only: bool = False) -> str:
    if not cell.has_style and not visual_only:
        return ""
    payload = {
        "font": {
            "name": cell.font.name,
            "size": cell.font.sz,
            "bold": cell.font.b,
            "italic": cell.font.i,
            "underline": cell.font.u,
            "strike": cell.font.strike,
            "color": _color_payload(cell.font.color),
        },
        "fill": {
            "type": cell.fill.fill_type,
            "foreground": _color_payload(cell.fill.fgColor),
            "background": _color_payload(cell.fill.bgColor),
        },
        "border": {
            "left": _side_payload(cell.border.left),
            "right": _side_payload(cell.border.right),
            "top": _side_payload(cell.border.top),
            "bottom": _side_payload(cell.border.bottom),
        },
        "alignment": {
            "horizontal": cell.alignment.horizontal,
            "vertical": cell.alignment.vertical,
            "wrap_text": cell.alignment.wrap_text,
            "text_rotation": cell.alignment.text_rotation,
        },
    }
    if not visual_only:
        payload["number_format"] = cell.number_format
        payload["protection"] = {
            "locked": cell.protection.locked,
            "hidden": cell.protection.hidden,
        }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:16]


def _read_sheets(formula_stream, value_stream, keep_vba):
    """Reuse sheet paths, shared strings and styles from the formula reader.

    Opening a second read-only workbook scans all rows just to find dimensions
    when the optional dimension tag is absent. We already have cell positions.
    """
    try:
        from openpyxl.reader.excel import ExcelReader
        from openpyxl.worksheet._read_only import ReadOnlyWorksheet
    except ImportError:
        book = load_workbook(formula_stream, keep_vba=keep_vba)
    else:
        reader = ExcelReader(formula_stream, keep_vba=keep_vba)
        reader.read()
        book = reader.wb

        class CacheSheet(ReadOnlyWorksheet):
            def _get_size(self):
                pass  # Both cache readers below supply their own bounds.

            def _get_source(self):
                return archive.open(self._worksheet_path)

        archive = ZipFile(value_stream)
        try:
            paths = {
                sheet.name: rel.target
                for sheet, rel in reader.parser.find_sheets()
                if rel.target in reader.valid_files and "chartsheet" not in rel.Type
            }
            # iter_rows also consults parent.data_only when the fast cache
            # parser is unavailable. Share styles without changing the formula book.
            value_parent = copy(book)
            value_parent._data_only = True
            sheets = {
                sheet.title: CacheSheet(
                    value_parent, sheet.title, paths[sheet.title], reader.shared_strings
                )
                for sheet in book.worksheets
            }
            return book, archive, sheets
        except (KeyError, TypeError, AttributeError):
            archive.close()

    values = load_workbook(value_stream, read_only=True, data_only=True)
    return book, values, values


def _formula_cache_rows(value_sheet):
    """Use openpyxl's typed decoding, skipping non-formula cells on the second pass."""
    try:
        from openpyxl.worksheet._reader import FORMULA_TAG, WorkSheetParser

        open_source = value_sheet._get_source
        shared_strings = value_sheet._shared_strings
        book = value_sheet.parent
        date_formats = book._date_formats
        timedelta_formats = book._timedelta_formats
    except (ImportError, AttributeError):
        # The optimized reader uses openpyxl internals. Keep a public API fallback.
        return None

    class CacheReader(WorkSheetParser):
        def parse_row(self, row):
            formulas = [cell for cell in row if cell.find(FORMULA_TAG) is not None]
            # Implicit columns depend on preceding cells, so retain the entire
            # row when a formula has no explicit address.
            if all(cell.get("r") for cell in formulas):
                row[:] = formulas
            return super().parse_row(row)

    def rows():
        with open_source() as source:
            reader = CacheReader(
                source,
                shared_strings,
                data_only=True,
                epoch=book.epoch,
                date_formats=date_formats,
                timedelta_formats=timedelta_formats,
            )
            yield from reader.parse()

    return rows()


def _apply_formula_cache(value_sheet, formulas, captured):
    """Stream cached results once, with bounds taken from actual formula cells.

    Some producers write incorrect worksheet dimensions. Supplying explicit
    limits also avoids padding all rows to the width of a distant styled cell.
    """
    rows = _formula_cache_rows(value_sheet)
    if rows is not None:
        for _, values in rows:
            for value in values:
                cached = value["value"]
                if cached is not None:
                    cell = captured.get((value["row"], value["column"]))
                    if cell is not None and cell.formula is not None:
                        cell.cached_value = cached
                        cell.display_value = _display_value(cached)
        return
    formulas.sort()
    first_col = min(c for _, c in formulas)
    last_col = max(c for _, c in formulas)
    rows = value_sheet.iter_rows(
        min_row=1, max_row=formulas[-1][0], min_col=first_col, max_col=last_col, values_only=True
    )
    index = 0
    for row_number, values in enumerate(rows, 1):
        while index < len(formulas) and formulas[index][0] == row_number:
            position = formulas[index]
            cached = values[position[1] - first_col]
            if cached is not None:
                cell = captured[position]
                cell.cached_value = cached
                cell.display_value = _display_value(cached)
            index += 1


def _used_range(
    cells: dict[tuple[int, int], CellSnapshot],
    region_anchors: list[RegionAnchor],
) -> str | None:
    left, top, right, bottom = 16384, 1048576, 0, 0
    for row, column in cells:
        if column < left:
            left = column
        if column > right:
            right = column
        if row < top:
            top = row
        if row > bottom:
            bottom = row
    for anchor in region_anchors:
        if anchor.kind == "excel_table":
            a, b, c, d = range_boundaries(anchor.source_ref.range)
            left, top, right, bottom = min(left, a), min(top, b), max(right, c), max(bottom, d)
    if not right:
        return None
    return f"{get_column_letter(left)}{top}:{get_column_letter(right)}{bottom}"


def _print_areas(print_area: Any) -> list[str]:
    if not print_area:
        return []
    parts = re.split(r",(?=(?:[^']*'[^']*')*[^']*$)", str(print_area))
    return [re.sub(r"^'([^']+)'!", r"\1!", part.strip()) for part in parts]


def _object_anchor(obj: Any, sheet_name: str, warnings: list[str]) -> str | None:
    anchor = getattr(obj, "anchor", None)
    if isinstance(anchor, str):
        return anchor
    marker = getattr(anchor, "_from", None)
    if marker is not None:
        return f"{get_column_letter(marker.col + 1)}{marker.row + 1}"
    warnings.append(f"Unable to resolve object anchor on sheet {sheet_name}")
    return None


def _chart_title(chart: Any) -> str | None:
    title = getattr(chart, "title", None)
    if title is None:
        return None
    return str(title)


def _drawing_read_loss(message: str) -> bool:
    lowered = message.lower()
    return (
        "drawingml support is incomplete" in lowered
        or "unable to read chart" in lowered
        or ("image" in lowered and ("removed" in lowered or "dropped" in lowered))
    )
