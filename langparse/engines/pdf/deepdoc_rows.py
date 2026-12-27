"""Cross-check ambiguous numbered rows against a second, ruled-grid OCR pass."""

import re
from collections import defaultdict
from html import escape
from unicodedata import normalize

from langparse.engines.pdf.deepdoc.rendering import html_table_to_rows


def _serial(value):
    if value.isascii() and value.isdigit() and len(value) <= 9:
        return int(value)
    return None


def _suspects(rows):
    """Only consider simple serial / label / value tables without spans."""
    if not rows or any(len(row) != 3 for row in rows):
        return
    for i in range(1, len(rows) - 2):
        n = _serial(rows[i][0])
        if n is None or rows[i][0] != str(n) or not all(rows[i]):
            continue
        if rows[i - 1][0] != str(n - 1) or rows[i + 2][0] != str(n + 2):
            continue
        if rows[i + 1][:2] == ["", ""] and rows[i + 1][2] and str(n + 1) in rows[i][1].split():
            yield i, "mixed_rows"
    if len(rows) >= 4 and not rows[-1][0] and all(rows[-1][1:]):
        n = _serial(rows[-2][0])
        if n is not None and [r[0] for r in rows[-4:-1]] == [str(n - 2), str(n - 1), str(n)]:
            yield len(rows) - 1, "missing_serial"


def _confirmed_rows(window, plain, grids):
    before, mixed, orphan, after = window
    serial = int(mixed[0])
    observations = defaultdict(list)
    for grid in grids:
        if grid.get("source") != "ocr_grid":
            continue
        for i, row in enumerate(grid["rows"]):
            if len(row) != 3 or not all(row):
                continue
            x, y = grid["x_edges_px"], grid["y_edges_px"]
            observations[row[0]].append((row, [x[0], y[i], x[-1], y[i + 1]], grid["image_size_px"]))

    anchors = [observations[str(n)] for n in range(serial - 1, serial + 3)]
    if any(len(matches) != 1 for matches in anchors):
        return None
    prev, first, second, following = [matches[0] for matches in anchors]
    if prev[0] != before or following[0] != after:
        return None
    if first[0][2] != mixed[2] or second[0][2] != orphan[2]:
        return None
    # Include both anchors when checking order so we cannot borrow rows
    # from another numbered table on the same page.
    region = [entry[0][1] for entry in anchors]
    if max(r[0] for r in region) >= min(r[2] for r in region):
        return None
    if any(upper[3] > lower[1] for upper, lower in zip(region, region[1:], strict=False)):
        return None
    a, b = first[1], second[1]
    if first[2] != second[2]:
        return None
    # A section heading can sit outside the rectangular grid. Preserve it
    # only when it occurs between the same observations in the raw OCR text.
    lines = plain.splitlines()
    starts = [i for i in range(len(lines)) if lines[i : i + 3] == first[0]]
    if len(starts) != 1:
        return None
    start = starts[0] + 3
    replacement = [first[0]]
    remainder = mixed[1].removeprefix(first[0][1]).strip()
    if not mixed[1].startswith(first[0][1]):
        return None
    if lines[start : start + 3] != second[0]:
        if lines[start + 1 : start + 4] != second[0] or not remainder.startswith(
            lines[start] + " "
        ):
            return None
        replacement.append([lines[start], "", ""])
        remainder = remainder.removeprefix(lines[start]).strip()
    # No unaccounted label text may be discarded.
    suffix = remainder.removesuffix(second[0][0]).strip()
    if not remainder.endswith(second[0][0]) or not suffix or not second[0][1].endswith(suffix):
        return None
    replacement.append(second[0])
    return replacement, {"image_size_px": first[2], "row_bounds_px": [a, b]}


def _confirmed_serial(rows, grids):
    """Require both neighboring row identity and two crop reads of the missing number."""
    matches = []
    for grid in grids:
        if grid.get("source") != "ocr_grid" or len(grid["rows"]) < 2:
            continue
        prev, last = grid["rows"][-2:]
        if len(prev) != 3 or len(last) != 3:
            continue
        if [normalize("NFKC", v) for v in prev] != [normalize("NFKC", v) for v in rows[-2]]:
            continue
        if normalize("NFKC", last[1]) != normalize("NFKC", rows[-1][1]):
            continue
        serial = str(int(rows[-2][0]) + 1)
        for flag in grid.get("sequence_anomalies", []):
            if flag.get("corrected") == last[0] == serial and flag["row"] == len(grid["rows"]):
                evidence = {"serial_review": flag, "image_size_px": grid["image_size_px"]}
                if last[2] != rows[-1][2]:
                    evidence["conflicting_value"] = last[2]
                matches.append(([[serial, *rows[-1][1:]]], evidence))
    return matches[0] if len(matches) == 1 else None


def _replace_rows(html, index, replacement, count, span):
    matches = list(re.finditer(r"<tr\b[^>]*>.*?</tr>", html, re.I | re.S))
    if len(matches) != count:
        return None
    tags = "".join(
        "<tr>" + "".join(f"<td>{escape(cell)}</td>" for cell in row) + "</tr>"
        for row in replacement
    )
    return html[: matches[index].start()] + tags + html[matches[index + span - 1].end() :]


def review_rows(boxes, ocr_pages, read_grid):
    """Return copied boxes for rendering plus 1-based source coordinates for audit."""
    checks = defaultdict(list)
    tables = defaultdict(int)
    results = list(boxes)
    cache = {}
    for pos, box in enumerate(results):
        if box.get("layout_type") != "table":
            continue
        page = box["page_number"]
        tables[page] += 1
        html = box.get("text") or ""
        if not ocr_pages.get(page) or re.search(r"\b(?:row|col)span\s*=", html, re.I):
            continue
        rows = html_table_to_rows(html)
        for i, issue in reversed(list(_suspects(rows))):
            check = {
                "table": tables[page],
                "original_row": i + 1,
                "issue": issue,
                "status": "unresolved",
            }
            checks[page].append(check)
            span = 1 if issue == "missing_serial" else 2
            check["original_rows"] = rows[i : i + span]
            if page not in cache:
                try:
                    cache[page] = read_grid(page)
                except Exception as exc:
                    cache[page] = ("", [], type(exc).__name__)
            plain, grids, error = cache[page]
            if error:
                check["reason"] = error
                continue
            try:
                match = (
                    _confirmed_serial(rows, grids)
                    if span == 1
                    else _confirmed_rows(rows[i - 1 : i + 3], plain, grids)
                )
            except (KeyError, IndexError, TypeError, ValueError):
                check["reason"] = "invalid_grid"
                continue
            if not match:
                check["reason"] = "insufficient_grid_evidence"
                continue
            replacement, evidence = match
            corrected = _replace_rows(html, i, replacement, len(rows), span)
            if (
                corrected
                and html_table_to_rows(corrected) == rows[:i] + replacement + rows[i + span :]
            ):
                results[pos] = {**box, "text": corrected}
                check.update(status="recovered", source="ocr_grid", rows=replacement, **evidence)
                html = corrected
                rows[i : i + span] = replacement
    return results, dict(checks)
