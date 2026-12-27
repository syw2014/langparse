"""Verify repeated Chinese OCR substitutions against a heading and local glyphs."""

import re
from collections import defaultdict
from functools import lru_cache


@lru_cache(maxsize=1)
def _font():
    from PIL import ImageFont

    for name in ("STHeiti Light.ttc", "simhei.ttf", "NotoSansCJK-Regular.ttc", "wqy-zenhei.ttc"):
        try:
            return ImageFont.truetype(name, 64)
        except OSError:
            continue
    return None


def _template(font, char):
    import numpy as np
    from PIL import Image, ImageDraw

    canvas = Image.new("L", (100, 100))
    ImageDraw.Draw(canvas).text((5, 5), char, fill=255, font=font)
    return np.asarray(canvas.crop(canvas.getbbox()).resize((16, 16)), dtype=float)


def _glyph(image, line, index):
    import numpy as np

    box, text = line
    xs, ys = zip(*box, strict=True)
    crop = image.crop((min(xs), min(ys), max(xs), max(ys))).convert("L")
    ink = np.asarray(crop) < 160
    cols = ink.any(axis=0)
    starts = np.flatnonzero(cols & ~np.r_[False, cols[:-1]])
    ends = np.flatnonzero(cols & ~np.r_[cols[1:], False]) + 1
    if len(starts) != len(text):
        return None
    x, right = starts[index], ends[index]
    rows = np.flatnonzero(ink[:, x:right].any(axis=1))
    if len(rows) < 12 or right - x < 12:
        return None
    glyph = crop.crop((x, rows[0], right, rows[-1] + 1))
    return 255 - np.asarray(glyph.resize((16, 16)), dtype=float)


def _similarity(a, b):
    import numpy as np

    a, b = a - a.mean(), b - b.mean()
    norm = np.linalg.norm(a) * np.linalg.norm(b)
    return float((a * b).sum() / norm) if norm else 0.0


def _evidence(sample, heading, expected, observed):
    if sample is None or heading is None:
        return None
    # Compare the left radical separately. A shared right component can
    # otherwise make two different ideographs look nearly identical.
    whole = _similarity(sample, heading)
    left = sample[:, :6]
    radical = _similarity(left, heading[:, :6])
    match = _similarity(left, expected[:, :6])
    other = _similarity(left, observed[:, :6])
    if whole >= 0.80 and radical >= 0.80 and match >= 0.75 and match - other >= 0.30:
        return {"heading": whole, "radical": radical, "candidate": match, "original": other}
    return None


def review_glyphs(image, lines, checks):
    """Require two distinct contexts for a competing reading of the heading prefix."""
    box, title = lines[0]
    if not box or not re.fullmatch(r"[一-鿿]{2,12}", title):
        return lines
    top = min(p[1] for p in box)
    height = max(p[1] for p in box) - top
    if top > image.height / 4 or height < 24:
        return lines
    candidates = defaultdict(list)
    for i, (bounds, text) in enumerate(lines[1:201], 1):
        if not bounds or len(text) > 40 or text.count(title[1]) != 1:
            continue
        pos = text.index(title[1]) - 1
        if pos < 0 or text[pos] == title[0] or not "一" <= text[pos] <= "鿿":
            continue
        ys = [p[1] for p in bounds]
        if min(ys) > top + height and max(ys) - min(ys) <= height * 0.75:
            candidates[text[pos]].append((i, pos))

    for char, hits in candidates.items():
        if len({lines[i][1] for i, _ in hits}) < 2 or len(hits) > 8:
            continue
        font = _font()
        if font is None:
            return lines
        heading = _glyph(image, lines[0], 0)
        expected, observed = _template(font, title[0]), _template(font, char)
        verified = []
        for i, pos in hits:
            scores = _evidence(_glyph(image, lines[i], pos), heading, expected, observed)
            if scores:
                verified.append((i, pos, scores))
        if len({lines[i][1] for i, _, _ in verified}) < 2:
            continue
        lines = lines.copy()
        for i, pos, scores in verified:
            bounds, text = lines[i]
            replacement = text[:pos] + title[0] + text[pos + 1 :]
            lines[i] = bounds, replacement
            checks.append(
                {
                    "box_px": bounds,
                    "observed": text,
                    "corrected": replacement,
                    "heading": title,
                    "scores": scores,
                    "font": font.getname()[0],
                }
            )
    return lines
