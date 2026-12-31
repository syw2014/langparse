"""Direct queries on a parsed workbook without exporting a bundle."""

from collections.abc import Iterator

from langparse.types import ParsedDocumentResult
from langparse.workbooks.types import LogicalTable, WorkbookIR


def iter_logical_tables(
    result: ParsedDocumentResult, *, merge_continuations: bool = True
) -> Iterator[LogicalTable]:
    """Yield full logical tables in workbook order, sharing the parsed objects.

    Confirmed continuations appear once at their first member by default.
    Pass merge_continuations=False to inspect each source table separately.
    Rows retain all roles, including headers and totals. Select role == "data"
    when only detail records are needed.
    """
    workbook = result.structure
    if not isinstance(workbook, WorkbookIR):
        raise TypeError("iter_logical_tables requires a parsed .xlsx or .xlsm workbook")

    groups = workbook.table_continuations if merge_continuations else ()
    by_member = {member: group for group in groups for member in group.member_table_ids}
    emitted: set[str] = set()
    for sheet in workbook.sheets:
        for block in sheet.blocks:
            table = block.logical_table
            if table is None:
                continue
            group = by_member.get(table.table_id)
            if group is None:
                yield table
            elif group.continuation_id not in emitted:
                emitted.add(group.continuation_id)
                yield group.logical_table
