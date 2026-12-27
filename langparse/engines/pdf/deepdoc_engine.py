import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from langparse.core.engine import PageResult
from langparse.engines.pdf.page_integrity import check_pdf_pages, source_page_count
from langparse.engines.pdf.simple import BasePDFEngine, SimplePDFEngine
from langparse.logging import get_logger
from langparse.progress import ProgressCallback, ProgressReporter
from langparse.types import ParsedDocumentResult, ParseDiagnostics, ParsedPageResult

logger = get_logger(__name__)


def _overlaps_neighbor(text: str, neighbor: str) -> bool:
    """Reject likely copies of text folded into a neighboring page by the model."""

    def compact(value):
        return "".join(c for c in value.casefold() if c.isalnum())

    candidate, existing = compact(text), compact(neighbor)
    if not candidate:
        return True
    if candidate in existing:
        return True
    # Distinct 4-grams tolerate OCR substitutions without matching a shared
    # running header alone. Short texts require an exact match above.
    grams = {candidate[i : i + 4] for i in range(len(candidate) - 3)}
    if len(grams) < 32:
        return False
    other = {existing[i : i + 4] for i in range(len(existing) - 3)}
    return len(grams & other) > len(grams) / 2


class _PageBoundedTables:
    """Keep DeepDoc's table geometry local to each source page.

    The upstream distance heuristic can concatenate adjacent tables while
    emitting only the first page's position. The result model needs each
    physical table fragment to retain its own page number.
    """

    def _y_dis(self, a, b):
        if (
            a.get("layout_type") == b.get("layout_type") == "table"
            and a["page_number"] != b["page_number"]
        ):
            return float("inf")
        return super()._y_dis(a, b)


class DeepDocEngine(BasePDFEngine):
    """
    Adapter for the ported DeepDoc (RAGFlow) OCR + layout + table-structure
    pipeline. CPU-only ONNX inference, no separate runtime service --
    unlike MinerU, it runs in-process (see langparse/engines/pdf/deepdoc/).
    """

    def __init__(
        self,
        device: str = "cpu",
        model_dir: str | None = None,
        download_dir: str | None = None,
        model_policy: str = "download_if_missing",
        parser: Any = None,
        **kwargs: Any,
    ):
        if device != "cpu":
            raise ValueError(
                f"DeepDocEngine only supports device='cpu' in this version, got: {device!r}"
            )
        self.device = device
        self.model_dir = model_dir
        self.download_dir = download_dir
        self.model_policy = model_policy
        self._parser = parser
        self._fallback = SimplePDFEngine(enable_ocr=kwargs.get("enable_ocr", True))
        # Batch runs share one engine (and thus one RAGFlowPdfParser) across
        # worker threads. RAGFlowPdfParser is deeply per-parse stateful --
        # __images__ resets self.boxes/self.page_images/etc. at the top of
        # every call, and the downstream chain mutates self.boxes in place --
        # so two threads parsing concurrently would corrupt each other's
        # state. The lock also prevents two threads from racing to build (and
        # load ~100MB of models for) separate parsers. Same precedent as
        # SimplePDFEngine._ocr_lock: correctness over throughput on an
        # already-slow path.
        self._parser_lock = threading.Lock()

    def _build_parser(self):
        try:
            from langparse.engines.pdf.deepdoc.model_loader import ensure_deepdoc_models
            from langparse.engines.pdf.deepdoc.pdf_parser import RAGFlowPdfParser
        except ImportError as exc:
            raise ImportError(
                'DeepDoc engine needs extra dependencies. Install them with `pip install "langparse[deepdoc]"`.'
            ) from exc

        resolved_model_dir = ensure_deepdoc_models(
            model_dir=self.model_dir,
            download_dir=self.download_dir,
            model_policy=self.model_policy,
        )

        class PageParser(_PageBoundedTables, RAGFlowPdfParser):
            pass

        return PageParser(model_dir=resolved_model_dir)

    def _classify_ocr_pages(self, file_path: Path) -> dict[int, bool]:
        """Per-page {page_number: bool} saying whether a page's text should be
        credited to OCR, using the same needs_ocr() heuristic simple/ocr.py
        already uses -- independent of deepdoc's own (unconditional) internal
        OCR pass, so the two engines report comparable metadata for comparable
        input. 1-indexed to match render_pages()'s page_number convention;
        pdfplumber.pages itself is 0-indexed.

        This runs after the real (and potentially minutes-long) deepdoc parse
        has already completed, purely to annotate advisory metadata. Any
        failure here (missing pdfplumber, malformed/encrypted/oddly-structured
        PDF, etc.) is logged and swallowed rather than raised, so it can never
        discard an otherwise-successful parse. An empty dict is already the
        documented contract: render_pages() defaults every absent page to
        ocr_applied=False / ocr_text_chars=0.
        """
        try:
            try:
                import pdfplumber
            except ImportError as exc:
                raise ImportError(
                    'DeepDoc engine needs extra dependencies. Install them with `pip install "langparse[deepdoc]"`.'
                ) from exc
            from langparse.engines.pdf.ocr import needs_ocr

            with pdfplumber.open(file_path) as pdf:
                return {
                    page_number: needs_ocr(page)
                    for page_number, page in enumerate(pdf.pages, start=1)
                }
        except Exception as exc:
            logger.warning("Skipping OCR-applied classification for %s: %s", file_path, exc)
            return {}

    def _recover_missing_pages(self, file_path, pages, ocr_pages):
        # Do not normalize duplicate or out-of-order results. They must reach
        # the integrity check unchanged, even if other pages are missing.
        if any(a.page_number >= b.page_number for a, b in zip(pages, pages[1:], strict=False)):
            return {}
        existing = {p.page_number: p for p in pages}
        missing = sorted(ocr_pages.keys() - existing.keys())
        if not missing:
            return {}
        recovery = {}
        try:
            import pdfplumber

            with pdfplumber.open(file_path) as pdf:
                for number in missing:
                    scanned = ocr_pages[number]
                    method = "simple_ocr" if scanned else "simple_text"
                    try:
                        page = pdf.pages[number - 1]
                        if scanned:
                            text = (
                                self._fallback._run_ocr(page) if self._fallback.enable_ocr else ""
                            )
                        else:
                            text = page.extract_text() or ""
                    except Exception as exc:
                        recovery[number] = {"status": "failed", "reason": type(exc).__name__}
                        continue
                    text = text.strip()
                    if not text:
                        recovery[number] = {"status": "failed", "reason": "no_text"}
                        continue
                    if any(
                        n in existing and _overlaps_neighbor(text, existing[n].plain_text)
                        for n in (number - 1, number + 1)
                    ):
                        recovery[number] = {"status": "failed", "reason": "possible_duplicate"}
                        continue
                    recovery[number] = {"status": "recovered", "method": method}
                    pages.append(
                        ParsedPageResult(
                            page_number=number,
                            markdown_content=text,
                            plain_text=text,
                            metadata={
                                "engine_name": "simple",
                                "fallback_reason": "deepdoc_missing_page",
                                "ocr_applied": scanned,
                                "ocr_text_chars": len(text) if scanned else 0,
                            },
                        )
                    )
        except Exception as exc:
            logger.warning("DeepDoc page recovery unavailable for %s: %s", file_path, exc)
        pages.sort(key=lambda page: page.page_number)
        return recovery

    def _read_grid(self, file_path, number):
        if not self._fallback.enable_ocr:
            return "", [], "ocr_disabled"
        import pdfplumber

        with pdfplumber.open(file_path, pages=[number]) as pdf:
            page = pdf.pages[0]
            if page.page_number != number:
                return "", [], "page_mismatch"
            plain, grids, _, issue = self._fallback._recognize_page(page, detect_tables=True)
            return plain, grids, issue

    def process_document(
        self,
        file_path: Path,
        *,
        progress_callback: ProgressCallback | None = None,
        **kwargs: Any,
    ) -> ParsedDocumentResult:
        reporter = ProgressReporter(str(file_path), progress_callback)
        reporter.emit("preparing", message="Preparing DeepDoc parser")
        try:
            from langparse.engines.pdf.deepdoc.rendering import render_pages
        except ImportError as exc:
            raise ImportError(
                'DeepDoc engine needs extra dependencies. Install them with `pip install "langparse[deepdoc]"`.'
            ) from exc

        with self._parser_lock:
            if self._parser is None:
                self._parser = self._build_parser()
            if progress_callback is None:
                boxes = self._parser.parse_into_bboxes(str(file_path))
            else:
                last_percent = 0.0

                def on_progress(progress, message=""):
                    nonlocal last_percent
                    last_percent = max(last_percent, min(100.0, max(0.0, progress * 100)))
                    reporter.emit("parsing", percent=last_percent, message=message)

                boxes = self._parser.parse_into_bboxes(str(file_path), callback=on_progress)

        reporter.emit("rendering")
        from langparse.engines.pdf.deepdoc_rows import review_rows

        ocr_pages = self._classify_ocr_pages(file_path)
        boxes, reviews = review_rows(boxes, ocr_pages, lambda n: self._read_grid(file_path, n))
        pages = render_pages(boxes, ocr_pages=ocr_pages)
        for page in pages:
            if page.page_number in reviews:
                page.metadata["table_row_checks"] = reviews[page.page_number]
        recovery = self._recover_missing_pages(file_path, pages, ocr_pages)
        parsed = ParsedDocumentResult(
            source=str(file_path),
            filename=Path(file_path).name,
            engine="deepdoc",
            pages=pages,
            markdown_content="\n\n".join(page.markdown_content for page in pages),
            metadata={
                "device": self.device,
                "model_dir": self.model_dir,
                "ocr_applied": any(page.metadata["ocr_applied"] for page in pages),
                "ocr_text_chars": sum(page.metadata["ocr_text_chars"] for page in pages),
            },
        )

        if recovery:
            parsed.metadata["page_recovery"] = recovery
            recovered = [n for n, result in recovery.items() if result["status"] == "recovered"]
            if recovered:
                parsed.diagnostics = ParseDiagnostics(
                    status="partial",
                    warnings=[
                        f"DeepDoc returned no blocks on pages {recovered}. "
                        "Recovered text only, without layout or table structure."
                    ],
                )
        for number, checks in reviews.items():
            if any(
                check["status"] == "unresolved" or "conflicting_value" in check for check in checks
            ):
                parsed.diagnostics = parsed.diagnostics or ParseDiagnostics(status="partial")
                parsed.diagnostics.warnings.append(
                    f"Page {number}: ambiguous numbered rows, see table_row_checks."
                )
        # OCR classification enumerates every source page, including pages for
        # which DeepDoc returned no box. Keep the original page identifiers.
        check_pdf_pages(parsed, len(ocr_pages) if ocr_pages else source_page_count(file_path))
        return parsed

    def process(
        self, file_path: Path, *, progress_callback: ProgressCallback | None = None, **kwargs
    ) -> Iterator[PageResult]:
        if progress_callback is not None:
            kwargs["progress_callback"] = progress_callback
        parsed = self.process_document(file_path, **kwargs)
        for page in parsed.pages:
            yield PageResult(
                page_number=page.page_number,
                markdown_content=page.markdown_content,
                plain_text=page.plain_text,
                elements=page.elements,
                tables=page.tables,
                images=page.images,
                metadata=page.metadata,
            )
