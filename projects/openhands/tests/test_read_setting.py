from pathlib import Path

import pytest

from harness.read_setting import main


@pytest.mark.parametrize(
    "line", ["UI_HOST=a.example", 'UI_HOST="a.example"', "UI_HOST=a.example # note"]
)
def test_reads_values_the_way_deploy_does(
    line: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / ".env.host").write_text(line)

    assert main([str(tmp_path), "UI_HOST"]) == 0
    assert capsys.readouterr().out == "a.example\n"


@pytest.mark.parametrize("content", ["", "UI_HOST=\n", 'UI_HOST=""\n'])
def test_names_a_missing_value(
    content: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / ".env.host").write_text(content)

    assert main([str(tmp_path), "UI_HOST"]) == 1
    assert "UI_HOST" in capsys.readouterr().err


def test_reads_the_named_env_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / ".env.host").write_text("UI_HOST=host.example")
    (tmp_path / ".env.k3s").write_text("UI_HOST=k3s.example")

    assert main([str(tmp_path), "UI_HOST", "--env-file", ".env.k3s"]) == 0
    assert capsys.readouterr().out == "k3s.example\n"
