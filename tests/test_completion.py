import subprocess

import pytest

from langparse.cli import main


def test_bash_completion_covers_subcommands_flags_and_choices(capsys):
    assert main(["completion", "bash"]) == 0
    script = capsys.readouterr().out
    assert "complete -F _langparse langparse" in script
    for token in ("parse", "doctor", "completion", "--batch", "--engine", "--summary"):
        assert token in script
    assert "workbook-json" in script
    assert "require_existing" in script


def test_generated_bash_script_has_valid_syntax(capsys, tmp_path):
    assert main(["completion", "bash"]) == 0
    file = tmp_path / "completion.bash"
    file.write_text(capsys.readouterr().out, encoding="utf-8")
    subprocess.run(["bash", "-n", str(file)], check=True)


def test_zsh_completion_wraps_the_bash_body(capsys):
    assert main(["completion", "zsh"]) == 0
    script = capsys.readouterr().out
    assert script.startswith("#compdef langparse")
    assert "bashcompinit" in script
    assert "complete -F _langparse langparse" in script


def test_unknown_shell_is_rejected():
    with pytest.raises(SystemExit) as error:
        main(["completion", "fish"])
    assert error.value.code == 2
