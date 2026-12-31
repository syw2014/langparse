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
