"""Concise document diagnostics without rendering, opening files or running OCR."""

from __future__ import annotations

from pathlib import Path

from langparse.types import ParsedDocumentResult, StructuredData
from langparse.workbooks import WorkbookIR, iter_logical_tables


def _ocr_issues(result: ParsedDocumentResult) -> dict[str, str]:
    issues = {
        str(page.page_number): str(page.metadata["ocr_issue"])
        for page in result.pages
        if page.metadata.get("ocr_issue")
    }
    for number, reason in (result.metadata.get("ocr_issues") or {}).items():
        issues[str(number)] = str(reason)
    return issues


def summarize(result: ParsedDocumentResult) -> StructuredData:
    """Summarize the parsed output, distinguishing unmeasured ratios from zero."""
    diagnostics = result.diagnostics
    status = diagnostics.status if diagnostics else "success"
    warnings = list(diagnostics.warnings) if diagnostics else []
    errors = list(diagnostics.errors) if diagnostics else []
    unsupported = list(diagnostics.unsupported_features) if diagnostics else []
    suggestions: list[str] = []
    extension = Path(result.filename).suffix.lower()
    # The DOCX renderer retains a synthetic page marker for compatibility.
    paginated = result.paginated and result.engine != "docx"
    issues = _ocr_issues(result) if paginated else {}
    integrity = result.metadata.get("page_integrity") or {}
    if issues:
        if status == "success":
            status = "partial"
        if "unavailable" in issues.values():
            suggestions.append("Install OCR with pip install 'langparse[ocr]' and retry.")
        if any(reason != "unavailable" for reason in issues.values()):
            suggestions.append("Compare the pages listed in ocr_issues with the original PDF.")
    if integrity.get("status") == "failed":
        suggestions.append("Check the source PDF and retry with another PDF engine.")

    # The default 1.0 on ParseDiagnostics is also present after unrelated errors,
    # e.g. unsupported chunking. Only surface ratios backed by an actual check.
    coverage = validity = None
    logical_count = sheet_count = None
    if isinstance(result.structure, WorkbookIR):
        sheet_count = len(result.structure.sheets)
        logical_count = sum(1 for _ in iter_logical_tables(result))
        table_count = logical_count
        baseline = any("retained raw-grid fallback" in warning for warning in warnings)
        if diagnostics and result.structure.snapshot is not None and not baseline:
            coverage = diagnostics.coverage_ratio
            validity = diagnostics.source_ref_validity_ratio
        if (
            baseline
            or (coverage is not None and coverage < 1)
            or (validity is not None and validity < 1)
        ):
            suggestions.append("Check the affected ranges against the original workbook cells.")
    else:
        table_count = sum(len(page.tables) for page in result.pages)
        if extension == ".xls":
            sheet_count = result.metadata.get("sheet_count")
            suggestions.append("Save as .xlsx and parse again for cell facts and logical tables.")
        if diagnostics and integrity.get("expected_pages") is not None:
            coverage = diagnostics.coverage_ratio
    if status in {"partial", "failed"} and not suggestions:
        suggestions.append("Inspect diagnostics in the full JSON result before using the output.")

    return {
        "source": str(result.source),
        "filename": str(result.filename),
        "engine": result.engine,
        "status": status,
        "paginated": paginated,
        "page_count": len(result.pages) if paginated else None,
        "part_count": len(result.pages),
        "sheet_count": sheet_count,
        "table_count": table_count,
        "logical_table_count": logical_count,
        "image_count": sum(len(page.images) for page in result.pages),
        "chunk_count": len(result.chunks),
        "markdown_chars": len(result.markdown_content),
        "coverage_ratio": coverage,
        "source_ref_validity_ratio": validity,
        "ocr_issues": issues,
        "warnings": warnings,
        "errors": errors,
        "unsupported_features": unsupported,
        "suggestions": suggestions,
    }
