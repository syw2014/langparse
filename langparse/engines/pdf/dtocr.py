"""Optional region recognition on Paddle page rasters. Coordinates stay in page pixels."""

import math
import re
import unicodedata
from contextlib import ExitStack

from langparse.engines.pdf.deepdoc.rendering import html_table_to_rows
from langparse.engines.pdf.dtocr_otsl import otsl_to_html
from langparse.engines.pdf.dtocr_runtime import local_client

_ROW = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.I | re.S)
_CELL = re.compile(r"<t[dh]\b([^>]*)>(.*?)</t[dh]>", re.I | re.S)


def _box(image, bbox, pad):
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        raise ValueError("Missing OCR source rectangle")
    h, w = image.shape[:2]
    x, y, r, b = bbox
    left, top = max(0, math.floor(x) - pad), max(0, math.floor(y) - pad)
    right, bottom = min(w, math.ceil(r) + pad), min(h, math.ceil(b) + pad)
    if x >= r or y >= b or left >= right or top >= bottom:
        raise ValueError("Invalid OCR source rectangle")
    return [left, top, right, bottom]


def _populated_rows(markup):
    # A rowspan contributes content only on its starting row.
    return sum(any(c[2].strip() for c in _CELL.finditer(row[1])) for row in _ROW.finditer(markup))


def _differences(before, after):
    """Only compare aligned rows. Neither recognizer is ground truth."""
    if len(before) != len(after):
        return

    def normalize(text):
        return "".join(unicodedata.normalize("NFKC", text).split())

    for i, (old, new) in enumerate(zip(before, after, strict=True), 1):
        if len(old) != len(new) or not old or not old[0].isdigit() or old[0] != new[0]:
            continue
        for j, (a, b) in enumerate(zip(old, new, strict=True), 1):
            if normalize(a) != normalize(b):
                yield {"row": i, "column": j, "paddle": a, "dtocr": b}


def _serial_cells(table, markup):
    # Paddle boxes correspond to physical HTML cells, not the expanded row grid.
    boxes = table.get("cell_boxes_px", [])
    rows = list(_ROW.finditer(markup))
    if not boxes or re.search(r"\browspan\s*=", markup, re.I) or len(rows) != len(table["rows"]):
        return {}
    cells = {}
    offset = 0
    for index, row in enumerate(rows, 1):
        found = list(_CELL.finditer(row[1]))
        if not found or offset + len(found) > len(boxes):
            return {}
        if len(found) > 1 and not re.search(r"\bcolspan\s*=", found[0][1], re.I):
            if any(len(box) != 4 for box in boxes[offset : offset + 2]):
                return {}
            x, y, r, b = boxes[offset]
            next_x, top, _, bottom = boxes[offset + 1]
            if x < r <= next_x + (r - x) * 0.25 and y < b and top < (y + b) / 2 < bottom:
                cells[index] = (boxes[offset], row.start(1) + found[0].start(2), found[0][2])
        offset += len(found)
    return cells if offset == len(boxes) else {}


class DTSession(ExitStack):
    def __init__(self, engine):
        super().__init__()
        self.engine = engine
        self.client = engine.dt_client
        self.failure = None

    def read(self, image, box, task):
        if self.failure:
            raise RuntimeError(self.failure)
        if self.client is None:
            try:
                self.client = self.enter_context(
                    local_client(self.engine.dtocr_dir, self.engine.cpu_threads)
                )
            except (OSError, RuntimeError) as exc:
                self.failure = str(exc)
                raise RuntimeError(self.failure) from exc
        x, y, r, b = box
        return self.client.recognize(image[y:b, x:r], task)

    def formula(self, image, element):
        item = element.metadata["dtocr"] = {"original": element.text}
        try:
            item["bbox"] = _box(image, element.bbox, 3)
            element.text = self.read(image, item["bbox"], "formula")
        except (ValueError, RuntimeError) as exc:
            item["error"] = str(exc)

    def table(self, image, table, flags):
        original = table["html"]
        markup = original
        evidence = []
        if self.engine.dt_tables:
            item = {"task": "table", "accepted": False}
            evidence.append(item)
            try:
                item["bbox"] = _box(image, table["bbox"], 5)
                item["otsl"] = self.read(image, item["bbox"], "table")
                candidate = otsl_to_html(item["otsl"])
                rows = html_table_to_rows(candidate)
                if not any(any(row) for row in rows):
                    raise ValueError("Empty DT-OCR table")
                if _populated_rows(candidate) < _populated_rows(original):
                    raise ValueError("DT-OCR returned fewer populated rows than Paddle")
                if changes := list(_differences(table["rows"], rows)):
                    item["differences"] = changes
                markup = candidate
                item["accepted"] = True
            except (ValueError, RuntimeError) as exc:
                item["error"] = str(exc)
        elif flags:
            cells = _serial_cells(table, original)
            for flag in reversed(flags[:6]):
                if flag["row"] not in cells or flag["observed"].isdigit():
                    continue
                rect, pos, raw = cells[flag["row"]]
                item = {"task": "text", **flag, "accepted": False}
                evidence.append(item)
                try:
                    item["bbox"] = _box(image, rect, 1)
                    value = self.read(image, item["bbox"], "text")
                    item["candidate"] = value
                    if (
                        not raw.strip()
                        and not flag["observed"]
                        and value == str(flag["sequence_value"])
                    ):
                        markup = markup[:pos] + value + markup[pos:]
                        item["accepted"] = True
                except (ValueError, RuntimeError) as exc:
                    item["error"] = str(exc)
        if evidence:
            table["dtocr"] = evidence
        if markup != original:
            table["paddle_html"] = original
            if self.engine.dt_tables and "cell_boxes_px" in table:
                table["paddle_cell_boxes_px"] = table.pop("cell_boxes_px")
            table.update(html=markup, rows=html_table_to_rows(markup))

    def review_lines(self, image, lines):
        if self.engine.dt_tables:
            return
        budget = 6
        for line in lines:
            if not budget:
                break
            if line.get("confidence", 1) >= 0.8 or not line.get("bbox"):
                continue
            budget -= 1
            item = line["dtocr"] = {}
            try:
                item["bbox"] = _box(image, line["bbox"], 2)
                item["candidate"] = self.read(image, item["bbox"], "text")
            except (ValueError, RuntimeError) as exc:
                item["error"] = str(exc)
