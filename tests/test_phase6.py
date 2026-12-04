from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from emb1c.cli import app

runner = CliRunner()


def _touch(root: Path, rel: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x = 1\n", encoding="utf-8")


def _scan(tmp_path: Path, monkeypatch, *args: str) -> dict:
    monkeypatch.chdir(tmp_path)
    res = runner.invoke(app, ["scan", "--json", *args])
    assert res.exit_code == 0, res.output
    return json.loads(res.output)


def test_small_project_lists_every_file(tmp_path: Path, monkeypatch) -> None:
    for rel in ("a.py", "src/b.py", "src/deep/c.py"):
        _touch(tmp_path, rel)
    data = _scan(tmp_path, monkeypatch)
    assert data["files"] == ["a.py", "src/b.py", "src/deep/c.py"]
    assert data["directories"] == []
    assert data["truncated"] is False


def test_large_project_is_summarized_and_accounts_for_every_file(
    tmp_path: Path, monkeypatch
) -> None:
    for d in range(30):
        for f in range(5):
            _touch(tmp_path, f"src/pkg{d}/mod{f}.py")
    _touch(tmp_path, "README.md")

    data = _scan(tmp_path, monkeypatch, "--max-files", "12")

    entries = len(data["files"]) + len(data["directories"])
    assert entries <= 12
    assert data["total_files"] == 151
    summarized = sum(d["files"] for d in data["directories"])
    assert len(data["files"]) + summarized == 151
    assert data["truncated"] is True
    assert "README.md" in data["files"]
    assert any(d["more"] and d["dirs"] > 0 for d in data["directories"])


def test_single_file_in_deep_chain_is_listed_with_tiny_budget(
    tmp_path: Path, monkeypatch
) -> None:
    _touch(tmp_path, "a/b/c/only.py")
    data = _scan(tmp_path, monkeypatch, "--max-files", "1")
    assert data["files"] == ["a/b/c/only.py"]
    assert data["directories"] == []


def test_stack_is_detected_from_extensions_without_manifest(
    tmp_path: Path, monkeypatch
) -> None:
    for i in range(5):
        _touch(tmp_path, f"api/m{i}.py")
        _touch(tmp_path, f"web/c{i}.tsx")
    data = _scan(tmp_path, monkeypatch)
    assert set(data["stack"]) == {"Python", "TypeScript"}


def test_stray_files_do_not_create_a_stack_and_generic_is_fallback(
    tmp_path: Path, monkeypatch
) -> None:
    _touch(tmp_path, "tool.py")
    for i in range(30):
        _touch(tmp_path, f"data/f{i}.txt")
    data = _scan(tmp_path, monkeypatch)
    assert data["stack"] == ["Generic"]


def test_manifest_stack_comes_first_and_ignored_dirs_are_skipped(
    tmp_path: Path, monkeypatch
) -> None:
    (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    for i in range(5):
        _touch(tmp_path, f"web/c{i}.ts")
        _touch(tmp_path, f"node_modules/lib/{i}.js")
    data = _scan(tmp_path, monkeypatch)
    assert data["stack"][0] == "Python"
    assert "TypeScript" in data["stack"]
    assert "JavaScript" not in data["stack"]
    assert not any(f.startswith("node_modules") for f in data["files"])


def test_plain_output_marks_summarized_directories(tmp_path: Path, monkeypatch) -> None:
    for d in range(10):
        for f in range(3):
            _touch(tmp_path, f"src/pkg{d}/m{f}.py")
    monkeypatch.chdir(tmp_path)
    res = runner.invoke(app, ["scan", "--plain", "--max-files", "5"])
    assert res.exit_code == 0
    assert "|dirs=" in res.output
    assert "more dirs)|" in res.output
    assert len(res.output.splitlines()) <= 7
