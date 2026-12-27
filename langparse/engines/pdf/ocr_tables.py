"""Reconstruct ruled table regions from an OCR raster and its existing detections."""

from bisect import bisect_right
from collections import Counter
from itertools import pairwise


def _bands(mask, axis, gap):
    import numpy as np

    # Projection peaks may be several pixels wide due to skew and broken rules.
    positions = np.flatnonzero(np.count_nonzero(mask, axis=axis) >= mask.shape[axis] * 0.045)
    if not len(positions):
        return []
    groups = np.split(positions, np.flatnonzero(np.diff(positions) > gap) + 1)
    return [
        int((g[0] + g[-1]) // 2)
        for g in groups
        if np.count_nonzero(np.any(np.take(mask, g, axis=1 - axis), axis=1 - axis))
        >= mask.shape[axis] * 0.55
    ]


def _grids(image):
    try:
        import cv2
        import numpy as np
    except ImportError:
        return

    gray = np.asarray(image.convert("L"))
    height, width = gray.shape
    mask = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 21, 9
    )
    gap = max(3, min(height, width) // 200)

    def rules(length, horizontal):
        kernel = np.ones((1, max(12, length)), np.uint8)
        return cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel if horizontal else kernel.T)

    horizontal = rules(width // 35, True)
    vertical = rules(height // 45, False)
    joined = cv2.dilate(horizontal | vertical, np.ones((gap, gap), np.uint8))
    _, labels, stats, _ = cv2.connectedComponentsWithStats(joined)
    for label, (x, y, w, h, _) in enumerate(stats[1:].tolist(), 1):
        if w < width * 0.15 or h < height * 0.04:
            continue
        region = np.s_[y : y + h, x : x + w]
        member = labels[region] == label
        ys = _bands(horizontal[region] & member, 1, gap)
        if len(ys) < 3:
            continue
        walls = vertical[region] & member
        # Adjacent rows with the same boundaries form one rectangular region.
        # Keep irregular sections (e.g. signatures) as ordinary OCR text.
        start = 0
        previous = []
        for i, (top, bottom) in enumerate(pairwise(ys)):
            xs = _bands(walls[top:bottom], 0, gap)
            if len(previous) == len(xs) and all(
                abs(a - b) <= gap * 2 for a, b in zip(previous, xs, strict=True)
            ):
                continue
            if len(previous) >= 3 and i - start >= 2:
                yield [x + t for t in previous], [y + t for t in ys[start : i + 1]]
            start, previous = i, xs
        if len(previous) >= 3 and len(ys) - start >= 3:
            yield [x + t for t in previous], [y + t for t in ys[start:]]


def _sequence_anomalies(rows):
    """Flag interruptions in a strongly supported first-column sequence. Never impute."""
    numbers = [
        int(row[0]) if row[0].isascii() and row[0].isdigit() and len(row[0]) <= 9 else None
        for row in rows
    ]
    offsets = Counter(number - i for i, number in enumerate(numbers) if number is not None)
    if not offsets:
        return []
    offset, count = offsets.most_common(1)[0]
    if count < 4 or count < len(rows) * 0.75:
        return []
    flags = [
        {"row": i + 1, "column": 1, "observed": rows[i][0], "sequence_value": offset + i}
        for i in range(1, len(rows) - 1)
        if numbers[i] != offset + i
        and numbers[i - 1] == offset + i - 1
        and numbers[i + 1] == offset + i + 1
    ]
    # A missing final serial lacks a following neighbor. Require a run of four
    # explicit numbers and a populated body, then verify against the pixels.
    if not rows[-1][0] and any(rows[-1][1:]) and len(rows) >= 5:
        expected = offset + len(rows) - 1
        if [r[0] for r in rows[-5:-1]] == [str(n) for n in range(expected - 4, expected)]:
            flags.append(
                {"row": len(rows), "column": 1, "observed": "", "sequence_value": expected}
            )
    return flags


def _read_number(image, box, read_cell, threshold=False):
    crop = image.crop(box)
    if threshold:
        crop = crop.convert("L").point(lambda v: 255 if v >= 128 else 0).convert("RGB")
    result, _ = read_cell(crop, use_det=False, use_cls=False)
    value, score = result[0] if result and len(result) == 1 else ("", 0)
    return {"box_px": box, "text": value.strip(), "confidence": float(score)}


# Retry a blank cell only when neither crop produced a number.
# A weak fragment may carry a prefix, but no contradictory digits.
def _inconclusive(reading, expected):
    text = reading["text"]
    digits = "".join(c for c in text if c.isdigit())
    return not text or (
        reading["confidence"] < 0.5 and not text.isdigit() and str(expected).startswith(digits)
    )


def _review_sequence(image, table, read_cell, budget, detail=None):
    """Recheck isolated sequence gaps against the raster, never from numbering alone."""
    xs, ys = table["x_edges_px"], table["y_edges_px"]
    rows = table["rows"]
    for flag in table["sequence_anomalies"]:
        if not budget:
            break
        row = flag["row"] - 1
        expected = flag["sequence_value"]
        # Avoid padded identifiers, non-numeric labels, and empty separator rows.
        if (
            expected < 1
            or not any(rows[row][1:])
            or (flag["observed"] and not flag["observed"].isascii())
            or (flag["observed"] and not flag["observed"].isdigit())
            or rows[row - 1][0] != str(expected - 1)
            or (row + 1 < len(rows) and rows[row + 1][0] != str(expected + 1))
        ):
            continue
        left, right = xs[:2]
        top, bottom = ys[row : row + 2]
        size = min(right - left, bottom - top)
        if size < 16:
            continue
        budget -= 1
        attempts = []
        flag["cell_ocr"] = attempts
        tail = row == len(rows) - 1
        small = round(size * 0.10)
        for margin in (small, max(small + 1, round(size * 0.16))):
            box = [left + margin, top + margin, right - margin, bottom - margin]
            try:
                if tail:
                    flag["threshold"] = 128
                attempts.append(_read_number(image, box, read_cell, threshold=tail))
            except Exception as exc:
                flag["review_error"] = type(exc).__name__
                break

        if (
            detail is not None
            and not flag["observed"]
            and len(attempts) == 2
            and all(_inconclusive(a, expected) for a in attempts)
        ):
            try:
                raster = detail()
                flag["detail_size_px"] = list(raster.size)
                boxes = [a["box_px"] for a in attempts]
                attempts = flag["detail_ocr"] = []
                for x0, y0, x1, y1 in boxes:
                    center = x0 + x1
                    half = min(x1 - x0, int((y1 - y0) * 0.4 * len(str(expected))))
                    box = [center - half, 2 * y0, center + half, 2 * y1]
                    attempts.append(_read_number(raster, box, read_cell))
            except Exception as exc:
                flag["review_error"] = type(exc).__name__
                continue
        if (
            len(attempts) == 2
            and all(a["text"] == str(expected) and 0.85 <= a["confidence"] <= 1 for a in attempts)
            and max(a["confidence"] for a in attempts) >= 0.95
        ):
            rows[row][0] = attempts[0]["text"]
            flag["corrected"] = attempts[0]["text"]
    return budget


def recover_tables(image, lines, *, read_cell=None, detail=None):
    """Return tables and a Markdown view, keeping unassigned text exactly once."""
    text = [line for _, line in lines]
    if len(lines) < 3 or not hasattr(image, "convert"):
        return [], "\n".join(text)
    points = {}
    for i, (box, _) in enumerate(lines):
        if not isinstance(box, (tuple, list)) or len(box) != 4:
            continue
        try:
            points[i] = (sum(float(p[0]) for p in box) / 4, sum(float(p[1]) for p in box) / 4)
        except (IndexError, TypeError, ValueError, KeyError):
            continue
    tables = []
    review_budget = 8
    if points:
        for xs, ys in _grids(image):
            cells = {}
            for i, (x, y) in points.items():
                if xs[0] <= x < xs[-1] and ys[0] <= y < ys[-1]:
                    key = (bisect_right(ys, y) - 1, bisect_right(xs, x) - 1)
                    cells.setdefault(key, []).append(i)
            if len({r for r, c in cells}) < 2 or len({c for r, c in cells}) < 2:
                continue
            rows = [
                [" ".join(lines[i][1] for i in cells.get((r, c), [])) for c in range(len(xs) - 1)]
                for r in range(len(ys) - 1)
            ]
            tables.append(
                {
                    "rows": rows,
                    "source": "ocr_grid",
                    "sequence_anomalies": _sequence_anomalies(rows),
                    "x_edges_px": xs,
                    "y_edges_px": ys,
                    "image_size_px": list(image.size),
                }
            )
            if read_cell is not None:
                review_budget = _review_sequence(
                    image, tables[-1], read_cell, review_budget, detail
                )
            rendered = [
                "| " + " | ".join(value.replace("|", r"\|") for value in row) + " |" for row in rows
            ]
            rendered.insert(1, "| " + " | ".join(["---"] * len(rows[0])) + " |")
            used = [i for indices in cells.values() for i in indices]
            for i in used:
                text[i] = ""
                del points[i]
            text[min(used)] = "\n" + "\n".join(rendered) + "\n"
    return tables, "\n".join(filter(None, text)).strip()
