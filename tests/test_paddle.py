from types import SimpleNamespace

import pytest

from langparse import PDFParser
from langparse.engines.pdf import paddle, paddle_runtime


def test_paddle_preserves_page_evidence_and_partial_fallback(monkeypatch, tmp_path):
    path = tmp_path / "scan.pdf"
    path.write_bytes(b"stand-in")
    html = '<html><body><table><tr><td colspan="2">Amount</td></tr><tr><td>甲</td><td>1.20</td></tr></table></body></html>'
    ocr = {"rec_texts": ["原文"], "rec_scores": [0.96], "rec_boxes": [[3, 4, 5, 6]]}
    base = {"width": 40, "height": 50, "overall_ocr_res": ocr}
    data = [
        dict(
            base,
            parsing_res_list=[
                {
                    "block_label": "doc_title",
                    "block_content": "Report",
                    "block_bbox": [0, 0, 30, 5],
                },
                {"block_label": "table", "block_content": html, "block_bbox": [1, 6, 32, 33]},
                {"block_label": "image", "block_content": "", "block_bbox": [1, 35, 32, 46]},
            ],
            table_res_list=[{"pred_html": html, "cell_box_list": [[1, 6, 32, 11]]}],
        ),
        dict(base, parsing_res_list=[]),
    ]
    calls = []

    def create(model_dir, threads):
        calls.append((model_dir, threads))
        return SimpleNamespace(predict=lambda i: [SimpleNamespace(json={"res": data[i]})])

    monkeypatch.setattr(paddle_runtime, "create_pipeline", create)
    monkeypatch.setattr(paddle, "_render_pages", lambda *_: [(1, 2, 0), (2, 2, 1)])
    parser = PDFParser(engine="paddle", model_dir=tmp_path, cpu_threads=2)
    events = []
    result = parser.parse_result(path, progress_callback=events.append)
    page, fallback = result.pages
    assert page.tables[0]["rows"] == [["Amount", "Amount"], ["甲", "1.20"]]
    assert page.tables[0]["cell_boxes_px"] == [[1, 6, 32, 11]]
    assert page.images[0]["bbox"] == [1, 35, 32, 46]
    assert page.elements[0].text == "Report"
    assert page.metadata["ocr_lines"][0]["confidence"] == 0.96
    assert result.markdown_content.count("1.20") == 1
    assert "<html>" not in result.markdown_content
    assert fallback.plain_text == "原文"
    assert result.diagnostics.status == "partial"
    assert result.metadata["ocr_issues"] == {2: "no_layout_text"}
    assert [e.completed_units for e in events if e.unit == "pages"] == [1, 2]
    parser.parse_result(path)
    assert calls == [(tmp_path, 2)]


def test_paddle_requires_local_files_before_importing_models(tmp_path):
    with pytest.raises(FileNotFoundError, match="PP-OCRv6_small_det"):
        paddle_runtime.create_pipeline(tmp_path, 1)
    with pytest.raises(ValueError, match="cpu_threads"):
        paddle_runtime.create_pipeline(tmp_path, 0)


def test_number_gap_after_spanning_label_has_source_row_without_imputation():
    html = (
        "<table><tr><th>序号</th><th>指标</th></tr>"
        + "".join(f"<tr><td>{i}</td><td>X</td></tr>" for i in range(8, 13))
        + '<tr><td colspan="2">第二组</td></tr><tr><td></td><td>Y</td></tr></table>'
    )
    data = {
        "width": 40,
        "height": 50,
        "parsing_res_list": [{"block_label": "table", "block_content": html}],
    }
    page = paddle._page_result(data, 1, 144)
    assert page.metadata["ocr_issue"] == "table_sequence_anomaly"
    table = page.tables[0]
    assert table["rows"][-1] == ["", "Y"]
    assert table["sequence_anomalies"] == [
        {"row": 8, "column": 1, "observed": "", "sequence_value": 13}
    ]
    assert page.markdown_content == html
