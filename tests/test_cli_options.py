import json

import pytest

from langparse.cli import main


@pytest.mark.parametrize(
    ("options", "hint"),
    [
        (["--batch", "--output", "out.md"], "--output-dir"),
        (["--output-dir", "out"], "--batch"),
        (["--batch", "--metrics"], "--output-dir"),
        (["--batch", "--skip-existing"], "--output-dir"),
        (["--batch", "--max-workers", "0"], "at least 1"),
        (["--chunk-profile", "analysis"], "requires --chunk"),
        (["--format", "csv"], "workbook-json"),
        (["--list"], "--batch"),
        (["--ocr-fallback", "bogus"], "invalid choice"),
    ],
)
def test_invalid_options_fail_before_opening_input(options, hint, capsys):
    with pytest.raises(SystemExit) as error:
        main(["parse", "missing.txt", *options])
    assert error.value.code == 2
    assert hint in capsys.readouterr().err


def test_infer_json_unless_format_is_explicit(tmp_path):
    source = tmp_path / "notes.txt"
    source.write_text("hello", encoding="utf-8")
    output = tmp_path / "notes.JSON"
    args = ["parse", str(source), "--output", str(output)]
    assert main(args) == 0
    assert json.loads(output.read_text())["markdown_content"] == "hello"
    assert main([*args, "--format", "markdown"]) == 0
    assert output.read_text() == "hello"


def test_list_previews_batch_selection_without_parsing(tmp_path, capsys):
    (tmp_path / "a.md").write_text("# a", encoding="utf-8")
    (tmp_path / "b.txt").write_text("b", encoding="utf-8")
    nested = tmp_path / "sub"
    nested.mkdir()
    (nested / "c.md").write_text("# c", encoding="utf-8")
    args = ["parse", str(tmp_path), "--batch", "--list", "--recursive", "--exclude", "*.txt"]
    assert main(args) == 0
    assert capsys.readouterr().out.splitlines() == [str(tmp_path / "a.md"), str(nested / "c.md")]


def test_list_skips_nested_output_directory(tmp_path, capsys):
    (tmp_path / "a.md").write_text("# a", encoding="utf-8")
    out = tmp_path / "out"
    out.mkdir()
    (out / "a.md").write_text("previous output", encoding="utf-8")
    args = ["parse", str(tmp_path), "--batch", "--list", "--recursive", "--output-dir", str(out)]
    assert main(args) == 0
    assert capsys.readouterr().out.splitlines() == [str(tmp_path / "a.md")]


def test_list_reports_empty_selection(tmp_path, capsys):
    (tmp_path / "image.png").write_bytes(b"png")
    assert main(["parse", str(tmp_path), "--batch", "--list"]) == 1
    assert "no supported input files" in capsys.readouterr().err
