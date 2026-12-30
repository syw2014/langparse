from unittest.mock import Mock

import numpy as np
import pytest

from langparse import PDFParser
from langparse.engines.pdf.dtocr import DTSession
from langparse.engines.pdf.paddle import _page_result


def make_page(engine, html, boxes=()):
    image = np.zeros((100, 70, 3), dtype=np.uint8)
    data = {
        "width": 70,
        "height": 100,
        "overall_ocr_res": {
            "rec_texts": ["old"],
            "rec_boxes": [[0, 0, 10, 9]],
            "rec_scores": [0.6],
        },
        "parsing_res_list": [
            {"block_label": "table", "block_content": html, "block_bbox": [2, 10, 70, 98]}
        ],
        "table_res_list": [{"pred_html": html, "cell_box_list": boxes}],
    }
    with DTSession(engine) as dt:
        return _page_result(data, 3, 144, dt, image)


@pytest.mark.parametrize("answer,accepted", [("9", True), ("8", False), ("9.", False)])
def test_review_requires_source_and_exact_agreement(answer, accepted):
    engine = PDFParser(engine="paddle", ocr_fallback="dtocr").engine
    engine.dt_client = Mock()
    engine.dt_client.recognize.side_effect = ["other", answer]
    html = (
        "<table><tr><th>序号</th><th>指标</th></tr>"
        + "".join(f"<tr><td>{n}</td><td>X</td></tr>" for n in range(5, 9))
        + '<tr><td colspan="2">组</td></tr><tr><td></td><td>Y</td></tr></table>'
    )
    boxes = [
        [x, y, x + 20, y + 10] for y in range(10, 80, 10) for x in (1, 21) if y != 60 or x == 1
    ]
    page = make_page(engine, html, boxes)
    table = page.tables[0]
    assert table["dtocr"][0]["accepted"] is accepted
    assert table["dtocr"][0]["bbox"] == [0, 69, 22, 81]
    assert table["rows"][-1] == ["9" if accepted else "", "Y"]
    assert ("sequence_anomalies" not in table) is accepted
    assert page.elements[0].text == page.markdown_content == table["html"]
    assert table.get("paddle_html", table["html"]) == html
    line = page.metadata["ocr_lines"][0]
    assert line["text"] == "old" and line["dtocr"]["candidate"] == "other"
    engine.dt_client.recognize.side_effect = None
    engine.dt_client.recognize.return_value = "9"
    assert make_page(engine, html, boxes[:-1]).tables[0]["html"] == html


def test_table_backend_keeps_source_and_does_not_reassign_boxes():
    engine = PDFParser(engine="dtocr").engine
    engine.dt_client = Mock()
    engine.dt_client.recognize.return_value = "<fcel>new<lcel><nl>"
    html = "<table><tr><td>old</td></tr></table>"
    page = make_page(engine, html, [[2, 10, 70, 98]])
    table = page.tables[0]
    assert table["rows"] == [["new", "new"]]
    assert table["paddle_html"] == html and "cell_boxes_px" not in table
    assert table["paddle_cell_boxes_px"] == [[2, 10, 70, 98]]
    assert page.plain_text == "new\tnew"
    assert page.elements[0].text == page.markdown_content == table["html"]
    assert page.metadata["engine_name"] == "dtocr"
    engine.dt_client.recognize.return_value = "<fcel>truncated"
    fallback = make_page(engine, html)
    assert fallback.tables[0]["html"] == html
    assert fallback.metadata["ocr_issue"] == "dtocr_fallback"


def test_missing_model_retains_paddle_data(tmp_path):
    engine = PDFParser(engine="dtocr", dtocr_dir=tmp_path).engine
    page = make_page(engine, "<table><tr><td>old</td></tr></table>")
    assert page.plain_text == "old"
    assert "Missing DT-OCR model" in page.tables[0]["dtocr"][0]["error"]


def test_table_rejects_lost_rows_and_records_aligned_differences():
    engine = PDFParser(engine="dtocr").engine
    engine.dt_client = Mock()
    html = "<table><tr><td>1</td><td>铝</td></tr><tr><td>2</td><td>0.3</td></tr></table>"
    engine.dt_client.recognize.return_value = "<fcel>1<fcel>铅<nl>"
    rejected = make_page(engine, html)
    assert rejected.tables[0]["html"] == html
    assert rejected.metadata["ocr_issue"] == "dtocr_fallback"
    engine.dt_client.recognize.return_value += "<fcel>2<fcel>0.3<nl>"
    result = make_page(engine, html)
    assert result.tables[0]["dtocr"][0]["differences"] == [
        {"row": 1, "column": 2, "paddle": "铝", "dtocr": "铅"}
    ]


def test_formula_region_preserves_source_and_uses_latex_in_both_views():
    engine = PDFParser(engine="dtocr").engine
    engine.dt_client = Mock()
    engine.dt_client.recognize.return_value = r"\[x^2\]"
    data = {
        "width": 10,
        "height": 10,
        "parsing_res_list": [
            {"block_label": "formula", "block_bbox": [1, 1, 9, 9], "block_content": "x2"}
        ],
    }
    with DTSession(engine) as dt:
        page = _page_result(data, 1, 144, dt, np.zeros((10, 10, 3), dtype=np.uint8))
    assert page.plain_text == page.markdown_content == page.elements[0].text == r"\[x^2\]"
    assert page.elements[0].metadata["dtocr"]["original"] == "x2"
