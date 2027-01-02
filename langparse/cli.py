from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from langparse import __version__, completion, doctor
from langparse.chunkers.registry import available_chunkers
from langparse.errors import classify_exception
from langparse.progress import ProgressEvent
from langparse.services.batch_inputs import select_inputs
from langparse.services.batch_service import BatchParseService
from langparse.services.benchmark_service import BenchmarkService
from langparse.services.parse_service import ParseService
from langparse.services.safe_output import validate_destinations
from langparse.types import ParsedDocumentResult


def build_parser():
    parser = argparse.ArgumentParser(
        prog="langparse",
        description="Parse documents and evaluate parsing quality.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    doctor.add_parser(subparsers)
    completion.add_parser(subparsers)
    parse_cmd = subparsers.add_parser(
        "parse",
        help="parse one document or a batch of documents",
    )
    parse_cmd.usage = "%(prog)s [options] INPUT [INPUT ...]"
    parse_cmd.add_argument("inputs", nargs="+", help="one file, or files/directories with --batch")
    parse_cmd.add_argument(
        "--format",
        choices=["markdown", "json", "jsonl", "workbook-json"],
        help="infer .json/.jsonl, otherwise Markdown. Batch JSON on stdout is an array",
    )
    parse_cmd.add_argument("--output", help="write a single result to FILE instead of stdout")
    parse_cmd.add_argument("--progress", action="store_true", help="write progress to stderr")
    parse_cmd.add_argument(
        "--strict", action="store_true", help="exit 1 after writing any partial results"
    )

    parse_cmd.add_argument(
        "--summary",
        action="store_true",
        help="write a JSON quality summary per parsed document to stderr",
    )

    batch = parse_cmd.add_argument_group("Batch processing")
    batch.add_argument(
        "--batch", action="store_true", help="process files or directories (shallow by default)"
    )
    batch.add_argument("--recursive", action="store_true", help="scan subdirectories")
    batch.add_argument(
        "--include",
        action="append",
        metavar="GLOB",
        help="select names or relative paths (repeatable)",
    )
    batch.add_argument(
        "--exclude", action="append", metavar="GLOB", help="exclude matching files (repeatable)"
    )
    batch.add_argument(
        "--retries", type=int, help="extra attempts on temporary parse errors (default: 0)"
    )
    batch.add_argument(
        "--list", action="store_true", help="print selected files and exit without parsing"
    )
    batch.add_argument("--output-dir", help="save outputs and reports in this directory")
    batch.add_argument("--max-workers", type=int, help="number of concurrent workers")
    batch.add_argument(
        "--skip-existing",
        action="store_true",
        help="reuse verified complete results from the previous batch",
    )
    batch.add_argument(
        "--metrics", action="store_true", help="include metrics in reports in --output-dir"
    )

    chunks = parse_cmd.add_argument_group("Chunking")
    chunks.add_argument(
        "--chunk",
        action="store_true",
        help="semantically chunk the parsed document and include chunks in the output",
    )
    chunks.add_argument(
        "--chunk-profile",
        choices=["retrieval", "analysis"],
        help="choose retrieval-oriented or analysis-oriented chunks",
    )
    chunks.add_argument(
        "--chunk-strategy", choices=available_chunkers(), help="choose a splitting strategy"
    )
    chunks.add_argument(
        "--chunk-size",
        type=int,
        help="strategy size budget (lexical tokens for fixed-token, characters otherwise)",
    )
    chunks.add_argument("--chunk-overlap", type=int, help="overlap between consecutive chunks")

    workbook = parse_cmd.add_argument_group("Excel model assistance")
    workbook.add_argument(
        "--model",
        nargs="?",
        const="",
        help="enable model-assisted parsing (reads OPENAI_MODEL from env if model name omitted)",
    )
    workbook.add_argument("--base-url", help="override OPENAI_BASE_URL")
    workbook.add_argument(
        "--disambiguation",
        choices=["off", "auto", "required"],
        help="workbook ambiguity resolution mode",
    )

    pdf = parse_cmd.add_argument_group("PDF and OCR")
    pdf.add_argument("--engine", help="simple (default), paddle, dtocr, deepdoc or mineru")
    pdf.add_argument("--device", help="inference device, e.g. cpu")
    pdf.add_argument("--model-dir", help="local model directory")
    pdf.add_argument(
        "--model-policy",
        choices=["download_if_missing", "require_existing"],
        help="use require_existing to prevent model downloads",
    )
    pdf.add_argument("--dtocr-dir", help="Directory of local DT-OCR GGUF files")
    pdf.add_argument("--dtocr-endpoint", help="Loopback llama-server URL")
    pdf.add_argument(
        "--ocr-fallback",
        choices=["dtocr", "off"],
        help="Review Paddle OCR regions (default: auto when local DT-OCR is ready)",
    )

    mineru = parse_cmd.add_argument_group("MinerU runtime and API")
    mineru.add_argument("--download-dir", help="model download directory")
    mineru.add_argument("--api-url", help="existing API URL")
    mineru.add_argument("--api-host", help="local API host")
    mineru.add_argument("--api-port", type=int, help="local API port")
    mineru.add_argument("--api-command", help="command to start the API")
    mineru.add_argument("--api-start-timeout", type=float, help="startup timeout in seconds")
    mineru.add_argument("--mineru-request-timeout", type=float, help="request timeout in seconds")
    mineru.add_argument("--mineru-backend", help="inference backend")
    mineru.add_argument("--mineru-server-url", help="backend server URL")
    mineru.add_argument("--model-source", help="source for model downloads")
    mineru.add_argument(
        "--auto-install-runtime", action="store_true", help="allow runtime installation"
    )
    mineru.add_argument("--runtime-package", help="package to install for the local runtime")

    benchmark_cmd = subparsers.add_parser(
        "benchmark",
        help="run the general parsing benchmark",
    )
    benchmark_cmd.add_argument("manifest")
    benchmark_cmd.add_argument("--engine", default=None)
    benchmark_cmd.add_argument("--output-dir", default="reports")
    benchmark_cmd.add_argument("--format", default="json")
    benchmark_cmd.add_argument("--max-workers", type=int, default=1)
    benchmark_cmd.add_argument("--api-url", default=None)
    benchmark_cmd.add_argument("--mineru-request-timeout", type=float, default=None)
    benchmark_cmd.add_argument("--mineru-backend", default=None)
    benchmark_cmd.add_argument("--mineru-server-url", default=None)
    benchmark_cmd.add_argument("--device", default=None)
    benchmark_cmd.add_argument("--model-dir", default=None)
    benchmark_cmd.add_argument("--download-dir", default=None)
    benchmark_cmd.add_argument("--auto-install-runtime", action="store_true")
    benchmark_cmd.add_argument("--runtime-package", default=None)

    eval_cmd = subparsers.add_parser(
        "benchmark-workbook-ambiguity",
        aliases=["eval", "eval-excel"],
        help="evaluate workbook ambiguity handling from a manifest",
        description=(
            "Evaluate deterministic and optional live-model workbook ambiguity handling. "
            "API keys are read from OPENAI_API_KEY, never command-line arguments."
        ),
    )
    eval_cmd.add_argument("manifest")
    eval_cmd.add_argument("--output-dir", default="reports/workbook-ambiguity")
    eval_cmd.add_argument(
        "--no-markdown", action="store_true", help="disable markdown summary output"
    )
    eval_cmd.add_argument(
        "--model",
        nargs="?",
        const="",
        default=None,
        help="enable live model evaluation (reads OPENAI_MODEL from env if name omitted)",
    )
    eval_cmd.add_argument("--base-url", default=None, help="override OPENAI_BASE_URL")

    quality_cmd = subparsers.add_parser(
        "benchmark-workbook-quality",
        aliases=["eval-workbook"],
        help="evaluate complete workbook structure from a versioned manifest",
    )
    quality_cmd.add_argument("manifest")
    quality_cmd.add_argument(
        "--exclude-manifest",
        action="append",
        default=[],
        help="reject workbooks already in this tuning or regression manifest (repeatable)",
    )
    quality_cmd.add_argument("--output-dir", default="reports/workbook-quality")
    quality_cmd.add_argument(
        "--no-markdown", action="store_true", help="disable markdown summary output"
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        return _run(args, parser)
    except Exception as exc:  # noqa: BLE001 - CLI boundary: report, never traceback
        classified = classify_exception(exc)
        print(f"langparse: {classified.error_type.value}: {classified.message}", file=sys.stderr)
        return 2


def _run(args, parser) -> int:
    if args.command == "doctor":
        return doctor.run(args)

    if args.command == "completion":
        return completion.run(args)

    if args.command in ("benchmark-workbook-quality", "eval-workbook"):
        from langparse.services.workbook_quality_benchmark import (
            WorkbookQualityBenchmarkService,
        )

        report = WorkbookQualityBenchmarkService().run(
            args.manifest,
            output_dir=args.output_dir,
            markdown=not args.no_markdown,
            exclude_manifests=args.exclude_manifest,
        )
        print(
            "langparse: workbook quality benchmark completed "
            f"with status={report.summary['status']} ({report.run_digest})"
        )
        return 0 if report.summary["status"] == "passed" else 1

    if args.command in ("benchmark-workbook-ambiguity", "eval", "eval-excel"):
        from langparse.services.workbook_ambiguity_benchmark import (
            WorkbookAmbiguityBenchmarkService,
        )

        report = WorkbookAmbiguityBenchmarkService().run(
            args.manifest,
            output_dir=args.output_dir,
            markdown=not args.no_markdown,
            model=args.model,
            base_url=args.base_url,
        )
        print(f"langparse: workbook ambiguity benchmark completed ({report.run_digest})")
        return 0

    if args.command == "benchmark":
        benchmark_kwargs = {
            key: value
            for key, value in {
                "api_url": args.api_url,
                "request_timeout": args.mineru_request_timeout,
                "backend": args.mineru_backend,
                "server_url": args.mineru_server_url,
                "device": args.device,
                "model_dir": args.model_dir,
                "download_dir": args.download_dir,
                "auto_install_runtime": args.auto_install_runtime,
                "runtime_package": args.runtime_package,
            }.items()
            if value is not None and value is not False
        }
        BenchmarkService().run(
            args.manifest,
            output_dir=args.output_dir,
            engine_name=args.engine,
            fmt=args.format,
            max_workers=args.max_workers,
            **benchmark_kwargs,
        )
        return 0

    if args.command != "parse":
        parser.error(f"Unsupported command: {args.command}")

    batch_options = {
        key: value
        for key, value in {
            "recursive": args.recursive,
            "include": args.include,
            "exclude": args.exclude,
            "retries": args.retries,
        }.items()
        if value is not None and value is not False
    }
    if args.batch:
        if args.retries is not None and args.retries < 0:
            parser.error("--retries cannot be negative")
        if args.output:
            parser.error("--batch uses --output-dir instead of --output")
        if args.max_workers is not None and args.max_workers < 1:
            parser.error("--max-workers must be at least 1")
        if (args.skip_existing or args.metrics) and not args.output_dir:
            parser.error("--skip-existing and --metrics require --output-dir")
    else:
        if args.list:
            parser.error("--list requires --batch")
        if batch_options:
            parser.error("--recursive, --include, --exclude and --retries require --batch")
        if args.output_dir or args.max_workers is not None or args.skip_existing or args.metrics:
            parser.error(
                "--output-dir, --max-workers, --skip-existing and --metrics require --batch. "
                "Use --output FILE for one file."
            )
        if len(args.inputs) != 1 or Path(args.inputs[0]).is_dir():
            parser.error("Use --batch for directories or multiple inputs.")

    if args.list:
        paths = select_inputs(
            args.inputs, args.recursive, args.include, args.exclude, args.output_dir
        )
        for path in paths:
            print(path)
        if not paths:
            print(
                "langparse: no supported input files found. Check filters and --recursive.",
                file=sys.stderr,
            )
            return 1
        return 0

    if args.output:
        validate_destinations(args.inputs, [args.output])
    if args.format is None:
        suffix = Path(args.output).suffix.lower() if args.output else ""
        args.format = {".json": "json", ".jsonl": "jsonl"}.get(suffix, "markdown")
    if args.chunk_profile and not args.chunk:
        parser.error("--chunk-profile requires --chunk")

    service = ParseService()
    engine_name = args.engine or "simple"
    disambiguation_mode = args.disambiguation or ("auto" if args.model is not None else None)
    model_kwargs = {
        key: value
        for key, value in {
            "workbook_disambiguation": disambiguation_mode,
            "model": args.model,
            "base_url": args.base_url,
        }.items()
        if value is not None
    }

    parse_kwargs = {
        key: value
        for key, value in {
            "dtocr_dir": args.dtocr_dir,
            "dtocr_endpoint": args.dtocr_endpoint,
            "ocr_fallback": args.ocr_fallback,
            "device": args.device,
            "model_dir": args.model_dir,
            "download_dir": args.download_dir,
            "api_url": args.api_url,
            "api_host": args.api_host,
            "api_port": args.api_port,
            "api_command": args.api_command,
            "api_start_timeout": args.api_start_timeout,
            "request_timeout": args.mineru_request_timeout,
            "backend": args.mineru_backend,
            "server_url": args.mineru_server_url,
            "model_policy": args.model_policy,
            "model_source": args.model_source,
            "auto_install_runtime": args.auto_install_runtime,
            "runtime_package": args.runtime_package,
            **model_kwargs,
        }.items()
        if value is not None and value is not False
    }
    chunk_kwargs = {"chunk_profile": args.chunk_profile or "retrieval"} if args.chunk else {}
    if any(
        value is not None for value in (args.chunk_strategy, args.chunk_size, args.chunk_overlap)
    ):
        if not args.chunk:
            parser.error("chunk strategy/size/overlap options require --chunk")
        chunk_kwargs["chunk_strategy"] = args.chunk_strategy or "semantic"
        chunk_kwargs["chunk_options"] = {
            key: value
            for key, value in {
                "max_chunk_size": args.chunk_size,
                "overlap": args.chunk_overlap,
            }.items()
            if value is not None
        }
    if args.progress:
        parse_kwargs["progress_callback"] = _print_progress

    incomplete = False

    def report_quality(summary: dict) -> None:
        nonlocal incomplete
        status = summary["status"]
        if args.summary:
            print(json.dumps(summary, ensure_ascii=False), file=sys.stderr)
        elif status in {"partial", "failed"}:
            issues = summary["ocr_issues"]
            details = []
            if issues:
                pages = sorted(map(int, issues))
                reasons = ", ".join(sorted(set(issues.values())))
                details.append(f"OCR issues on pages {pages}: {reasons}.")
            for field in ("suggestions", "errors", "unsupported_features", "warnings"):
                details.extend(summary[field])
            message = " ".join(details[:3]) if details else "See --summary for diagnostics."
            print(f"langparse: {summary['source']!r}: {status}: {message}", file=sys.stderr)
        if status == "failed" or (args.strict and status == "partial"):
            incomplete = True

    if args.batch:
        # One implementation regardless of flags. Without --output-dir the run
        # renders to memory and prints; with it, outputs and reports are written.
        result = BatchParseService().run(
            args.inputs,
            engine_name=engine_name,
            output_dir=args.output_dir,
            fmt=args.format,
            max_workers=args.max_workers,
            skip_existing=args.skip_existing,
            collect_metrics=args.metrics,
            **batch_options,
            chunk=args.chunk,
            **chunk_kwargs,
            **parse_kwargs,
        )
        if args.output_dir is None and args.format in {"json", "workbook-json"}:
            print("[" + ",\n".join(result.rendered_outputs) + "]")
        else:
            for rendered in result.rendered_outputs:
                print(rendered)
        if result.summary.get("total_files") == 0:
            print(
                "langparse: no supported input files found. Check filters and --recursive.",
                file=sys.stderr,
            )
            return 1
        for item in result.items:
            if item.quality is not None:
                report_quality(item.quality)
            if item.status == "failed":
                print(f"langparse: {item.source!r}: {item.error_message}", file=sys.stderr)
        return 1 if result.failed_count or incomplete else 0

    def report_result(parsed: ParsedDocumentResult) -> None:
        report_quality(parsed.summary())

    rendered = service.parse_output(
        args.inputs[0],
        result_callback=report_result,
        engine_name=engine_name,
        fmt=args.format,
        chunk=args.chunk,
        **chunk_kwargs,
        **parse_kwargs,
    )

    if args.output:
        service.write_output(rendered, Path(args.output))
    else:
        print(rendered)

    return int(incomplete)


def _print_progress(event: ProgressEvent) -> None:
    counts = ""
    if event.completed_units is not None:
        total = event.total_units if event.total_units is not None else "?"
        counts = f" {event.completed_units}/{total} {event.unit or ''}"
    percent = f" {event.percent:.0f}%" if event.percent is not None else ""
    # Escape embedded line breaks/control characters from untrusted filenames/messages.
    source = repr(event.source) if event.source else "batch"
    message = f" {event.message!r}" if event.message else ""
    print(
        f"langparse: {source} {event.phase} {event.state}{counts}{percent}{message}",
        file=sys.stderr,
        flush=True,
    )


if __name__ == "__main__":
    raise SystemExit(main())
