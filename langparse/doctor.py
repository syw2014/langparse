"""Offline discovery only. Never start an engine or fetch its dependencies."""

from __future__ import annotations

import json
import shutil
from importlib.util import find_spec
from pathlib import Path

from langparse.config import settings

# Module names, not package distribution names. A CSV needs fewer imports than XLS.
_MODULES = {
    "txt": "",
    "md": "",
    "docx": "docx",
    "csv": "pandas tabulate",
    "xls": "pandas xlrd tabulate",
    "xlsx": "openpyxl",
    "excel": "pandas openpyxl xlrd tabulate PIL",
    "pdf": "pdfplumber",
    "ocr": "pdfplumber rapidocr_onnxruntime pypdfium2",
    "paddle": "pdfplumber pypdfium2 paddleocr paddle paddlex",
    "deepdoc": "pdfplumber cv2 onnxruntime pypdf huggingface_hub sklearn shapely pyclipper jieba",
    "mineru": "",
}
_ALIASES = {"xlsm": "xlsx", "doc": "docx", "dtocr": "paddle"}
_ENGINES = ("simple", "paddle", "dtocr", "mineru", "deepdoc")


def add_parser(subparsers):
    parser = subparsers.add_parser("doctor", help="inspect local modules and model files offline")
    parser.add_argument(
        "--format",
        choices=["txt", "md", "doc", "docx", "excel", "csv", "xls", "xlsx", "xlsm", "pdf", "ocr"],
    )
    parser.add_argument("--engine", choices=_ENGINES)
    parser.add_argument("--model-dir", help="local PDF engine model directory")
    parser.add_argument("--dtocr-dir", help="local DT-OCR GGUF directory")
    parser.add_argument("--json", action="store_true", help="print a machine-readable report")
    return parser


def _local_models(engine, args, issues, notes):
    cfg = settings.resolve_engine_config(engine, {})
    root = args.model_dir or cfg.get("model_dir")
    if engine == "mineru":
        from langparse.engines.pdf.mineru_service import MinerUServiceManager

        if cfg.get("api_url"):
            notes.append("Remote MinerU API configured; connectivity not tested.")
            return
        manager = MinerUServiceManager(
            model_dir=root, download_dir=cfg.get("download_dir"), model_policy="require_existing"
        )
        if not manager._command_available(cfg.get("api_command") or "mineru-api"):
            issues.append(
                'Local MinerU command missing. Run pip install "langparse[mineru]" '
                "or configure LANGPARSE_MINERU_API_URL."
            )
        try:
            manager._validate_model_policy()
        except RuntimeError as exc:
            issues.append(str(exc))
        notes.append("Local launcher and model location only. Backend not tested.")
        return

    root = root or cfg.get("download_dir")
    if engine == "deepdoc":
        from langparse.engines.pdf.deepdoc.model_loader import (
            _model_validation_error,
            default_model_dir,
        )

        directory = Path(root).expanduser() if root else default_model_dir()
        notes.append(f"DeepDoc models: {directory}")
        if error := _model_validation_error(directory):
            issues.append(f"{error}. Set --model-dir to a verified DeepDoc model directory.")
        return

    from langparse.engines.pdf.paddle_models import FILES, model_root
    from langparse.engines.pdf.paddle_runtime import _MODELS

    directory = model_root(root)
    notes.append(f"Paddle models: {directory}")
    missing = [
        name
        for name in _MODELS.values()
        if any(_missing_file(directory / name / filename) for filename in FILES)
    ]
    notes.append(f"Complete Paddle model directories: {len(_MODELS) - len(missing)}/{len(_MODELS)}")
    if missing:
        issues.append(
            f"Missing or incomplete Paddle models: {', '.join(missing)}. Check --model-dir."
        )
    from langparse.engines.pdf.dtocr_runtime import available

    auto = (
        engine == "paddle"
        and cfg.get("ocr_fallback") is None
        and available(args.dtocr_dir or cfg.get("dtocr_dir"))
    )
    if engine == "dtocr" or cfg.get("ocr_fallback") == "dtocr" or auto:
        if cfg.get("dtocr_endpoint"):
            notes.append("DT-OCR endpoint configured; connectivity not tested.")
            return
        dt = Path(args.dtocr_dir or cfg.get("dtocr_dir") or "~/.cache/langparse/dtocr").expanduser()
        notes.append(f"DT-OCR models: {dt}")
        if not shutil.which("llama-server"):
            issues.append("Add llama-server to PATH for local DT-OCR.")
        for filename in ("DT-OCR-1.0-Q8_0.gguf", "mmproj-DT-OCR-1.0-f16.gguf"):
            if _missing_file(dt / filename):
                issues.append(f"Missing or empty {filename}. Check --dtocr-dir.")


def _missing_file(path):
    return not path.is_file() or not path.stat().st_size


def _check(name, args):
    key = _ALIASES.get(name, name)
    missing = [module for module in _MODULES[key].split() if find_spec(module) is None]
    issues, notes = [], []
    if name == "doc":
        notes.append("python-docx reads OOXML only. Convert legacy binary .doc files to .docx.")
    if missing:
        extra = "excel" if key in ("csv", "xlsx", "xls") else key
        issues.append(f'Missing {", ".join(missing)}. Run pip install "langparse[{extra}]".')
    if name == "pdf":
        options = [
            label
            for label in ("ocr", "paddle", "deepdoc")
            if all(find_spec(module) is not None for module in _MODULES[label].split())
        ]
        if options:
            notes.append(
                f"Scanned-PDF support installed: {', '.join(options)}. "
                "Check engine models with doctor --engine NAME."
            )
        else:
            notes.append(
                'Scanned PDFs need OCR: pip install "langparse[ocr]" (lightweight), '
                "or [paddle]/[deepdoc] for layout and table structure."
            )
    if name in _ENGINES:
        try:
            _local_models(name, args, issues, notes)
        except OSError as exc:
            issues.append(str(exc))
    return {"name": name, "ok": not issues, "issues": issues, "notes": notes}


def run(args) -> int:
    selected = args.format or args.engine
    if args.engine and args.format not in (None, "pdf", "ocr"):
        raise ValueError("--engine applies only to PDF or OCR checks.")
    if args.engine and args.engine != "simple":
        selected = args.engine
    elif selected == "simple":
        selected = "pdf"
    if args.dtocr_dir and selected and selected not in ("dtocr", "paddle"):
        raise ValueError("--dtocr-dir requires --engine dtocr or paddle.")
    if args.model_dir and selected and selected not in _ENGINES:
        raise ValueError("--model-dir requires --engine paddle, dtocr, deepdoc or mineru.")
    checks = [_check(name, args) for name in ([selected] if selected else [*_MODULES, "dtocr"])]
    if args.json:
        print(json.dumps({"offline": True, "checks": checks}, ensure_ascii=False))
    else:
        print("Offline module and model discovery only. Versions and execution are not tested.")
        for check in checks:
            print(f"{check['name']}: {'ok' if check['ok'] else 'missing or incomplete'}")
            for detail in check["notes"] + check["issues"]:
                print(f"  {detail}")
    return int(bool(selected) and not checks[0]["ok"])
