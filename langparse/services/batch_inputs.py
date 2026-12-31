"""Select source files without following directory links or re-reading nested outputs."""

from __future__ import annotations

import os
from collections.abc import Iterable, Sequence
from fnmatch import fnmatch
from functools import cache
from pathlib import Path

from langparse.parsers.registry import is_supported

Patterns = str | Sequence[str] | None


def _patterns(value: Patterns) -> list[tuple[str, ...]]:
    values = [value] if isinstance(value, str) else value or []
    return [Path(pattern).parts for pattern in values]


def _matches(parts: tuple[str, ...], pattern: tuple[str, ...]) -> bool:
    if len(pattern) == 1:
        return fnmatch(parts[-1], pattern[0])

    @cache
    def match(pos: int, index: int) -> bool:
        if index == len(pattern):
            return pos == len(parts)
        if pattern[index] == "**":
            return match(pos, index + 1) or (pos < len(parts) and match(pos + 1, index))
        return (
            pos < len(parts) and fnmatch(parts[pos], pattern[index]) and match(pos + 1, index + 1)
        )

    return match(0, 0)


def _raise_walk_error(error: OSError) -> None:
    raise error


def select_inputs(
    inputs: Iterable[str | Path],
    recursive: bool,
    include: Patterns,
    exclude: Patterns,
    output_dir: str | Path | None,
) -> list[Path]:
    included, excluded = _patterns(include), _patterns(exclude)
    output = Path(output_dir).resolve() if output_dir is not None else None
    sources: dict[tuple[int, int], Path] = {}

    def add(path: Path, relative: Path) -> None:
        if included and not any(_matches(relative.parts, pattern) for pattern in included):
            return
        if any(_matches(relative.parts, pattern) for pattern in excluded):
            return
        info = path.stat()
        sources.setdefault((info.st_dev, info.st_ino), path)

    for item in inputs:
        root = Path(item)
        if not root.exists():
            raise FileNotFoundError(f"File not found: {root}")
        if not root.is_dir():
            # Explicit unsupported files still reach the parser for diagnostics.
            add(root, Path(root.name) if root.is_absolute() else root)
            continue
        nested_output = output if output and root.resolve() in output.parents else None
        for directory, dirs, names in os.walk(root, onerror=_raise_walk_error, followlinks=False):
            parent = Path(directory)
            if not recursive:
                dirs.clear()
            elif nested_output:
                dirs[:] = [name for name in dirs if (parent / name).resolve() != nested_output]
            for name in sorted(names):
                path = parent / name
                if not is_supported(path) or not path.is_file():
                    continue
                if (
                    nested_output
                    and path.is_symlink()
                    and path.resolve().is_relative_to(nested_output)
                ):
                    continue
                add(path, path.relative_to(root))
    return sorted(sources.values())
