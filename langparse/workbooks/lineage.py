"""Independent range-level dependency graph with bounded, non-expanding queries."""

import re
from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass, field
from operator import itemgetter

from langparse.workbooks.reference_types import DependencyEdge, ReferenceDiagnostic
from langparse.workbooks.types import SourceRef, WorkbookSnapshot


def _bounds(value):
    if not isinstance(value, str):
        raise ValueError("Expected a finite A1 range")
    parts = value.replace("$", "").upper().split(":")
    if len(parts) not in {1, 2}:
        raise ValueError(f"Expected finite A1 range, got {value!r}")
    result = []
    for part in (parts[0], parts[-1]):
        match = re.fullmatch(r"([A-Z]+)([1-9][0-9]*)", part)
        if not match:
            raise ValueError(f"Expected finite A1 range, got {value!r}")
        column = 0
        for char in match[1]:
            column = column * 26 + ord(char) - 64
        result.append((column, int(match[2])))
    left, top = result[0]
    right, bottom = result[1]
    if not (1 <= left <= right <= 16384 and 1 <= top <= bottom <= 1048576):
        raise ValueError(f"Range is outside Excel bounds: {value!r}")
    return left, top, right, bottom


def overlaps(first: SourceRef, second: SourceRef) -> bool:
    if first.sheet_name.casefold() != second.sheet_name.casefold():
        return False
    a, b, c, d = _bounds(first.range)
    e, f, g, h = _bounds(second.range)
    return a <= g and e <= c and b <= h and f <= d


@dataclass
class WorkbookLineage:
    edges: list[DependencyEdge] = field(default_factory=list)
    diagnostics: list[ReferenceDiagnostic] = field(default_factory=list)

    def dependencies_of(self, source: SourceRef) -> list[DependencyEdge]:
        return [edge for edge in self.edges if overlaps(edge.dependent, source)]

    def dependents_of(self, source: SourceRef) -> list[DependencyEdge]:
        return [edge for edge in self.edges if edge.target and overlaps(edge.target, source)]


class _FormulaIndex:
    """Search formula cells inside a target range without enumerating blank cells."""

    def __init__(self, nodes: dict[str, SourceRef]):
        self.rows = defaultdict(list)
        self.columns = defaultdict(list)
        for order, (key, ref) in enumerate(nodes.items()):
            sheet = ref.sheet_name.casefold()
            column, row, _, _ = _bounds(ref.range)
            point = (row, column, order, key)
            self.rows[sheet].append(point)
            self.columns[sheet].append(point)
        for sheet, rows in self.rows.items():
            rows.sort(key=itemgetter(0))
            self.columns[sheet].sort(key=itemgetter(1))

    def matches(self, target: SourceRef) -> list[str]:
        sheet = target.sheet_name.casefold()
        if sheet not in self.rows:
            return []
        left, top, right, bottom = _bounds(target.range)
        rows, columns = self.rows[sheet], self.columns[sheet]
        r0 = bisect_left(rows, top, key=itemgetter(0))
        r1 = bisect_right(rows, bottom, key=itemgetter(0))
        c0 = bisect_left(columns, left, key=itemgetter(1))
        c1 = bisect_right(columns, right, key=itemgetter(1))
        # Scan the smaller interval and restore node order for stable DFS diagnostics.
        candidates = rows[r0:r1] if r1 - r0 <= c1 - c0 else columns[c0:c1]
        matches = [
            point for point in candidates if top <= point[0] <= bottom and left <= point[1] <= right
        ]
        matches.sort(key=itemgetter(2))
        return [point[3] for point in matches]


def build_lineage(snapshot: WorkbookSnapshot) -> WorkbookLineage:
    facts = snapshot.reference_facts
    result = WorkbookLineage(diagnostics=list(facts.diagnostics))
    for formula in facts.formulas:
        for reference in formula.references:
            if reference.status == "resolved" and not reference.targets:
                continue
            for target in reference.targets or [None]:
                result.edges.append(
                    DependencyEdge(
                        formula.source_ref,
                        target,
                        reference.reference,
                        reference.status,
                        [formula.source_ref, *([target] if target else [])],
                        reference.external_workbook,
                    )
                )
    # Iterative DFS avoids recursion limits on long formula chains.
    nodes = {f.source_ref.key: f.source_ref for f in facts.formulas}
    adjacency = {key: [] for key in nodes}
    single_cells = {
        (ref.sheet_name.casefold(), ref.range.replace("$", "").upper()): key
        for key, ref in nodes.items()
    }
    index = None
    for edge in result.edges:
        if edge.target:
            target_range = edge.target.range.replace("$", "").upper()
            if ":" not in target_range:
                key = single_cells.get((edge.target.sheet_name.casefold(), target_range))
                if key is not None:
                    adjacency[edge.dependent.key].append(key)
            else:
                if index is None:
                    index = _FormulaIndex(nodes)
                adjacency[edge.dependent.key].extend(index.matches(edge.target))
    visited, active, reported = set(), set(), set()
    for start in nodes:
        if start in visited:
            continue
        stack = [(start, iter(adjacency[start]))]
        active.add(start)
        while stack:
            node, children = stack[-1]
            child = next(children, None)
            if child is None:
                visited.add(node)
                active.remove(node)
                stack.pop()
            elif child in active:
                path = [item[0] for item in stack]
                cycle = path[path.index(child) :]
                identity = frozenset(cycle)
                if identity not in reported:
                    reported.add(identity)
                    result.diagnostics.append(
                        ReferenceDiagnostic(
                            "circular_reference",
                            " -> ".join([*cycle, child]),
                            [nodes[key] for key in cycle],
                        )
                    )
            elif child not in visited:
                active.add(child)
                stack.append((child, iter(adjacency[child])))
    return result
