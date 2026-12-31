"""Reuse only verified, complete outputs from the preceding batch report."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from langparse import __version__
from langparse.config import settings


def digest_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _serialize(value):
    if isinstance(value, Path):
        return str(value)
    raise TypeError("Opaque parser options cannot be cached")


def options_digest(engine: str, options: dict, **parameters) -> str | None:
    options = {
        k: v for k, v in options.items() if k not in {"result_callback", "progress_callback"}
    }
    try:
        encoded = json.dumps(
            [
                __version__,
                engine,
                settings.resolve_engine_config(engine, options),
                parameters,
                os.environ.get("OPENAI_MODEL"),
                os.environ.get("OPENAI_BASE_URL"),
            ],
            sort_keys=True,
            default=_serialize,
        )
    except (TypeError, ValueError):
        return None
    return hashlib.sha256(encoded.encode()).hexdigest()


def input_key(path: Path, options: str | None) -> str | None:
    if not options or not path.is_file():
        return None
    payload = json.dumps([str(path.absolute()), str(path), digest_file(path), options])
    return hashlib.sha256(payload.encode()).hexdigest()


def previous_outputs(report: Path) -> dict[str, str]:
    verified = {}
    try:
        with report.open(encoding="utf-8") as handle:
            for line in handle:
                item = json.loads(line)
                if not isinstance(item, dict) or item.get("status") not in ("success", "skipped"):
                    continue
                key, digest = item.get("cache_key"), item.get("output_digest")
                if isinstance(key, str) and isinstance(digest, str):
                    verified[key] = digest
    except (OSError, ValueError):
        return {}
    return verified
