import csv
from pathlib import Path

import pytest
from openpyxl import load_workbook

from langparse import AutoParser
from langparse.workbooks import iter_table_views

FIXTURES = Path(__file__).parents[1] / "samples" / "workbook_quality" / "fixtures"


def test_records_preserve_formula_and_cached_values():
    result = AutoParser.parse_result(FIXTURES / "formula_hidden.xlsx")
    view = next(iter_table_views(result))
    row = next(view.iter_rows())
    assert row.cells[2].formula == "=B2*2"
    assert view.to_records()[0] == {"Item": "Alpha", "Rate": 2, "Amount": None}
    assert view.to_records(values="raw")[0]["Amount"] == "=B2*2"
    row.cells[2].cached_value = 4
    row.cells[2].display_value = "4.00"
    assert view.to_records()[0]["Amount"] == 4
    assert view.to_records(values="display")[0]["Amount"] == "4.00"


def test_continuation_uses_each_rows_own_column_offset(tmp_path):
    book = load_workbook(FIXTURES / "continuation.xlsx")
    book.worksheets[1].insert_cols(1, 2)
    source = tmp_path / "shifted.xlsx"
    book.save(source)
    parsed = AutoParser.parse_result(source)
    (view,) = iter_table_views(parsed)
    assert view.to_records(include_source=True) == [
        {"Name": "Alpha", "Code": "Item 1", "Value": 1, "_source_range": "清单1!A4:C4"},
        {"Name": "Beta", "Code": "Item 2", "Value": 2, "_source_range": "清单2!C4:E4"},
    ]
    assert len(list(iter_table_views(parsed, merge_continuations=False))) == 2
    frame = view.to_dataframe(include_source=True)
    assert frame.to_dict("records") == view.to_records(include_source=True)


def test_sparse_rows_keep_column_positions_and_header_paths():
    parsed = AutoParser.parse_result(FIXTURES / "repeated_fragments.xlsx")
    (view,) = iter_table_views(parsed)
    assert view.headers[8] == "其中 / 人工费"
    row = next(view.iter_rows())
    assert len(row.cells) == len(view.headers)
    assert row.cells[3] is None
    assert row.cells[2].coordinate == "C5"
    assert view.to_records()[0]["其中 / 人工费"] is None
    view.table.columns[0].path = ["_source_range"]
    view.table.columns[1].path = ["项目名称"]
    (renamed,) = iter_table_views(parsed)
    assert renamed.headers[:3] == ("_source_range (2)", "项目名称", "项目名称 (2)")


def test_csv_protects_input_and_round_trips_text(tmp_path):
    source = tmp_path / "input.xlsx"
    book = load_workbook(FIXTURES / "formula_hidden.xlsx")
    book.active["A2"] = 'A,"B"\n中文'
    book.save(source)
    view = next(iter_table_views(AutoParser.parse_result(source)))
    with pytest.raises(ValueError, match="overwrite"):
        view.to_csv(source)
    output = view.to_csv(tmp_path / "data.csv", values="raw", include_source=True)
    with output.open(encoding="utf-8", newline="") as stream:
        assert next(csv.DictReader(stream)) == {
            "Item": 'A,"B"\n中文',
            "Rate": "2",
            "Amount": "=B2*2",
            "_source_range": "Data!A2:C2",
        }
    before = output.read_bytes()
    with pytest.raises(ValueError, match="values"):
        view.to_csv(output, values="unknown")
    assert output.read_bytes() == before
