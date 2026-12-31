import json
from pathlib import Path

from langparse import AutoParser, ParsedDocumentResult, ParsedPageResult
from langparse.engines.pdf.page_integrity import check_pdf_pages
from langparse.types import ParseDiagnostics


def test_summary_distinguishes_parts_and_unknown_coverage(tmp_path):
    source = tmp_path / "note.md"
    source.write_text("Hello")
    result = AutoParser.parse_result(source)
    result.diagnostics = ParseDiagnostics(status="partial", errors=["Chunking failed"])
    summary = result.summary()
    assert summary["page_count"] is None and summary["part_count"] == 1
    assert summary["coverage_ratio"] is summary["source_ref_validity_ratio"] is None
    assert summary["errors"] == ["Chunking failed"]
    assert summary["suggestions"]
    assert json.loads(json.dumps(summary)) == summary


def test_summary_reports_ocr_issues_with_json_page_keys_and_action():
    result = ParsedDocumentResult(
        "scan.pdf",
        "scan.pdf",
        "simple",
        pages=[ParsedPageResult(1, "", metadata={"ocr_issue": "unavailable"})],
        metadata={"ocr_issues": {2: "no_text"}},
        diagnostics=ParseDiagnostics(status="partial", warnings=["Incomplete OCR"]),
    )
    summary = result.summary()
    assert summary["ocr_issues"] == {"1": "unavailable", "2": "no_text"}
    assert summary["warnings"] == ["Incomplete OCR"]
    assert "pip install 'langparse[ocr]'" in " ".join(summary["suggestions"])
    assert summary["coverage_ratio"] is None


def test_summary_keeps_measured_zero_and_page_integrity_failure():
    result = ParsedDocumentResult("empty.pdf", "empty.pdf", "simple")
    check_pdf_pages(result, 2)
    summary = result.summary()
    assert summary["status"] == "failed"
    assert summary["page_count"] == summary["coverage_ratio"] == 0
    assert summary["source_ref_validity_ratio"] is None
    assert summary["errors"] and summary["suggestions"]


def test_summary_counts_cross_sheet_table_once():
    path = Path(__file__).parents[1] / "samples/workbook_quality/fixtures/continuation.xlsx"
    summary = AutoParser.parse_result(path).summary()
    assert summary["page_count"] is None
    assert summary["sheet_count"] == 2
    assert summary["table_count"] == summary["logical_table_count"] == 1
    assert summary["coverage_ratio"] == summary["source_ref_validity_ratio"] == 1
