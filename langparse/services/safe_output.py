"""Check the entire output plan before writing, then publish each file atomically."""

from __future__ import annotations

import os
import stat
from collections.abc import Iterable
from pathlib import Path
from tempfile import NamedTemporaryFile


def _identity(path: Path) -> tuple[int, int] | Path:
    """Existing hard links share an inode. Future files may share a symlinked parent."""
    try:
        info = path.stat()
    except FileNotFoundError:
        return path.resolve()
    return info.st_dev, info.st_ino


def validate_destinations(
    sources: Iterable[str | Path], destinations: Iterable[str | Path]
) -> None:
    """Reject source aliases and conflicting output paths before starting any writes."""
    inputs = {_identity(Path(source)): source for source in sources}
    outputs: dict[tuple[int, int] | Path, Path] = {}
    resolved: set[Path] = set()
    for destination in destinations:
        path = Path(destination)
        key = _identity(path)
        if key in inputs:
            raise ValueError(f"Output {path} would overwrite input file {inputs[key]}.")
        if key in outputs:
            raise ValueError(f"Output paths collide: {outputs[key]} and {path}.")
        outputs[key] = path
        resolved.add(path.resolve())

    for path in resolved:
        for parent in path.parents:
            if parent in resolved:
                raise ValueError(f"Output {parent} cannot also be a directory for {path}.")


def atomic_write_text(path: str | Path, content: str) -> Path:
    """Publish complete UTF-8 output without truncating an existing file on failure."""
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        mode = destination.stat().st_mode
    except FileNotFoundError:
        mode = None
    if mode is not None and not stat.S_ISREG(mode):
        raise ValueError(f"Output must be a regular file: {destination}.")

    stream = NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=destination.parent, delete=False, newline=""
    )
    temporary = Path(stream.name)
    try:
        with stream:
            stream.write(content)
        if mode is not None:
            temporary.chmod(mode & 0o777)
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination
