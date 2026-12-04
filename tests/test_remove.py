from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from emb1c.cli import app

runner = CliRunner()


def test_remove_after_init_cleans_everything(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0
    res = runner.invoke(app, ["remove", "--yes", "--plain"])
    assert res.exit_code == 0, res.output
    assert not (tmp_path / ".emb1c").exists()
    assert not (tmp_path / "AGENTS.md").exists()
    assert not (tmp_path / ".gitignore").exists()


def test_remove_keeps_user_content(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "AGENTS.md").write_text("# Mine\nkeep me\n", encoding="utf-8")
    (tmp_path / ".gitignore").write_text("node_modules/\n", encoding="utf-8")
    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0
    assert runner.invoke(app, ["remove", "--yes", "--plain"]).exit_code == 0
    assert (tmp_path / "AGENTS.md").read_text(encoding="utf-8") == "# Mine\nkeep me\n"
    assert (tmp_path / ".gitignore").read_text(encoding="utf-8") == "node_modules/\n"


def test_remove_asks_confirmation(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0
    res = runner.invoke(app, ["remove", "--plain"], input="n\n")
    assert res.exit_code != 0
    assert (tmp_path / ".emb1c").is_dir()


def test_remove_without_init_is_harmless(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    res = runner.invoke(app, ["remove", "--yes", "--plain"])
    assert res.exit_code == 0, res.output
