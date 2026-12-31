"""Lazy CPU-only PP-StructureV3 setup with managed or explicitly configured local models."""

import os
from pathlib import Path
from threading import Lock

from langparse.engines.pdf.paddle_models import FILES, ensure_models, model_root

# PP-StructureV3 has a second OCR pipeline inside table recognition. It loads
# its line classifier even when use_textline_orientation is off for the page.
_MODELS = {
    "text_detection": "PP-OCRv6_small_det",
    "text_recognition": "PP-OCRv6_small_rec",
    "textline_orientation": "PP-LCNet_x1_0_textline_ori",
    "layout_detection": "PP-DocLayout_plus-L",
    "region_detection": "PP-DocBlockLayout",
    "table_classification": "PP-LCNet_x1_0_table_cls",
    "wired_table_structure_recognition": "SLANeXt_wired",
    "wireless_table_structure_recognition": "SLANet_plus",
    "wired_table_cells_detection": "RT-DETR-L_wired_table_cell_det",
    "wireless_table_cells_detection": "RT-DETR-L_wireless_table_cell_det",
    "table_orientation_classify": "PP-LCNet_x1_0_doc_ori",
}
_IMPORT_LOCK = Lock()


def _model_options(model_dir: str | Path | None, *, download: bool = True) -> dict[str, str]:
    root = ensure_models(_MODELS.values(), model_dir) if download else model_root(model_dir)
    options = {}
    missing = []
    for role, name in _MODELS.items():
        path = root / name
        for filename in FILES:
            file = path / filename
            if not file.is_file() or not file.stat().st_size:
                missing.append(f"{name}/{filename}")
        options[f"{role}_model_name"] = name
        options[f"{role}_model_dir"] = str(path)
    if missing:
        raise FileNotFoundError(
            f"Missing or empty Paddle model files under {root}: {', '.join(missing)}"
        )
    return options


def create_pipeline(
    model_dir: str | Path | None, cpu_threads: int, model_policy: str = "download_if_missing"
):
    """Construct the offline pipeline. Do not import Paddle for other engines."""
    if isinstance(cpu_threads, bool) or not isinstance(cpu_threads, int) or cpu_threads < 1:
        raise ValueError("cpu_threads must be a positive integer.")
    if model_policy not in {"download_if_missing", "require_existing"}:
        raise ValueError(f"Unsupported Paddle model_policy: {model_policy}")
    options = (
        _model_options(model_dir, download=False) if model_policy == "require_existing" else None
    )
    # PaddleX reads this flag at import time, before it sees the local paths.
    with _IMPORT_LOCK:
        key = "PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"
        previous = os.environ.get(key)
        os.environ[key] = "True"
        try:
            import paddle  # noqa: F401
            from paddleocr import PPStructureV3
        except ImportError as exc:
            raise ImportError(
                'Paddle CPU parsing requires `pip install "langparse[paddle]"`.'
            ) from exc
        finally:
            if previous is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = previous

    if options is None:
        options = _model_options(model_dir)
    return PPStructureV3(
        device="cpu",
        cpu_threads=cpu_threads,
        enable_mkldnn=False,
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
        use_table_recognition=True,
        use_formula_recognition=False,
        use_chart_recognition=False,
        use_seal_recognition=False,
        use_region_detection=True,
        **options,
    )
