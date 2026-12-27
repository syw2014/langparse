"""A scanned PDF must not look like a successful parse.

The sample corpus shows both shapes: a page with no text layer at all, and the
more dangerous one where a watermark leaves a little garbled text so the parse
reports success while the actual content -- an image -- is never read.
"""

from pathlib import Path

from langparse.engines.pdf.ocr import needs_ocr, ocr_page_text


def full_page_image(width=595, height=842):
    return {"x0": 0, "x1": width, "top": 0, "bottom": height}


def small_image():
    return {"x0": 10, "x1": 110, "top": 10, "bottom": 110}


class FakePage:
    def __init__(self, text="", images=(), width=595, height=842):
        self._text = text
        self.images = list(images)
        self.width = width
        self.height = height

    def extract_text(self):
        return self._text

    def extract_tables(self):
        return []

    def to_image(self, resolution=150):
        raise AssertionError("rasterisation should only happen when OCR runs")


def test_page_with_plenty_of_text_does_not_need_ocr():
    page = FakePage(text="word " * 400, images=[full_page_image()])

    assert needs_ocr(page) is False


def test_page_with_no_text_layer_needs_ocr():
    page = FakePage(text="", images=[full_page_image()])

    assert needs_ocr(page) is True


def test_watermark_only_page_needs_ocr():
    """Measured from data/domain/scan.pdf: 145 characters of rotated watermark
    over a full-page image. Text length alone does not distinguish this from a
    sparse but genuine text page -- the full-page image is what gives it away."""
    page = FakePage(text="x" * 145, images=[full_page_image()])

    assert needs_ocr(page) is True


def test_short_text_page_without_images_does_not_need_ocr():
    """A genuinely short text page has nothing for OCR to recover."""
    page = FakePage(text="Short.", images=[])

    assert needs_ocr(page) is False


def test_sparse_text_beside_a_small_figure_does_not_need_ocr():
    """A figure occupying a corner is not a scan; its page text is the real content."""
    page = FakePage(text="A caption and a little prose.", images=[small_image()])

    assert needs_ocr(page) is False


def test_ocr_page_text_joins_recognised_lines():
    class FakeRecogniser:
        def __call__(self, image):
            return [
                [[[0, 0], [1, 0], [1, 1], [0, 1]], "first line", 0.99],
                [[[0, 2], [1, 2], [1, 3], [0, 3]], "second line", 0.98],
            ], 0.1

    class RasterisablePage(FakePage):
        def to_image(self, resolution=150):
            class Wrapper:
                original = object()

            return Wrapper()

    text = ocr_page_text(RasterisablePage(), FakeRecogniser())

    assert text == "first line\nsecond line"


def test_ocr_page_text_is_empty_when_nothing_is_recognised():
    class RasterisablePage(FakePage):
        def to_image(self, resolution=150):
            class Wrapper:
                original = object()

            return Wrapper()

    assert ocr_page_text(RasterisablePage(), lambda image: (None, 0.0)) == ""


class FakePdf:
    def __init__(self, pages):
        self.pages = pages

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _patch_pdfplumber(monkeypatch, pages):
    import sys
    import types

    module = types.ModuleType("pdfplumber")
    module.open = lambda path: FakePdf(pages)
    monkeypatch.setitem(sys.modules, "pdfplumber", module)


class ScannedPage(FakePage):
    def to_image(self, resolution=150):
        class Wrapper:
            original = object()

        return Wrapper()


def _recogniser(text):
    def call(image):
        return [[None, text, 0.99]], 0.1

    return call


def test_simple_engine_falls_back_to_ocr_on_a_scanned_page(monkeypatch):
    from langparse.engines.pdf.simple import SimplePDFEngine

    _patch_pdfplumber(monkeypatch, [ScannedPage(text="", images=[full_page_image()])])
    engine = SimplePDFEngine(enable_ocr=True, recogniser=_recogniser("recovered text"))

    pages = list(engine.process(Path("scan.pdf")))

    assert pages[0].plain_text == "recovered text"
    assert pages[0].metadata["ocr_applied"] is True


def test_simple_engine_leaves_text_pages_alone(monkeypatch):
    from langparse.engines.pdf.simple import SimplePDFEngine

    _patch_pdfplumber(monkeypatch, [ScannedPage(text="real " * 400, images=[full_page_image()])])
    engine = SimplePDFEngine(enable_ocr=True, recogniser=_recogniser("should not appear"))

    pages = list(engine.process(Path("doc.pdf")))

    assert "should not appear" not in pages[0].plain_text
    assert pages[0].metadata["ocr_applied"] is False


def test_ocr_is_opt_out(monkeypatch):
    from langparse.engines.pdf.simple import SimplePDFEngine

    _patch_pdfplumber(monkeypatch, [ScannedPage(text="", images=[full_page_image()])])
    engine = SimplePDFEngine(enable_ocr=False, recogniser=_recogniser("recovered"))

    pages = list(engine.process(Path("scan.pdf")))

    assert pages[0].plain_text == ""
    assert pages[0].metadata["ocr_applied"] is False


def test_document_metadata_reports_ocr_so_metrics_can_see_it(monkeypatch):
    from langparse.engines.pdf.simple import SimplePDFEngine
    from langparse.metrics import collect_parse_metrics
    from langparse.services.parse_service import ParseService

    _patch_pdfplumber(monkeypatch, [ScannedPage(text="", images=[full_page_image()])])
    engine = SimplePDFEngine(enable_ocr=True, recogniser=_recogniser("recovered text"))

    monkeypatch.setattr(Path, "exists", lambda self: True)
    parsed = ParseService().parse_result("scan.pdf", engine_name="simple", engine=engine)
    metrics = collect_parse_metrics(parsed, 1.0)

    assert metrics.ocr_applied is True
    assert metrics.ocr_text_chars == len("recovered text")


def test_recogniser_is_built_once_under_concurrent_pages(monkeypatch):
    """Batch runs share one engine across threads; model loading costs ~40s."""
    import threading
    import time

    from langparse.engines.pdf import simple as simple_module
    from langparse.engines.pdf.simple import SimplePDFEngine

    builds = []

    def slow_load():
        builds.append(1)
        time.sleep(0.05)
        return lambda image: ([], 0)

    monkeypatch.setattr(simple_module, "load_recogniser", slow_load, raising=False)

    engine = SimplePDFEngine(enable_ocr=True)
    threads = [threading.Thread(target=engine._resolve_recogniser) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(builds) == 1


def test_concurrent_recognition_is_serialised(monkeypatch):
    """rapidocr documents no thread-safety guarantee, so calls must not overlap."""
    import threading
    import time

    overlaps = []
    active = []

    def recogniser(image):
        active.append(1)
        if len(active) > 1:
            overlaps.append(1)
        # sleep releases the GIL, so unsynchronised threads reliably overlap here.
        time.sleep(0.05)
        active.pop()
        return [[None, "text", 0.9]], 0.1

    from langparse.engines.pdf.simple import SimplePDFEngine

    engine = SimplePDFEngine(enable_ocr=True, recogniser=recogniser)
    page = ScannedPage(text="", images=[full_page_image()])

    threads = [threading.Thread(target=engine._run_ocr, args=(page,)) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert overlaps == []


class _FakeDeepDocParser:
    def __init__(self, text):
        self._text = text

    def parse_into_bboxes(self, fnm, **kwargs):
        return [
            {
                "page_number": 1,
                "layout_type": "text",
                "text": self._text,
                "x0": 0,
                "x1": 1,
                "top": 0,
                "bottom": 1,
            }
        ]


def test_simple_and_deepdoc_agree_on_ocr_applied_for_a_scanned_page(monkeypatch):
    from langparse.engines.pdf.deepdoc_engine import DeepDocEngine
    from langparse.engines.pdf.simple import SimplePDFEngine

    scanned_page = ScannedPage(text="", images=[full_page_image()])

    _patch_pdfplumber(monkeypatch, [scanned_page])
    simple_engine = SimplePDFEngine(enable_ocr=True, recogniser=_recogniser("recovered text"))
    simple_pages = list(simple_engine.process(Path("scan.pdf")))

    _patch_pdfplumber(monkeypatch, [scanned_page])
    deepdoc_engine = DeepDocEngine(parser=_FakeDeepDocParser("recovered text"))
    deepdoc_pages = list(deepdoc_engine.process(Path("scan.pdf")))

    assert simple_pages[0].metadata["ocr_applied"] is True
    assert deepdoc_pages[0].metadata["ocr_applied"] is True


def test_simple_and_deepdoc_agree_on_ocr_applied_for_a_born_digital_page(monkeypatch):
    from langparse.engines.pdf.deepdoc_engine import DeepDocEngine
    from langparse.engines.pdf.simple import SimplePDFEngine

    native_page = ScannedPage(text="real " * 400, images=[full_page_image()])

    _patch_pdfplumber(monkeypatch, [native_page])
    simple_engine = SimplePDFEngine(enable_ocr=True, recogniser=_recogniser("should not appear"))
    simple_pages = list(simple_engine.process(Path("doc.pdf")))

    _patch_pdfplumber(monkeypatch, [native_page])
    deepdoc_engine = DeepDocEngine(parser=_FakeDeepDocParser("native text"))
    deepdoc_pages = list(deepdoc_engine.process(Path("doc.pdf")))

    assert simple_pages[0].metadata["ocr_applied"] is False
    assert deepdoc_pages[0].metadata["ocr_applied"] is False


def test_ruled_scan_recovers_cells_without_duplicating_text(monkeypatch):
    import pytest

    pytest.importorskip("cv2")
    from PIL import Image, ImageDraw

    from langparse.engines.pdf.simple import SimplePDFEngine

    raster = Image.new("RGB", (600, 400), "white")
    pen = ImageDraw.Draw(raster)
    for x in (30, 180, 390, 570):
        pen.line((x, 100, x, 300), fill="black", width=2)
    for y in (100, 200, 300):
        pen.line((30, y, 570, y), fill="black", width=2)

    def word(x, y, text):
        return [[[x, y], [x + 40, y], [x + 40, y + 16], [x, y + 16]], text, 0.99]

    detections = [
        word(80, 35, "说明"),
        word(80, 120, "编号"),
        word(240, 120, "名称"),
        word(460, 120, "金额"),
        word(80, 230, "037"),
        word(460, 220, "3|4"),
        word(460, 255, "万元"),
        [None, "未定位", 0.9],
    ]
    page = ScannedPage(images=[full_page_image()])
    page.to_image = lambda resolution: type("Raster", (), {"original": raster})
    _patch_pdfplumber(monkeypatch, [page])
    engine = SimplePDFEngine(recogniser=lambda image: (detections, 0))
    (result,) = engine.process(Path("scan.pdf"))
    (table,) = result.tables
    assert table["rows"] == [["编号", "名称", "金额"], ["037", "", "3|4 万元"]]
    assert table["source"] == "ocr_grid"
    assert table["image_size_px"] == [600, 400]
    assert result.markdown_content.count("037") == 1
    assert r"| 037 |  | 3\|4 万元 |" in result.markdown_content
    assert result.markdown_content.startswith("说明")
    assert result.markdown_content.endswith("未定位")
    assert result.plain_text == "\n".join(d[1] for d in detections)

    # Aligned OCR words alone are insufficient evidence for ruled cells.
    pen.rectangle((0, 0, 599, 399), fill="white")
    (plain,) = engine.process(Path("scan.pdf"))
    assert plain.tables == []
    assert plain.markdown_content == result.plain_text


def test_unread_scan_is_partial_even_with_watermark(monkeypatch, tmp_path):
    from langparse.engines.pdf.simple import SimplePDFEngine
    from langparse.services.parse_service import ParseService

    def missing():
        raise ImportError("OCR unavailable")

    path = tmp_path / "scan.pdf"
    path.write_bytes(b"%PDF-1.4")
    monkeypatch.setattr("langparse.engines.pdf.simple.load_recogniser", missing)
    _patch_pdfplumber(monkeypatch, [ScannedPage(text="watermark", images=[full_page_image()])])
    for recogniser, issue in [(None, "unavailable"), (_recogniser(""), "no_text")]:
        result = ParseService().parse_result(path, engine=SimplePDFEngine(recogniser=recogniser))
        assert result.metadata["ocr_issues"] == {1: issue}
        assert result.diagnostics.status == "partial"
        assert result.pages[0].plain_text == "watermark"


def test_sequence_warning_preserves_reading_and_ignores_weak_evidence():
    from langparse.engines.pdf.ocr_tables import _sequence_anomalies

    rows = [[s] for s in ("22", "27", "24", "25", "26", "27")]
    assert _sequence_anomalies(rows) == [
        {"row": 2, "column": 1, "observed": "27", "sequence_value": 23}
    ]
    assert rows[1] == ["27"]
    assert not _sequence_anomalies(rows[:4])
    assert not _sequence_anomalies([["02"], ["04"], ["06"], ["08"], ["10"]])


def test_sequence_review_requires_matching_confident_crops_and_preserves_evidence():
    from PIL import Image

    from langparse.engines.pdf.ocr_tables import _review_sequence, _sequence_anomalies

    def review(results):
        rows = [[s, "item"] for s in ("22", "27", "24", "25", "26", "27")]
        table = {
            "rows": rows,
            "x_edges_px": [0, 50, 120],
            "y_edges_px": list(range(0, 241, 40)),
            "sequence_anomalies": _sequence_anomalies(rows),
        }
        reads = iter(results)

        def read(crop, *, use_det, use_cls):
            assert not use_det and not use_cls
            return [next(reads)], 0

        assert _review_sequence(Image.new("RGB", (120, 240)), table, read, 1) == 0
        return table["rows"][1][0], table["sequence_anomalies"][0]

    number, flag = review([("23", 0.99), ("23", 0.95)])
    assert number == flag["corrected"] == "23"
    assert flag["observed"] == "27"
    assert len(flag["cell_ocr"]) == 2
    for pair in [
        [("23", 0.99), ("27", 0.99)],
        [("23", 0.99), ("23", 0.25)],
        [("29", 0.99), ("29", 0.99)],
        [],
    ]:
        number, flag = review(pair)
        assert number == "27"
        assert "corrected" not in flag


def test_trailing_serial_needs_a_run_and_a_populated_record():
    from langparse.engines.pdf.ocr_tables import _sequence_anomalies

    rows = [[str(n), "item"] for n in range(5, 9)]
    assert not _sequence_anomalies([*rows, ["", ""]])
    assert not _sequence_anomalies([*rows[1:], ["", "item"]])
    assert _sequence_anomalies([*rows, ["", "item"]]) == [
        {"row": 5, "column": 1, "observed": "", "sequence_value": 9}
    ]


def test_detail_review_only_retries_blank_reads_with_consensus():
    from PIL import Image

    from langparse.engines.pdf.ocr_tables import _review_sequence, _sequence_anomalies

    def review(results):
        rows = [[s, "item"] for s in ("10", "11", "", "13", "14")]
        table = {
            "rows": rows,
            "x_edges_px": [0, 60, 100],
            "y_edges_px": list(range(0, 201, 40)),
            "sequence_anomalies": _sequence_anomalies(rows),
        }
        values = iter(results)
        image = Image.new("RGB", (100, 200))
        _review_sequence(
            image, table, lambda *a, **kw: ([next(values)], 0), 1, lambda: image.resize((200, 400))
        )
        return rows[2][0], table["sequence_anomalies"][0]

    blank, match = ("", 0), ("12", 0.98)
    value, evidence = review([blank, blank, match, match])
    assert value == "12"
    assert evidence["detail_size_px"] == [200, 400]
    assert len(evidence["detail_ocr"]) == 2
    assert review([blank, blank, match, ("17", 0.99)])[0] == ""
    assert review([("1z", 0.4), blank, match, match])[0] == "12"
    for conflict in ("1", "13", "7z"):
        assert review([(conflict, 0.4), blank, match, match])[0] == ""
    value, evidence = review([blank, ("17", 0.9)])
    assert not value and "detail_ocr" not in evidence


def test_glyph_review_requires_distinct_contexts_and_independent_font_support(monkeypatch):
    from types import SimpleNamespace

    import numpy as np

    from langparse.engines.pdf import ocr_glyphs as review

    def line(y, h, text):
        return [[0, y], [100, y], [100, y + h], [0, y + h]], text

    image = SimpleNamespace(height=600)
    lines = [line(10, 50, "清单汇总"), line(90, 24, "情单编号"), line(140, 24, "附情单一份")]
    data = np.eye(16)
    monkeypatch.setattr(review, "_glyph", lambda *args: data)
    monkeypatch.setattr(review, "_font", lambda: SimpleNamespace(getname=lambda: ("test",)))
    monkeypatch.setattr(review, "_template", lambda font, c: data if c == "清" else 1 - data)
    checks = []
    assert review.review_glyphs(image, lines[:2], checks) == lines[:2]
    assert not checks
    result = review.review_glyphs(image, lines, checks)
    assert [t for _, t in result] == ["清单汇总", "清单编号", "附清单一份"]
    assert checks[0]["observed"] == "情单编号"
    monkeypatch.setattr(review, "_template", lambda font, c: data)
    assert review.review_glyphs(image, lines, []) == lines
