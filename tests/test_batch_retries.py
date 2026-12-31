import json
from urllib.error import HTTPError

import pytest

from langparse.cli import main
from langparse.services.batch_service import BatchParseService
from langparse.services.parse_service import ParseService


@pytest.mark.parametrize(
    ("failure", "attempts", "status"),
    [
        (TimeoutError(), 2, "success"),
        (ConnectionRefusedError(), 2, "success"),
        (HTTPError("local", 503, "busy", {}, None), 2, "success"),
        (HTTPError("local", 401, "denied", {}, None), 1, "failed"),
        (ImportError("missing"), 1, "failed"),
        (ValueError("bad input"), 1, "failed"),
    ],
)
def test_retry_only_transient_failures(tmp_path, monkeypatch, failure, attempts, status):
    monkeypatch.setattr("langparse.services.batch_service.time.sleep", lambda _: None)
    source = tmp_path / "input.txt"
    source.write_text("ready")
    calls = []
    events = []

    class Parser(ParseService):
        def parse_result(self, path, **kwargs):
            calls.append(path)
            if len(calls) == 1:
                raise failure
            return super().parse_result(path, **kwargs)

    result = BatchParseService(Parser()).run(
        source, output_dir=None, retries=2, progress_callback=events.append
    )
    item = result.items[0]
    assert item.status == status and item.attempts == len(calls) == attempts
    assert result.summary["retry_count"] == attempts - 1
    assert sum(e.phase == "retry" for e in events) == attempts - 1
    assert sum(e.phase == "batch_item" for e in events) == 1


def test_retry_limit_and_fail_fast(tmp_path, monkeypatch):
    monkeypatch.setattr("langparse.services.batch_service.time.sleep", lambda _: None)
    source = tmp_path / "input.txt"
    source.touch()
    calls = []

    class Parser(ParseService):
        def parse_result(self, path, **kwargs):
            calls.append(path)
            raise TimeoutError("busy")

    service = BatchParseService(Parser())
    assert service.run(source, output_dir=None).items[0].attempts == 1
    with pytest.raises(TimeoutError):
        service.run(source, output_dir=None, retries=2, fail_fast=True)
    assert len(calls) == 4


def test_cli_recursive_filter_summary_and_retries(tmp_path, capsys):
    sub = tmp_path / "sub"
    sub.mkdir()
    for name in ["input.txt", "ignore.txt", "other.md"]:
        (sub / name).write_text("hello")
    out = tmp_path / "out"
    args = [
        "parse",
        str(tmp_path),
        "--batch",
        "--recursive",
        "--include",
        "*.txt",
        "--exclude",
        "ignore.*",
        "--retries",
        "1",
        "--summary",
        "--output-dir",
        str(out),
    ]
    assert main(args) == 0
    captured = capsys.readouterr()
    report = json.loads((out / "batch-results.jsonl").read_text())
    assert not captured.out
    assert report["quality"] == json.loads(captured.err)
    assert report["quality"]["filename"] == "input.txt"
    assert report["attempts"] == 1
    assert (out / "input.md").read_text() == "hello"


def test_docx_summary_keeps_stdout_separate(sample_docx_file, capsys):
    assert main(["parse", str(sample_docx_file), "--summary", "--format", "json"]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.err)["page_count"] is None
    assert json.loads(captured.out)["engine"] == "docx"
