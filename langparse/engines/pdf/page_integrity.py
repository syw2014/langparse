"""Check PDF page boundaries without fabricating pages or renumbering content."""

from collections import Counter
from itertools import islice
from pathlib import Path

from langparse.types import ParsedDocumentResult, ParseDiagnostics


def source_page_count(path: Path) -> int | None:
    # Remote MinerU and custom engines can run without the optional PDF extra.
    try:
        import pdfplumber

        with pdfplumber.open(path) as pdf:
            return len(pdf.pages)
    except Exception:
        # An unavailable second reader must not discard an engine's output.
        return None


def check_pdf_pages(parsed: ParsedDocumentResult, expected_pages: int | None) -> None:
    # Custom engines may supply only a document-level result. Without a
    # readable source or any page boundaries, coverage cannot be measured.
    if not parsed.paginated or (expected_pages is None and not parsed.pages):
        return
    numbers = [page.page_number for page in parsed.pages]
    counts = Counter(numbers)
    duplicates = sorted(number for number, count in counts.items() if count > 1)
    out_of_order = any(a > b for a, b in zip(numbers, numbers[1:], strict=False))
    # Without a source count we can still detect gaps, but not missing trailing pages.
    upper = expected_pages if expected_pages is not None else max([0, *numbers])
    unexpected = sorted(number for number in counts if not 1 <= number <= upper)
    covered = len(counts) - len(unexpected)
    missing_count = upper - covered
    if numbers and not (missing_count or unexpected or duplicates or out_of_order):
        return

    # A remote engine can return an arbitrarily large index. Bound the preview.
    missing = list(islice((i for i in range(1, upper + 1) if i not in counts), 100))
    parsed.metadata["page_integrity"] = {
        "status": "failed",
        "expected_pages": expected_pages,
        "missing_pages": missing,
        "missing_count": missing_count,
        "duplicate_pages": duplicates,
        "unexpected_pages": unexpected,
        "out_of_order": out_of_order,
    }
    diagnostics = parsed.diagnostics or ParseDiagnostics()
    parsed.diagnostics = diagnostics
    if diagnostics.status != "failed":
        diagnostics.status = "partial" if covered else "failed"
    diagnostics.coverage_ratio = min(diagnostics.coverage_ratio, covered / upper if upper else 0)
    diagnostics.reconstruction_passed = False
    diagnostics.errors.append(
        f"PDF page coverage mismatch: expected={expected_pages}, received={len(numbers)}, "
        f"missing={missing} ({missing_count} total), duplicate={duplicates}, "
        f"unexpected={unexpected}, out_of_order={out_of_order}."
    )


def require_complete_pages(parsed: ParsedDocumentResult) -> None:
    """Keep incomplete documents available via parse_result, out of successful exports."""
    integrity = parsed.metadata.get("page_integrity")
    if isinstance(integrity, dict) and integrity.get("status") == "failed":
        errors = parsed.diagnostics.errors if parsed.diagnostics else []
        raise ValueError("; ".join(errors) or "PDF page coverage mismatch")
