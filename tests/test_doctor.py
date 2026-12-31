import argparse
import json

import pytest

from langparse import doctor


def inspect(capsys, *options):
    parser = argparse.ArgumentParser()
    doctor.add_parser(parser.add_subparsers())
    code = doctor.run(parser.parse_args(["doctor", "--json", *options]))
    report = json.loads(capsys.readouterr().out)
    assert report["offline"]
    return code, report["checks"]


def test_overview_never_requires_optional_engines(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(doctor, "find_spec", lambda _: None)
    monkeypatch.setattr(doctor.settings, "resolve_engine_config", lambda *_: {})
    root = tmp_path / "missing"
    code, checks = inspect(capsys, "--model-dir", str(root), "--dtocr-dir", str(root))
    assert code == 0
    assert {row["name"] for row in checks if row["ok"]} == {"txt", "md"}
    assert not root.exists()
    code, checks = inspect(capsys, "--format", "csv")
    assert code == 1
    assert 'pip install "langparse[excel]"' in checks[0]["issues"][0]


def test_native_pdf_does_not_require_ocr(monkeypatch, capsys):
    monkeypatch.setattr(
        doctor, "find_spec", lambda name: object() if name == "pdfplumber" else None
    )
    assert inspect(capsys, "--format", "pdf")[0] == 0
    assert inspect(capsys, "--format", "ocr")[0] == 1
    with pytest.raises(ValueError, match="only"):
        inspect(capsys, "--format", "txt", "--engine", "simple")


def test_dtocr_checks_both_model_sets_without_starting_server(monkeypatch, tmp_path, capsys):
    from langparse.engines.pdf.paddle_models import FILES
    from langparse.engines.pdf.paddle_runtime import _MODELS

    monkeypatch.setattr(doctor, "find_spec", lambda _: object())
    monkeypatch.setattr(doctor.settings, "resolve_engine_config", lambda *_: {})
    monkeypatch.setattr(doctor.shutil, "which", lambda _: "llama-server")
    for directory in _MODELS.values():
        (tmp_path / directory).mkdir()
        for name in FILES:
            (tmp_path / directory / name).write_bytes(b"test")
    args = ["--engine", "dtocr", "--model-dir", str(tmp_path), "--dtocr-dir", str(tmp_path)]
    code, checks = inspect(capsys, *args)
    assert code == 1
    assert len(checks[0]["issues"]) == 2
    for file in ("DT-OCR-1.0-Q8_0.gguf", "mmproj-DT-OCR-1.0-f16.gguf"):
        (tmp_path / file).write_bytes(b"test")
    assert inspect(capsys, *args)[0] == 0
    (tmp_path / directory / name).write_bytes(b"")
    assert inspect(capsys, *args)[0] == 1


def test_pdf_check_guides_scanned_pdf_setup(monkeypatch, capsys):
    monkeypatch.setattr(
        doctor, "find_spec", lambda name: object() if name == "pdfplumber" else None
    )
    code, checks = inspect(capsys, "--format", "pdf")
    assert code == 0
    assert 'pip install "langparse[ocr]"' in str(checks[0]["notes"])
    monkeypatch.setattr(doctor, "find_spec", lambda _: object())
    code, checks = inspect(capsys, "--format", "pdf")
    assert code == 0
    assert "ocr, paddle, deepdoc" in str(checks[0]["notes"])


def test_remote_mineru_needs_no_local_install_and_redacts_url(monkeypatch, capsys):
    monkeypatch.setattr(
        doctor.settings, "resolve_engine_config", lambda *_: {"api_url": "https://secret.invalid"}
    )
    code, checks = inspect(capsys, "--engine", "mineru")
    assert code == 0
    assert "secret" not in str(checks)
    assert "not tested" in str(checks)
