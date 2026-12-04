from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from emb1c.cli import app
from emb1c.infrastructure.agents_sync import PROTOCOL_BLOCK

runner = CliRunner()


def _context(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0
    source = tmp_path / "src" / "auth.py"
    source.parent.mkdir(parents=True)
    source.write_text("def verify(token):\n    return bool(token)\n", encoding="utf-8")
    add = runner.invoke(
        app,
        [
            "context", "add", "auth-flow", "--summary", "How auth works",
            "--covers", "src/auth.py", "--body", "Tokens are verified in verify().",
        ],
    )
    assert add.exit_code == 0, add.output
    return source


def _status(topic: str = "auth-flow") -> str:
    res = runner.invoke(app, ["context", "show", topic, "--json"])
    return json.loads(res.output)["status"]


def test_refresh_clears_stale_without_touching_the_body(tmp_path: Path, monkeypatch) -> None:
    source = _context(tmp_path, monkeypatch)
    source.write_text("def verify(token):\n    return token is not None\n", encoding="utf-8")
    assert _status() == "STALE"

    res = runner.invoke(app, ["context", "refresh", "auth-flow", "--json"])
    assert res.exit_code == 0, res.output
    payload = json.loads(res.output)
    assert payload["acknowledged_changes"] == ["src/auth.py"]
    assert payload["hashed_files"] == ["src/auth.py"]

    assert _status() == "OK"
    shown = json.loads(runner.invoke(app, ["context", "show", "auth-flow", "--json"]).output)
    assert shown["body"] == "Tokens are verified in verify()."
    assert shown["summary"] == "How auth works"


def test_refresh_on_an_ok_context_is_harmless(tmp_path: Path, monkeypatch) -> None:
    _context(tmp_path, monkeypatch)
    res = runner.invoke(app, ["context", "refresh", "auth-flow", "--json"])
    assert res.exit_code == 0
    assert json.loads(res.output)["acknowledged_changes"] == []
    assert _status() == "OK"


def test_refresh_refuses_when_a_covered_file_is_gone(tmp_path: Path, monkeypatch) -> None:
    source = _context(tmp_path, monkeypatch)
    source.unlink()
    res = runner.invoke(app, ["context", "refresh", "auth-flow", "--json"])
    assert res.exit_code == 1
    assert "no longer exist" in json.loads(res.output)["message"]
    assert _status() == "MISSING"


def test_refresh_requires_covered_files_and_an_existing_topic(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0
    assert runner.invoke(app, ["context", "add", "notes", "--summary", "No covers"]).exit_code == 0
    assert runner.invoke(app, ["context", "refresh", "notes"]).exit_code == 1
    assert runner.invoke(app, ["context", "refresh", "missing-topic"]).exit_code == 1


def test_agents_protocol_mentions_refresh_and_stays_short() -> None:
    assert "emb1c context refresh" in PROTOCOL_BLOCK
    assert len(PROTOCOL_BLOCK.splitlines()) <= 6


def test_pack_counts_agents_md_and_marks_estimates(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0
    big = tmp_path / "src" / "big.py"
    big.parent.mkdir(parents=True)
    big.write_text("".join(f"def f{i}(a, b):\n    return a + b\n\n" for i in range(400)), encoding="utf-8")
    created = runner.invoke(
        app, ["plan", "create", "Big", "--quick", "--slug", "p", "--file", "src/big.py"]
    )
    assert created.exit_code == 0

    with_agents = json.loads(runner.invoke(app, ["pack", "--task", "01", "--json"]).output)
    assert with_agents["estimated"] is True
    assert with_agents["overhead_tokens"] > 0

    (tmp_path / "AGENTS.md").unlink()
    without = json.loads(runner.invoke(app, ["pack", "--task", "01", "--json"]).output)
    assert without["overhead_tokens"] == 0
    assert without["saved_pct"] > with_agents["saved_pct"]

    plain = runner.invoke(app, ["pack", "--task", "01", "--plain"]).output.splitlines()[0]
    assert "overhead_tokens=0" in plain
    assert "estimated=true" in plain
