from html import escape
from types import SimpleNamespace

import pytest

from langparse.engines.pdf.deepdoc_engine import DeepDocEngine


def _parse(monkeypatch, tmp_path, read_grid, *, numbered=True):
    rows = [
        ["8", "eight", "A"],
        ["9", "nine Group B kg 10", "B"],
        ["", "", "C"],
        ["11", "eleven", "D"],
        ["12", "twelve", "E"],
        ["13", "thirteen", "F"],
        ["14" if numbered else "", "fourteen", "G"],
    ]
    html = (
        "<table><caption>Products</caption>"
        + "".join(
            "<tr>" + "".join(f"<td>{escape(cell)}</td>" for cell in row) + "</tr>" for row in rows
        )
        + "</table>"
    )
    box = {"page_number": 1, "layout_type": "table", "text": html}
    engine = DeepDocEngine(parser=SimpleNamespace(parse_into_bboxes=lambda path: [box]))
    monkeypatch.setattr(engine, "_classify_ocr_pages", lambda _: {1: True})
    monkeypatch.setattr(engine, "_read_grid", read_grid)
    result = engine.process_document(tmp_path / "sample.pdf")
    assert box["text"] == html
    return result


def _grid():
    return {
        "source": "ocr_grid",
        "image_size_px": [200, 400],
        "x_edges_px": [10, 40, 120, 190],
        "y_edges_px": [20, 40, 60, 100, 120],
        "rows": [
            ["8", "eight", "A"],
            ["9", "nine", "B"],
            ["10", "ten & kg", "C"],
            ["11", "eleven", "D"],
        ],
    }


def test_split_mixed_numbered_rows_keeps_heading_original_and_bounds(monkeypatch, tmp_path):
    plain = "9\nnine\nB\nGroup B\n10\nten & kg\nC"
    result = _parse(monkeypatch, tmp_path, lambda *_: (plain, [_grid()], None), numbered=False)
    page = result.pages[0]
    assert page.tables[0]["rows"][1:4] == [
        ["9", "nine", "B"],
        ["Group B", "", ""],
        ["10", "ten & kg", "C"],
    ]
    assert page.tables[0]["rows"][-1][0] == ""
    assert "Products" in page.elements[0].text and "ten &amp; kg" in page.elements[0].text
    assert "| 10 | ten & kg | C |" in result.markdown_content
    assert "10\tten & kg\tC" in page.plain_text
    checks = {c["issue"]: c for c in page.metadata["table_row_checks"]}
    assert checks["mixed_rows"]["original_rows"][0][1] == "nine Group B kg 10"
    assert checks["mixed_rows"]["row_bounds_px"] == [[10, 40, 190, 60], [10, 60, 190, 100]]
    assert checks["missing_serial"]["status"] == "unresolved"
    assert result.diagnostics.status == "partial"


@pytest.mark.parametrize("problem", ["neighbor", "value", "repeated", "caption", "unavailable"])
def test_conflicting_or_missing_ocr_preserves_original(monkeypatch, tmp_path, problem):
    def read_grid(*args):
        plain = "9\nnine\nB\nGroup B\n10\nten & kg\nC"
        grid = _grid()
        if problem == "neighbor":
            grid["rows"][0][1] = "unexpected"
        elif problem == "value":
            grid["rows"][2][2] = "Z"
        elif problem == "caption":
            plain = plain.replace("Group B", "Group X")
        elif problem == "unavailable":
            raise ImportError("no OCR")
        return plain, [grid, grid] if problem == "repeated" else [grid], None

    result = _parse(monkeypatch, tmp_path, read_grid)
    page = result.pages[0]
    assert page.tables[0]["rows"][1:3] == [["9", "nine Group B kg 10", "B"], ["", "", "C"]]
    assert page.metadata["table_row_checks"][0]["status"] == "unresolved"
    assert result.diagnostics.status == "partial"


def test_recovered_serial_does_not_overwrite_conflicting_measure(monkeypatch, tmp_path):
    grid = _grid()
    grid["rows"] = [["13", "thirteen", "F"], ["14", "fourteen", "999"]]
    grid["sequence_anomalies"] = [{"row": 2, "observed": "", "corrected": "14"}]
    result = _parse(monkeypatch, tmp_path, lambda *_: ("", [grid], None), numbered=False)
    page = result.pages[0]
    assert page.tables[0]["rows"][-1] == ["14", "fourteen", "G"]
    check = next(c for c in page.metadata["table_row_checks"] if c["issue"] == "missing_serial")
    assert check["conflicting_value"] == "999"
    assert check["original_rows"] == [["", "fourteen", "G"]]
    assert result.diagnostics.status == "partial"
    grid["rows"][-2][1] = "other"
    result = _parse(monkeypatch, tmp_path, lambda *_: ("", [grid], None), numbered=False)
    assert result.pages[0].tables[0]["rows"][-1][0] == ""
