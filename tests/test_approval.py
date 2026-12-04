from __future__ import annotations

import json
from pathlib import Path

import yaml
from typer.testing import CliRunner

from emb1c.cli import app

runner = CliRunner()


def _init(tmp_path: Path, monkeypatch, require_approval: bool = True) -> None:
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0
    path = tmp_path / ".emb1c" / "config.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data["require_approval"] = require_approval
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def _plan(slug: str = "p1") -> None:
    assert runner.invoke(app, ["plan", "create", "Feature", "--slug", slug]).exit_code == 0
    res = runner.invoke(app, ["plan", "add-task", "Do it", "--plan", slug, "--file", "src/a.py"])
    assert res.exit_code == 0, res.output


def test_default_config_does_not_require_approval(tmp_path: Path, monkeypatch) -> None:
    _init(tmp_path, monkeypatch, require_approval=False)
    _plan()
    res = runner.invoke(app, ["plan", "next", "--claim", "kiro-1", "--plain"])
    assert res.exit_code == 0, res.output


def test_claim_blocked_until_plan_is_approved(tmp_path: Path, monkeypatch) -> None:
    _init(tmp_path, monkeypatch)
    _plan()
    blocked = runner.invoke(app, ["plan", "next", "--claim", "kiro-1", "--plain"])
    assert blocked.exit_code == 1
    assert "plan approve" in blocked.output
    assert "PLAN.md" in blocked.output

    assert runner.invoke(app, ["plan", "approve", "--plain"]).exit_code == 0
    ok = runner.invoke(app, ["plan", "next", "--claim", "kiro-1", "--plain"])
    assert ok.exit_code == 0, ok.output


def test_next_without_claim_is_not_blocked(tmp_path: Path, monkeypatch) -> None:
    _init(tmp_path, monkeypatch)
    _plan()
    assert runner.invoke(app, ["plan", "next", "--plain"]).exit_code == 0


def test_adding_a_task_revokes_approval(tmp_path: Path, monkeypatch) -> None:
    _init(tmp_path, monkeypatch)
    _plan()
    assert runner.invoke(app, ["plan", "approve", "--plain"]).exit_code == 0
    runner.invoke(app, ["plan", "add-task", "Another", "--plan", "p1", "--file", "src/b.py"])
    res = runner.invoke(app, ["plan", "next", "--claim", "kiro-1", "--plain"])
    assert res.exit_code == 1
    assert "not approved" in res.output


def test_approve_empty_plan_fails(tmp_path: Path, monkeypatch) -> None:
    _init(tmp_path, monkeypatch)
    runner.invoke(app, ["plan", "create", "Empty", "--slug", "e"])
    res = runner.invoke(app, ["plan", "approve", "--plan", "e", "--plain"])
    assert res.exit_code == 1
    assert "no tasks" in res.output


def test_review_file_lists_files_and_approval_state(tmp_path: Path, monkeypatch) -> None:
    _init(tmp_path, monkeypatch)
    _plan()
    review = tmp_path / ".emb1c" / "plans" / "p1" / "PLAN.md"
    assert "pending review" in review.read_text(encoding="utf-8")
    assert "`src/a.py`" in review.read_text(encoding="utf-8")
    runner.invoke(app, ["plan", "approve", "--plain"])
    assert "approved (" in review.read_text(encoding="utf-8")
    data = json.loads((tmp_path / ".emb1c" / "plans" / "p1" / "plan.json").read_text("utf-8"))
    assert data["approved"] is True


def test_plan_create_warns_when_require_approval_is_true(tmp_path: Path, monkeypatch) -> None:
    _init(tmp_path, monkeypatch, require_approval=True)
    res = runner.invoke(app, ["plan", "create", "Quick fix", "--quick", "--slug", "q1", "--plain"])
    assert res.exit_code == 0, res.output
    assert "APPROVAL REQUIRED:" in res.output
    assert "emb1c plan approve --plan q1" in res.output


def test_done_blocked_until_plan_is_approved(tmp_path: Path, monkeypatch) -> None:
    _init(tmp_path, monkeypatch, require_approval=True)
    assert (
        runner.invoke(app, ["plan", "create", "Quick fix", "--quick", "--slug", "q1"]).exit_code
        == 0
    )

    blocked = runner.invoke(app, ["done", "01", "--summary", "Finished", "--json"])
    assert blocked.exit_code == 1
    payload = json.loads(blocked.output)
    assert payload["ok"] is False
    assert any("not approved" in r for r in payload["reasons"])

    assert runner.invoke(app, ["plan", "approve", "--plan", "q1"]).exit_code == 0
    ok = runner.invoke(app, ["done", "01", "--summary", "Finished", "--plain"])
    assert ok.exit_code == 0, ok.output
