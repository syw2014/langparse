from __future__ import annotations

import hashlib
import json
import os
import time
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock

from langparse.engines.pdf.page_integrity import require_complete_pages
from langparse.errors import classify_exception
from langparse.metrics import BatchItemResult, BatchRunResult, collect_parse_metrics
from langparse.parsers.registry import is_supported
from langparse.progress import ProgressCallback, ProgressReporter
from langparse.services.incremental import digest_file, input_key, options_digest, previous_outputs
from langparse.services.output_paths import resolve_output_paths
from langparse.services.parse_service import ParseService
from langparse.services.safe_output import atomic_write_text, validate_destinations
from langparse.workbooks.modeling import WorkbookDisambiguation


class BatchParseService:
    def __init__(self, parse_service: ParseService | None = None):
        self.parse_service = parse_service or ParseService()

    def run(
        self,
        inputs,
        engine_name: str = "simple",
        output_dir="out",
        fmt: str = "markdown",
        max_workers: int | None = None,
        skip_existing: bool = False,
        fail_fast: bool = False,
        collect_metrics: bool = True,
        chunk: bool = False,
        chunk_profile: str | None = None,
        workbook_disambiguation: str | WorkbookDisambiguation | None = None,
        model: str | None = None,
        api_key: str | None = None,
        base_url: str | None = None,
        progress_callback: ProgressCallback | None = None,
        **kwargs,
    ) -> BatchRunResult:
        """Parse a batch, serializing optional callbacks across worker threads."""
        callback_lock = RLock()

        def notify(event):
            with callback_lock:
                progress_callback(event)

        callback = notify if progress_callback is not None else None
        reporter = ProgressReporter("", callback)
        counts = {"completed_units": 0, "total_units": None}
        try:
            return self._run(
                inputs,
                engine_name,
                output_dir,
                fmt,
                max_workers,
                skip_existing,
                fail_fast,
                collect_metrics,
                chunk,
                chunk_profile,
                workbook_disambiguation,
                model,
                api_key,
                base_url,
                callback,
                reporter,
                counts,
                **kwargs,
            )
        except Exception:
            reporter.emit("batch", state="failed", unit="files", **counts)
            raise

    def _run(
        self,
        inputs,
        engine_name,
        output_dir,
        fmt,
        max_workers,
        skip_existing,
        fail_fast,
        collect_metrics,
        chunk,
        chunk_profile,
        workbook_disambiguation,
        model,
        api_key,
        base_url,
        progress_callback,
        reporter,
        counts,
        **kwargs,
    ) -> BatchRunResult:
        # No output directory means render to memory and let the caller print;
        # this is the same code path, not a second implementation.
        output_dir = Path(output_dir) if output_dir is not None else None
        if output_dir is not None:
            output_dir.mkdir(parents=True, exist_ok=True)

        paths = self.expand_inputs(inputs)
        counts["total_units"] = len(paths)
        reporter.emit("batch", unit="files", **counts)
        worker_count = max_workers or min(4, os.cpu_count() or 1)

        # Resolved up front, single-threaded: collision handling relies on shared
        # state and every worker needs a destination nobody else will claim.
        output_paths = [
            output_dir / relative if output_dir is not None else None
            for relative in resolve_output_paths(paths, fmt)
        ]

        previous = {}
        signature = None
        if output_dir is not None:
            report = output_dir / "batch-results.jsonl"
            validate_destinations(paths, [*output_paths, report, output_dir / "batch-summary.json"])
            if skip_existing:
                previous = previous_outputs(report)
            signature = options_digest(
                engine_name,
                kwargs,
                fmt=fmt,
                chunk=chunk,
                chunk_profile=chunk_profile,
                workbook_disambiguation=workbook_disambiguation,
                model=model,
                base_url=base_url,
            )

        engine_kwargs = {
            k: v
            for k, v in kwargs.items()
            if k
            not in (
                "model",
                "api_key",
                "base_url",
                "workbook_disambiguation",
                "disambiguation",
                "chunk_strategy",
                "chunk_options",
                "result_callback",
            )
        }
        engine = self.parse_service.create_engine(engine_name, **engine_kwargs)
        if progress_callback is not None:
            kwargs["progress_callback"] = progress_callback

        job_args = [
            (
                path,
                output_path,
                engine_name,
                engine,
                fmt,
                previous,
                signature,
                fail_fast,
                collect_metrics,
                chunk,
                chunk_profile,
                workbook_disambiguation,
                model,
                api_key,
                base_url,
            )
            for path, output_path in zip(paths, output_paths, strict=True)
        ]

        completion_lock = RLock()

        def run_one(args):
            state = "failed"
            try:
                result = self._run_one(*args, **kwargs)
                state = "completed" if result[0].status == "success" else result[0].status
                return result
            finally:
                with completion_lock:
                    ProgressReporter(args[0], progress_callback).emit("batch_item", state=state)
                    counts["completed_units"] += 1
                    reporter.emit("batch", unit="files", **counts)

        if worker_count == 1:
            results = [run_one(args) for args in job_args]
        else:
            with ThreadPoolExecutor(max_workers=worker_count) as executor:
                futures = [executor.submit(run_one, args) for args in job_args]
                if progress_callback is None:
                    results = [future.result() for future in futures]
                else:
                    indices = {future: index for index, future in enumerate(futures)}
                    results = [None] * len(futures)
                    for future in as_completed(futures):
                        results[indices[future]] = future.result()

        items = [item for item, _ in results]
        result = BatchRunResult(
            items=items,
            summary=self._build_summary(items),
            rendered_outputs=[text for _, text in results if text is not None],
        )
        if output_dir is not None and items:
            self._write_jsonl(output_dir / "batch-results.jsonl", items)
            self._write_json(output_dir / "batch-summary.json", result.summary)
        reporter.emit("batch", state="completed", unit="files", **counts)
        return result

    def expand_inputs(self, inputs) -> list[Path]:
        paths: list[Path] = []
        for item in self._flatten(inputs):
            path = Path(item)
            if not path.exists():
                raise FileNotFoundError(f"File not found: {path}")
            if path.is_dir():
                paths.extend(
                    sorted(
                        child for child in path.iterdir() if child.is_file() and is_supported(child)
                    )
                )
            else:
                paths.append(path)
        return sorted(paths)

    def _run_one(
        self,
        path: Path,
        output_path: Path | None,
        engine_name: str,
        engine,
        fmt: str,
        previous: dict[str, str],
        signature: str | None,
        fail_fast: bool,
        collect_metrics: bool,
        chunk: bool,
        chunk_profile: str | None,
        workbook_disambiguation: str | WorkbookDisambiguation | None,
        model: str | None,
        api_key: str | None,
        base_url: str | None,
        result_callback=None,
        **kwargs,
    ) -> tuple[BatchItemResult, str | None]:
        """Return the report item and, when nothing was written, the rendered text."""
        started_at = self._utc_now()
        start = time.perf_counter()
        try:
            key = input_key(path, signature)
            if (
                key in previous
                and output_path is not None
                and output_path.is_file()
                and digest_file(output_path) == previous[key]
            ):
                return (
                    BatchItemResult(
                        source=str(path),
                        status="skipped",
                        output_path=str(output_path),
                        cache_key=key,
                        output_digest=previous[key],
                        engine=engine_name,
                        started_at=started_at,
                        finished_at=self._utc_now(),
                    ),
                    None,
                )
            workbook_model_kwargs = {
                key: value
                for key, value in {
                    "model": model,
                    "api_key": api_key,
                    "base_url": base_url,
                }.items()
                if value is not None
            }
            parsed = self.parse_service.parse_result(
                path,
                engine_name=engine_name,
                engine=engine,
                chunk=chunk,
                chunk_profile=chunk_profile,
                workbook_disambiguation=workbook_disambiguation,
                **workbook_model_kwargs,
                **kwargs,
            )
            require_complete_pages(parsed)
            diagnostics = parsed.diagnostics
            if diagnostics and diagnostics.status == "failed":
                raise ValueError("; ".join(diagnostics.errors) or "Document diagnostics failed")
            status = "partial" if diagnostics and diagnostics.status == "partial" else "success"
            if result_callback is not None:
                result_callback(parsed)
            chunks = parsed.chunks if chunk else None
            rendered = self.parse_service.render_output(parsed, fmt, chunks=chunks)
            if output_path is not None:
                atomic_write_text(output_path, rendered)
            elapsed = time.perf_counter() - start
            metrics = (
                collect_parse_metrics(parsed, elapsed, chunks=chunks) if collect_metrics else None
            )
            return (
                BatchItemResult(
                    source=str(path),
                    status=status,
                    cache_key=key if status == "success" else None,
                    output_digest=hashlib.sha256(rendered.encode()).hexdigest()
                    if key and status == "success"
                    else None,
                    output_path=str(output_path) if output_path is not None else None,
                    metrics=metrics,
                    engine=engine_name,
                    started_at=started_at,
                    finished_at=self._utc_now(),
                ),
                None if output_path is not None else rendered,
            )
        except Exception as exc:
            if fail_fast:
                raise
            classified = classify_exception(exc)
            return self._failed_item(path, engine_name, classified, started_at), None

    def _failed_item(self, path, engine_name, classified, started_at) -> BatchItemResult:
        return BatchItemResult(
            source=str(path),
            status="failed",
            engine=engine_name,
            error_type=classified.error_type.value,
            error_message=classified.message,
            started_at=started_at,
            finished_at=self._utc_now(),
        )

    def _build_summary(self, items: list[BatchItemResult]) -> dict:
        measured = [item.metrics for item in items if item.metrics is not None]
        total_pages = sum(metrics.page_count for metrics in measured)
        total_elapsed = sum(metrics.elapsed_seconds for metrics in measured)
        return {
            "total_files": len(items),
            "success_count": sum(1 for item in items if item.status == "success"),
            "partial_count": sum(1 for item in items if item.status == "partial"),
            "failed_count": sum(1 for item in items if item.status == "failed"),
            "skipped_count": sum(1 for item in items if item.status == "skipped"),
            "total_pages": total_pages if measured else None,
            "total_elapsed_seconds": round(total_elapsed, 4) if measured else None,
            "average_pages_per_second": round(total_pages / total_elapsed, 4)
            if total_elapsed > 0
            else None,
            "partial_sources": [item.source for item in items if item.status == "partial"],
            "failed_sources": [item.source for item in items if item.status == "failed"],
        }

    def _write_jsonl(self, path: Path, items: list[BatchItemResult]) -> None:
        atomic_write_text(
            path, "".join(json.dumps(asdict(item), ensure_ascii=False) + "\n" for item in items)
        )

    def _write_json(self, path: Path, payload: dict) -> None:
        atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2))

    def _flatten(self, inputs) -> Iterable:
        if isinstance(inputs, (str, Path)):
            yield inputs
            return
        yield from inputs

    def _utc_now(self) -> str:
        return datetime.now(timezone.utc).isoformat()
