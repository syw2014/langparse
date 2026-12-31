import json

import pytest

from langparse.cli import main
from langparse.services.batch_service import BatchParseService


def test_reuse_checks_input_settings_version_and_output(tmp_path, monkeypatch):
    source = tmp_path / "a.txt"
    source.write_text("one")
    output = tmp_path / "out"

    def run(**options):
        result = BatchParseService().run([source], output_dir=output, skip_existing=True, **options)
        return result.items[0].status

    assert run() == "success"
    assert run() == run() == "skipped"
    source.write_text("two")
    assert run() == "success"
    assert (output / "a.md").read_text() == "two"
    (output / "a.md").write_text("corrupt")
    assert run() == "success"
    assert (output / "a.md").read_text() == "two"
    assert run(chunk=True) == "success"
    assert run(chunk=True) == "skipped"
    monkeypatch.setattr("langparse.services.incremental.__version__", "next")
    assert run(chunk=True) == "success"
    (output / "batch-results.jsonl").write_text("{")
    assert run(chunk=True) == "success"


def test_partial_is_never_reused(tmp_path, monkeypatch):
    from langparse.services.parse_service import ParseService
    from langparse.types import ParseDiagnostics

    class Partial(ParseService):
        def parse_result(self, *args, **kwargs):
            result = super().parse_result(*args, **kwargs)
            result.diagnostics = ParseDiagnostics(status="partial")
            return result

    source = tmp_path / "a.txt"
    source.write_text("input")
    output = tmp_path / "out"
    assert BatchParseService(Partial()).run([source], output_dir=output).partial_count == 1
    assert (
        BatchParseService().run([source], output_dir=output, skip_existing=True).success_count == 1
    )


def test_protect_sources_before_single_or_batch_writes(tmp_path, capsys):
    source = tmp_path / "a.md"
    source.write_text("# original")
    assert main(["parse", str(source), "--output", str(source), "--format", "json"]) == 2
    assert "overwrite input" in capsys.readouterr().err
    other = tmp_path / "b.txt"
    other.write_text("body")
    assert main(["parse", str(tmp_path), "--batch", "--output-dir", str(tmp_path)]) == 2
    assert not (tmp_path / "b.md").exists()
    assert source.read_text() == "# original"


@pytest.mark.parametrize("fmt", ["json", "jsonl"])
def test_batch_stdout_is_machine_readable(tmp_path, capsys, fmt):
    for name in ["b", "a"]:
        (tmp_path / f"{name}.txt").write_text(name + "\n中文")
    assert main(["parse", str(tmp_path), "--batch", "--format", fmt]) == 0
    output = capsys.readouterr().out
    items = json.loads(output) if fmt == "json" else [json.loads(s) for s in output.splitlines()]
    assert [item["markdown_content"] for item in items] == ["a\n中文", "b\n中文"]


def test_empty_batch_warns_without_replacing_previous_report(tmp_path, capsys):
    report = tmp_path / "batch-results.jsonl"
    report.write_text("previous")
    assert main(["parse", str(tmp_path), "--batch", "--output-dir", str(tmp_path)]) == 1
    assert "no supported input" in capsys.readouterr().err
    assert report.read_text() == "previous"
