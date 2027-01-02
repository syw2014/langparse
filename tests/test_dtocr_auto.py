import pytest

from langparse.engines.pdf.paddle import DTOCREngine, PaddleStructureEngine


def test_auto_off_without_local_models(tmp_path):
    assert PaddleStructureEngine(dtocr_dir=str(tmp_path)).use_dt is False


def test_auto_on_when_local_ready(monkeypatch, tmp_path):
    monkeypatch.setattr("langparse.engines.pdf.dtocr_runtime.available", lambda _: True)
    assert PaddleStructureEngine(dtocr_dir=str(tmp_path)).use_dt is True


def test_explicit_off_overrides_ready(monkeypatch, tmp_path):
    monkeypatch.setattr("langparse.engines.pdf.dtocr_runtime.available", lambda _: True)
    assert PaddleStructureEngine(dtocr_dir=str(tmp_path), ocr_fallback="off").use_dt is False


def test_explicit_dtocr_forces_on_without_models(tmp_path):
    assert PaddleStructureEngine(dtocr_dir=str(tmp_path), ocr_fallback="dtocr").use_dt is True


def test_endpoint_enables_auto_without_files(tmp_path):
    engine = PaddleStructureEngine(dtocr_dir=str(tmp_path), dtocr_endpoint="http://127.0.0.1:9")
    assert engine.use_dt is True


def test_invalid_fallback_rejected(tmp_path):
    with pytest.raises(ValueError, match="ocr_fallback"):
        PaddleStructureEngine(dtocr_dir=str(tmp_path), ocr_fallback="yes")


def test_dtocr_engine_unaffected_by_auto(monkeypatch, tmp_path):
    monkeypatch.setattr("langparse.engines.pdf.dtocr_runtime.available", lambda _: False)
    assert DTOCREngine(dtocr_dir=str(tmp_path)).use_dt is True
