import logging
import sys
import threading
import time
import types
from concurrent.futures import ThreadPoolExecutor

import pytest

from langparse.engines.pdf.deepdoc_engine import DeepDocEngine
from langparse.types import ParsedDocumentResult


class _FakePdfplumberPage:
    def __init__(self, text="plenty of native text " * 50, images=()):
        self._text = text
        self.images = list(images)
        self.width = 595
        self.height = 842

    def extract_text(self):
        return self._text


class _FakePdf:
    def __init__(self, pages):
        self.pages = pages

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _patch_pdfplumber(monkeypatch, pages):
    module = types.ModuleType("pdfplumber")
    module.open = lambda path: _FakePdf(pages)
    monkeypatch.setitem(sys.modules, "pdfplumber", module)


@pytest.fixture(autouse=True)
def _default_pdfplumber(monkeypatch):
    """process_document() now classifies each page via pdfplumber
    (DeepDocEngine._classify_ocr_pages). Default every test in this file to
    pages with plenty of native text and no images (needs_ocr() -> False), so
    tests that don't care about OCR classification aren't broken by the
    placeholder `%PDF-1.4` bytes they write as a fake PDF file. Tests that do
    care call _patch_pdfplumber again themselves to override this."""
    _patch_pdfplumber(monkeypatch, [_FakePdfplumberPage()])


class _FakeParser:
    def __init__(self, boxes):
        self._boxes = boxes
        self.calls = []

    def parse_into_bboxes(self, fnm, **kwargs):
        self.calls.append(fnm)
        return self._boxes


class _ConcurrencyTrackingParser:
    """Records whether parse_into_bboxes was ever entered by two threads at once.

    RAGFlowPdfParser is per-parse stateful (see DeepDocEngine._parser_lock's
    docstring), so concurrent calls must never overlap. This fake sleeps
    between "starting" and "returning" to widen the race window, and uses an
    instance-level counter that must never exceed 1 if DeepDocEngine's lock
    is doing its job.
    """

    def __init__(self, boxes):
        self._boxes = boxes
        self._active = 0
        self._lock = threading.Lock()
        self.max_concurrent_calls = 0

    def parse_into_bboxes(self, fnm, **kwargs):
        with self._lock:
            self._active += 1
            self.max_concurrent_calls = max(self.max_concurrent_calls, self._active)
        # Sleep *outside* the bookkeeping lock, and after recording entry, so
        # a second thread that (incorrectly) entered concurrently has a wide
        # window to be observed above before either thread returns.
        time.sleep(0.05)
        with self._lock:
            self._active -= 1
        return self._boxes


def test_rejects_non_cpu_device():
    with pytest.raises(ValueError, match="cpu"):
        DeepDocEngine(device="cuda")


def test_process_document_returns_normalized_result(tmp_path):
    pdf_path = tmp_path / "sample.pdf"
    pdf_path.write_bytes(b"%PDF-1.4")
    fake_parser = _FakeParser(
        [
            {
                "page_number": 1,
                "layout_type": "title",
                "text": "Title",
                "x0": 0,
                "x1": 1,
                "top": 0,
                "bottom": 1,
            }
        ]
    )
    engine = DeepDocEngine(parser=fake_parser)

    parsed = engine.process_document(pdf_path)

    assert isinstance(parsed, ParsedDocumentResult)
    assert parsed.engine == "deepdoc"
    assert parsed.filename == "sample.pdf"
    assert parsed.pages[0].markdown_content == "# Title"
    assert fake_parser.calls == [str(pdf_path)]
    # The default _default_pdfplumber fixture classifies this page as
    # born-digital (plenty of native text, no images), so it must NOT be
    # credited to OCR -- deepdoc no longer hardcodes ocr_applied=True.
    assert parsed.metadata["ocr_applied"] is False
    assert parsed.metadata["ocr_text_chars"] == 0


def test_process_document_reports_ocr_applied_for_a_scanned_looking_page(tmp_path, monkeypatch):
    pdf_path = tmp_path / "sample.pdf"
    pdf_path.write_bytes(b"%PDF-1.4")
    _patch_pdfplumber(
        monkeypatch,
        [_FakePdfplumberPage(text="", images=[{"x0": 0, "x1": 595, "top": 0, "bottom": 842}])],
    )
    fake_parser = _FakeParser(
        [
            {
                "page_number": 1,
                "layout_type": "text",
                "text": "recovered text",
                "x0": 0,
                "x1": 1,
                "top": 0,
                "bottom": 1,
            }
        ]
    )
    engine = DeepDocEngine(parser=fake_parser)

    parsed = engine.process_document(pdf_path)

    assert parsed.metadata["ocr_applied"] is True
    assert parsed.metadata["ocr_text_chars"] == len("recovered text")


def test_process_document_rolls_up_ocr_metadata_across_mixed_pages(tmp_path, monkeypatch):
    pdf_path = tmp_path / "sample.pdf"
    pdf_path.write_bytes(b"%PDF-1.4")
    _patch_pdfplumber(
        monkeypatch,
        [
            _FakePdfplumberPage(),  # page 1: born-digital
            _FakePdfplumberPage(
                text="", images=[{"x0": 0, "x1": 595, "top": 0, "bottom": 842}]
            ),  # page 2: scanned
        ],
    )
    fake_parser = _FakeParser(
        [
            {
                "page_number": 1,
                "layout_type": "text",
                "text": "native page",
                "x0": 0,
                "x1": 1,
                "top": 0,
                "bottom": 1,
            },
            {
                "page_number": 2,
                "layout_type": "text",
                "text": "scanned page",
                "x0": 0,
                "x1": 1,
                "top": 0,
                "bottom": 1,
            },
        ]
    )
    engine = DeepDocEngine(parser=fake_parser)

    parsed = engine.process_document(pdf_path)

    # any() across pages: True because page 2 is scanned, even though page 1 isn't.
    assert parsed.metadata["ocr_applied"] is True
    # sum() across pages: only page 2's chars count, matching mineru.py's rollup.
    assert parsed.metadata["ocr_text_chars"] == len("scanned page")


def test_process_document_survives_ocr_classification_failure(tmp_path, monkeypatch, caplog):
    """Finding 1 regression: _classify_ocr_pages runs *after*
    parse_into_bboxes() has already spent time on the real parse, purely to
    annotate advisory ocr_applied/ocr_text_chars metadata. A pdfplumber
    failure here (malformed/encrypted/oddly-structured PDF, PDFSyntaxError,
    etc.) must never propagate and discard an otherwise-successful parse --
    it should be logged and treated as "classify nothing" (empty dict),
    which is exactly render_pages()'s documented default of False/0 for a
    page absent from the map.
    """
    pdf_path = tmp_path / "sample.pdf"
    pdf_path.write_bytes(b"%PDF-1.4")

    def _raise_open(path):
        raise Exception("boom: malformed or encrypted PDF")

    module = types.ModuleType("pdfplumber")
    module.open = _raise_open
    monkeypatch.setitem(sys.modules, "pdfplumber", module)

    fake_parser = _FakeParser(
        [
            {
                "page_number": 1,
                "layout_type": "text",
                "text": "recovered text",
                "x0": 0,
                "x1": 1,
                "top": 0,
                "bottom": 1,
            }
        ]
    )
    engine = DeepDocEngine(parser=fake_parser)

    with caplog.at_level(logging.WARNING, logger="langparse"):
        parsed = engine.process_document(pdf_path)

    assert isinstance(parsed, ParsedDocumentResult)
    assert parsed.pages[0].markdown_content == "recovered text"
    assert parsed.metadata["ocr_applied"] is False
    assert parsed.metadata["ocr_text_chars"] == 0
    assert "boom: malformed or encrypted PDF" in caplog.text


def test_process_document_joins_page_markdown(tmp_path, monkeypatch):
    _patch_pdfplumber(monkeypatch, [_FakePdfplumberPage(), _FakePdfplumberPage()])
    pdf_path = tmp_path / "sample.pdf"
    pdf_path.write_bytes(b"%PDF-1.4")
    fake_parser = _FakeParser(
        [
            {
                "page_number": 1,
                "layout_type": "text",
                "text": "one",
                "x0": 0,
                "x1": 1,
                "top": 0,
                "bottom": 1,
            },
            {
                "page_number": 2,
                "layout_type": "text",
                "text": "two",
                "x0": 0,
                "x1": 1,
                "top": 0,
                "bottom": 1,
            },
        ]
    )
    engine = DeepDocEngine(parser=fake_parser)

    parsed = engine.process_document(pdf_path)

    assert parsed.markdown_content == "one\n\ntwo"
    assert len(parsed.pages) == 2


def test_process_yields_page_results(tmp_path):
    pdf_path = tmp_path / "sample.pdf"
    pdf_path.write_bytes(b"%PDF-1.4")
    fake_parser = _FakeParser(
        [
            {
                "page_number": 1,
                "layout_type": "text",
                "text": "hi",
                "x0": 0,
                "x1": 1,
                "top": 0,
                "bottom": 1,
            }
        ]
    )
    engine = DeepDocEngine(parser=fake_parser)

    pages = list(engine.process(pdf_path))

    assert len(pages) == 1
    assert pages[0].markdown_content == "hi"


def test_missing_deepdoc_extra_raises_actionable_import_error(tmp_path, monkeypatch):
    pdf_path = tmp_path / "sample.pdf"
    pdf_path.write_bytes(b"%PDF-1.4")
    engine = DeepDocEngine()

    def fake_import(name, *args, **kwargs):
        if name.startswith("langparse.engines.pdf.deepdoc"):
            raise ImportError("no module named onnxruntime")
        return real_import(name, *args, **kwargs)

    import builtins

    real_import = builtins.__import__
    monkeypatch.setattr(builtins, "__import__", fake_import)

    with pytest.raises(ImportError, match="langparse\\[deepdoc\\]"):
        engine.process_document(pdf_path)


def test_concurrent_process_document_calls_do_not_overlap(tmp_path):
    """Regression test: batch_service.py builds ONE DeepDocEngine and runs a
    ThreadPoolExecutor over it. RAGFlowPdfParser is stateful across its whole
    call (not just at construction), so DeepDocEngine._parser_lock must be
    held around the entire parse_into_bboxes call, not just the lazy build.
    """
    pdf_path_a = tmp_path / "a.pdf"
    pdf_path_b = tmp_path / "b.pdf"
    pdf_path_a.write_bytes(b"%PDF-1.4")
    pdf_path_b.write_bytes(b"%PDF-1.4")
    box = {
        "page_number": 1,
        "layout_type": "text",
        "text": "hi",
        "x0": 0,
        "x1": 1,
        "top": 0,
        "bottom": 1,
    }
    fake_parser = _ConcurrencyTrackingParser([box])
    engine = DeepDocEngine(parser=fake_parser)

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(engine.process_document, pdf_path_a),
            executor.submit(engine.process_document, pdf_path_b),
        ]
        for future in futures:
            future.result()

    assert fake_parser.max_concurrent_calls == 1


def test_missing_deepdoc_pages_keep_original_numbers_and_report_gaps(tmp_path, monkeypatch):
    _patch_pdfplumber(monkeypatch, [_FakePdfplumberPage(text="") for _ in range(4)])
    boxes = [
        {"page_number": number, "text": text, "x0": 0, "x1": 1, "top": 0, "bottom": 1}
        for number, text in [(1, "one"), (1, "more"), (3, "three")]
    ]
    parsed = DeepDocEngine(parser=_FakeParser(boxes)).process_document(tmp_path / "sample.pdf")

    assert [page.page_number for page in parsed.pages] == [1, 3]
    assert parsed.pages[0].plain_text == "one\nmore"
    assert parsed.diagnostics.status == "partial"
    assert parsed.diagnostics.coverage_ratio == 0.5
    assert not parsed.diagnostics.reconstruction_passed
    assert parsed.metadata["page_integrity"]["missing_pages"] == [2, 4]
    assert parsed.metadata["page_integrity"]["duplicate_pages"] == []


def test_deepdoc_recovers_only_missing_pages_with_source_text_or_ocr(monkeypatch, tmp_path):
    scan = _FakePdfplumberPage(
        text="watermark", images=[{"x0": 0, "x1": 595, "top": 0, "bottom": 842}]
    )
    _patch_pdfplumber(
        monkeypatch,
        [
            _FakePdfplumberPage(text="keep original"),
            _FakePdfplumberPage(text="native"),
            scan,
        ],
    )
    engine = DeepDocEngine(parser=_FakeParser([{"page_number": 1, "text": "original"}]))
    calls = []

    def read_scan(page):
        calls.append(page)
        return "scanned"

    monkeypatch.setattr(engine._fallback, "_run_ocr", read_scan)
    result = engine.process_document(tmp_path / "sample.pdf")
    assert calls == [scan]
    assert result.markdown_content == "original\n\nnative\n\nscanned"
    assert [p.page_number for p in result.pages] == [1, 2, 3]
    assert result.metadata["ocr_text_chars"] == len("scanned")
    assert result.metadata["page_recovery"][2]["method"] == "simple_text"
    assert result.metadata["page_recovery"][3]["method"] == "simple_ocr"
    assert result.diagnostics.status == "partial"
    assert result.diagnostics.warnings and not result.diagnostics.errors
    assert "page_integrity" not in result.metadata


def test_deepdoc_rejects_text_already_merged_and_scan_without_ocr(monkeypatch, tmp_path):
    _patch_pdfplumber(
        monkeypatch,
        [
            _FakePdfplumberPage(),
            _FakePdfplumberPage(text="continued table"),
            _FakePdfplumberPage(
                text="watermark", images=[{"x0": 0, "x1": 595, "top": 0, "bottom": 842}]
            ),
        ],
    )
    engine = DeepDocEngine(
        parser=_FakeParser([{"page_number": 1, "text": "title\ncontinued table"}]), enable_ocr=False
    )
    result = engine.process_document(tmp_path / "sample.pdf")
    assert result.metadata["page_integrity"]["missing_pages"] == [2, 3]
    assert result.metadata["page_recovery"][2]["reason"] == "possible_duplicate"
    assert result.markdown_content == "title\ncontinued table"


def test_page_boundaries_prevent_only_cross_page_table_merges():
    from langparse.engines.pdf.deepdoc_engine import _PageBoundedTables

    class Geometry:
        def _y_dis(self, a, b):
            return b["top"] - a["top"]

    class Parser(_PageBoundedTables, Geometry):
        pass

    first = {"page_number": 1, "layout_type": "table", "top": 3}
    second = {"page_number": 2, "layout_type": "table", "top": 8}
    parser = Parser()
    assert parser._y_dis(first, second) == float("inf")
    assert parser._y_dis(first, dict(second, page_number=1)) == 5
    assert parser._y_dis(first, dict(second, layout_type="text")) == 5


def test_recovery_does_not_hide_out_of_order_pages(monkeypatch, tmp_path):
    from langparse.engines.pdf.deepdoc import rendering
    from langparse.types import ParsedPageResult

    _patch_pdfplumber(monkeypatch, [_FakePdfplumberPage() for _ in range(3)])
    pages = [ParsedPageResult(n, str(n)) for n in (3, 1)]
    monkeypatch.setattr(rendering, "render_pages", lambda *args, **kwargs: pages)
    for p in pages:
        p.metadata.update(ocr_applied=False, ocr_text_chars=0)
    result = DeepDocEngine(parser=_FakeParser([])).process_document(tmp_path / "sample.pdf")
    assert [p.page_number for p in result.pages] == [3, 1]
    assert result.metadata["page_integrity"]["out_of_order"]
    assert result.metadata["page_integrity"]["missing_pages"] == [2]
