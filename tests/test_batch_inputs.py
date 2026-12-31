from pathlib import Path

from langparse.services.batch_service import BatchParseService


def test_recursive_globs_filter_relative_paths_and_basenames(tmp_path):
    for name in ["a.txt", "b.md", "sub/c.txt", "sub/d.md", "sub/deep/e.txt", "temp.bin"]:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name)

    service = BatchParseService()
    assert service.expand_inputs(tmp_path) == [tmp_path / "a.txt", tmp_path / "b.md"]
    assert service.expand_inputs(
        tmp_path, recursive=True, include=["**/*.txt", "sub/*.md"], exclude=["c.*", "sub/deep/**"]
    ) == [tmp_path / "a.txt", tmp_path / "sub/d.md"]
    assert service.expand_inputs(tmp_path, recursive=True, include="sub/*.txt") == [
        tmp_path / "sub/c.txt"
    ]
    assert service.expand_inputs(tmp_path / "temp.bin") == [tmp_path / "temp.bin"]


def test_recursive_batch_skips_output_loops_and_overlapping_sources(tmp_path):
    folder = tmp_path / "sub"
    folder.mkdir()
    source = folder / "example.txt"
    source.write_text("hello")
    output = folder / "results"
    output.mkdir()
    previous = output / "old.md"
    previous.write_text("old output")
    (folder / "loop").symlink_to(tmp_path, target_is_directory=True)
    (folder / "prior.md").symlink_to(previous)
    (folder / "skip.txt").write_text("excluded")
    service = BatchParseService()
    for _ in range(2):
        result = service.run(
            [tmp_path, folder, source], recursive=True, exclude="skip.*", output_dir=output
        )
        assert [Path(item.source) for item in result.items] == [source]
        assert result.success_count == 1
