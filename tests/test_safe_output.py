from __future__ import annotations

import pytest

from langparse.services.safe_output import atomic_write_text, validate_destinations


@pytest.mark.parametrize("alias", ["same", "symlink", "hardlink"])
def test_reject_alias_of_another_input_or_output(tmp_path, alias):
    source = tmp_path / "source.md"
    source.write_text("original", encoding="utf-8")
    target = tmp_path / "target.md"
    if alias == "symlink":
        target.symlink_to(source)
    elif alias == "hardlink":
        target.hardlink_to(source)
    else:
        target = source

    with pytest.raises(ValueError, match="overwrite input"):
        validate_destinations([tmp_path / "first.txt", source], [target])
    with pytest.raises(ValueError, match="collide"):
        validate_destinations([], [source, target])


def test_detect_conflicts_before_new_outputs_exist(tmp_path):
    link = tmp_path / "alias"
    link.symlink_to(tmp_path, target_is_directory=True)
    output = tmp_path / "new.md"
    with pytest.raises(ValueError, match="collide"):
        validate_destinations([], [output, link / "new.md"])
    with pytest.raises(ValueError, match="directory"):
        validate_destinations([], [output / "nested.md", output])
    assert not output.exists()


def test_atomic_write_preserves_previous_output_and_cleans_up_on_failure(tmp_path):
    output = tmp_path / "results" / "report.md"
    assert atomic_write_text(output, "第一版") == output
    with pytest.raises(UnicodeEncodeError):
        atomic_write_text(output, "incomplete\ud800")
    assert output.read_text(encoding="utf-8") == "第一版"
    assert list(output.parent.iterdir()) == [output]
    atomic_write_text(output, "第二版")
    assert output.read_text(encoding="utf-8") == "第二版"
