from pathlib import Path

import pytest

from langparse import AutoParser, ParsedDocumentResult
from langparse.workbooks import iter_logical_tables

FIXTURES = Path(__file__).parents[1] / "samples" / "workbook_quality" / "fixtures"


def test_logical_tables_keep_adjacent_tables_separate_with_evidence():
    parsed = AutoParser.parse_result(FIXTURES / "styled_adjacent_tables.xlsx")
    left, right = iter_logical_tables(parsed)
    assert [left.source_refs[0].key, right.source_refs[0].key] == ["Styled!A1:B3", "Styled!C1:D3"]
    assert [column.path for column in right.columns] == [["Item"], ["Amount"]]
    assert right.rows[1].values == ["First", "10"]
    assert right.rows[1].source_ref.key == "Styled!C2:D2"


def test_continuation_appears_once_and_members_remain_available():
    parsed = AutoParser.parse_result(FIXTURES / "continuation.xlsx")
    (combined,) = iter_logical_tables(parsed)
    assert [row.source_ref.key for row in combined.rows if row.role == "data"] == [
        "清单1!A4:C4",
        "清单2!A4:C4",
    ]
    first, second = iter_logical_tables(parsed, merge_continuations=False)
    assert first.source_refs + second.source_refs == combined.source_refs
    assert combined.confidence <= min(first.confidence, second.confidence)


def test_no_logical_tables_is_distinct_from_unsupported_input():
    parsed = AutoParser.parse_result(FIXTURES / "matrix.xlsx")
    assert list(iter_logical_tables(parsed)) == []
    with pytest.raises(TypeError, match="xlsx"):
        list(iter_logical_tables(ParsedDocumentResult("a.csv", "a.csv", "csv")))
