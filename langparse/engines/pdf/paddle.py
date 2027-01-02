"""Offline PP-StructureV3 adapter. All source boxes use top-left page raster pixels."""

from collections.abc import Iterator
from contextlib import nullcontext
from pathlib import Path
from threading import Lock

from langparse.core.engine import PageResult
from langparse.engines.pdf.deepdoc.rendering import html_table_to_rows
from langparse.engines.pdf.ocr_tables import _sequence_anomalies
from langparse.engines.pdf.simple import BasePDFEngine
from langparse.progress import ProgressCallback, ProgressReporter
from langparse.types import ParsedElement

# PDFium is not thread-safe, including across separate documents.
_pdfium_lock = Lock()


def _render_pages(path, dpi):
    try:
        import pypdfium2 as pdfium
    except ImportError:
        raise ImportError(
            "pypdfium2 is required to render PDF pages. "
            'Install with `pip install "langparse[paddle]"`.'
        ) from None

    with _pdfium_lock:
        doc = pdfium.PdfDocument(path)
    try:
        with _pdfium_lock:
            total = len(doc)
        for index in range(total):
            with _pdfium_lock:
                page = doc[index]
                try:
                    bitmap = page.render(
                        scale=dpi / 72, force_bitmap_format=pdfium.raw.FPDFBitmap_BGR
                    )
                    try:
                        image = bitmap.to_numpy().copy()
                    finally:
                        bitmap.close()
                finally:
                    page.close()
            yield index + 1, total, image
    finally:
        with _pdfium_lock:
            doc.close()


def _serial_checks(rows):
    # Full-width merged section labels expand to repeated cells. Preserve their
    # original position in the returned evidence, but skip them when counting.
    if not rows or not rows[0] or rows[0][0].strip().casefold() not in {"序号", "no.", "no"}:
        return []
    indices = [i for i, row in enumerate(rows) if i > 0 and len(row) > 1 and len(set(row)) > 1]
    if not indices:
        return []
    flags = _sequence_anomalies([rows[i] for i in indices])
    return [dict(flag, row=indices[flag["row"] - 1] + 1) for flag in flags]


def _page_result(data, number, dpi, dt=None, image=None):
    ocr = data.get("overall_ocr_res") or {}
    lines = []
    boxes = ocr.get("rec_boxes", [])
    scores = ocr.get("rec_scores", [])
    for i, text in enumerate(ocr.get("rec_texts", [])):
        line = {"text": text}
        if i < len(boxes):
            line["bbox"] = boxes[i]
        if i < len(scores):
            line["confidence"] = scores[i]
        lines.append(line)

    metadata = {
        "engine_name": "paddle",
        "ocr_applied": True,
        "ocr_lines": lines,
        "bbox_unit": "px",
        "dpi": dpi,
        "image_size_px": [data["width"], data["height"]],
    }
    if dt:
        if dt.engine.dt_tables:
            metadata["engine_name"] = "dtocr"
        dt.review_lines(image, lines)
        if any("error" in line.get("dtocr", {}) for line in lines):
            metadata["ocr_issue"] = "dtocr_unavailable"
    page = PageResult(page_number=number, markdown_content="", metadata=metadata)
    blocks = []
    texts = []
    table_results = data.get("table_res_list", [])
    for block in data["parsing_res_list"]:
        kind = block["block_label"]
        content = (block.get("block_content") or "").strip()
        bbox = block.get("block_bbox")
        element = ParsedElement(kind=kind, text=content, bbox=bbox)
        if dt and dt.engine.dt_tables and kind in {"formula", "display_formula", "inline_formula"}:
            dt.formula(image, element)
            content = element.text
            if "error" in element.metadata["dtocr"]:
                metadata["ocr_issue"] = "dtocr_fallback"
        page.elements.append(element)
        if kind in {"image", "figure", "chart"}:
            page.images.append({"kind": kind, "bbox": bbox, "page_number": number})
        if kind == "table":
            markup = content.removeprefix("<html><body>").removesuffix("</body></html>")
            rows = html_table_to_rows(markup)
            table = {"rows": rows, "html": markup, "bbox": bbox, "page_number": number}
            # Layout and detection may order tables differently. Never attach
            # another table's boxes using a positional guess.
            matches = [t for t in table_results if t.get("pred_html") == content]
            if len(matches) == 1:
                table["cell_boxes_px"] = matches[0].get("cell_box_list", [])
            if dt:
                dt.table(image, table, _serial_checks(rows))
                if any("error" in entry for entry in table.get("dtocr", [])):
                    metadata["ocr_issue"] = "dtocr_fallback"
                rows, markup = table["rows"], table["html"]
                if "paddle_html" in table:
                    element.text = markup
            if flags := _serial_checks(rows):
                table["sequence_anomalies"] = flags
                metadata.setdefault("ocr_issue", "table_sequence_anomaly")
            page.tables.append(table)
            if not rows:
                metadata["ocr_issue"] = "unparsed_table"
            texts.extend("\t".join(row) for row in rows)
            blocks.append(markup)
        elif content:
            texts.append(content)
            blocks.append(("# " if kind == "doc_title" else "") + content)
    if not any(s.strip() for s in texts):
        metadata["ocr_issue"] = "no_layout_text" if lines else "no_text"
        texts = [line["text"] for line in lines]
        blocks.extend(texts)
    page.plain_text = "\n".join(texts)
    page.markdown_content = "\n\n".join(blocks)
    metadata["ocr_text_chars"] = len(page.plain_text)
    return page


class PaddleStructureEngine(BasePDFEngine):
    dt_tables = False

    def __init__(
        self,
        model_dir=None,
        cpu_threads=4,
        dpi=144,
        device="cpu",
        download_dir=None,
        model_policy="download_if_missing",
        ocr_fallback=None,
        dtocr_endpoint=None,
        dtocr_dir=None,
        **kwargs,
    ):
        if device != "cpu":
            raise ValueError("PaddleStructureEngine only supports device='cpu'.")
        if isinstance(dpi, bool) or not isinstance(dpi, int) or dpi <= 0:
            raise ValueError("dpi must be a positive integer")
        if ocr_fallback not in (None, "dtocr", "off"):
            raise ValueError("Paddle ocr_fallback must be 'dtocr', 'off' or None")
        if ocr_fallback is None and not self.dt_tables:
            from langparse.engines.pdf.dtocr_runtime import available

            ocr_fallback = "dtocr" if dtocr_endpoint or available(dtocr_dir) else "off"
        self.use_dt = self.dt_tables or ocr_fallback == "dtocr"
        self.dtocr_dir = dtocr_dir
        self.dt_client = None
        if self.use_dt and dtocr_endpoint:
            from langparse.engines.pdf.dtocr_client import DTClient

            self.dt_client = DTClient(dtocr_endpoint)
        self.model_dir = model_dir or download_dir
        self.model_policy = model_policy
        self.cpu_threads = cpu_threads
        self.dpi = dpi
        self._lock = Lock()
        self._pipeline = None

    def process(
        self, file_path: Path, *, progress_callback: ProgressCallback | None = None, **kwargs
    ) -> Iterator[PageResult]:
        from langparse.engines.pdf.paddle_runtime import create_pipeline

        reporter = ProgressReporter(str(file_path), progress_callback)
        with self._lock:
            if self._pipeline is None:
                self._pipeline = create_pipeline(
                    self.model_dir, self.cpu_threads, self.model_policy
                )
        if self.use_dt:
            from langparse.engines.pdf.dtocr import DTSession
        with DTSession(self) if self.use_dt else nullcontext() as dt:
            yield from self._pages(file_path, reporter, dt)

    def _pages(self, file_path, reporter, dt):
        for number, total, image in _render_pages(file_path, self.dpi):
            with self._lock:
                (result,) = self._pipeline.predict(image)
                data = result.json["res"]
            page = _page_result(data, number, self.dpi, dt, image)
            reporter.emit("parsing", completed_units=number, total_units=total, unit="pages")
            yield page


class DTOCREngine(PaddleStructureEngine):
    """Use Paddle for layout and DT-OCR for detected tables."""

    dt_tables = True
