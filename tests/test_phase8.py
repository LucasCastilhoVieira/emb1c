from __future__ import annotations

import json
from pathlib import Path

import yaml
from typer.testing import CliRunner

from emb1c.cli import app
from emb1c.infrastructure.agents_sync import PROTOCOL_BLOCK

runner = CliRunner()


def _init(tmp_path: Path, monkeypatch, **config: object) -> None:
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0
    if config:
        path = tmp_path / ".emb1c" / "config.yaml"
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        data.update(config)
        path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def test_check_without_configured_checks_says_so(tmp_path: Path, monkeypatch) -> None:
    _init(tmp_path, monkeypatch)
    res = runner.invoke(app, ["check", "--json"])
    assert res.exit_code == 0
    payload = json.loads(res.output)
    assert payload["checks"] == 0
    assert "No checks configured" in payload["message"]


def test_check_passes_and_reports_root(tmp_path: Path, monkeypatch) -> None:
    _init(tmp_path, monkeypatch, checks=['python -c "print(1)"', 'python -c "print(2)"'])
    res = runner.invoke(app, ["check", "--json"])
    assert res.exit_code == 0, res.output
    payload = json.loads(res.output)
    assert payload["ok"] is True
    assert payload["checks"] == 2
    assert payload["root"] == str(tmp_path.resolve())


def test_check_fails_with_exit_code_and_lists_failed_commands(
    tmp_path: Path, monkeypatch
) -> None:
    failing = 'python -c "import sys; sys.stderr.write(\'boom\'); sys.exit(3)"'
    _init(tmp_path, monkeypatch, checks=['python -c "print(1)"', failing])
    res = runner.invoke(app, ["check", "--json"])
    assert res.exit_code == 1
    payload = json.loads(res.output)
    assert payload["ok"] is False
    assert payload["failed_checks"] == [failing]
    assert any("boom" in r for r in payload["reasons"])


def test_check_timeout_counts_as_failure(tmp_path: Path, monkeypatch) -> None:
    _init(
        tmp_path,
        monkeypatch,
        checks=['python -c "import time; time.sleep(30)"'],
        check_timeout=1,
    )
    res = runner.invoke(app, ["check", "--json"])
    assert res.exit_code == 1
    assert any("timed out after 1s" in r for r in json.loads(res.output)["reasons"])


def test_check_does_not_touch_plans(tmp_path: Path, monkeypatch) -> None:
    _init(tmp_path, monkeypatch, checks=['python -c "print(1)"'])
    assert runner.invoke(app, ["plan", "create", "P", "--slug", "p"]).exit_code == 0
    assert runner.invoke(app, ["plan", "add-task", "A", "--plan", "p"]).exit_code == 0
    plan_path = tmp_path / ".emb1c" / "plans" / "p" / "plan.json"
    before = plan_path.read_text(encoding="utf-8")
    assert runner.invoke(app, ["check"]).exit_code == 0
    assert plan_path.read_text(encoding="utf-8") == before


def test_brief_reminds_to_run_check_only_when_checks_exist(
    tmp_path: Path, monkeypatch
) -> None:
    _init(tmp_path, monkeypatch)
    (tmp_path / "svc.py").write_text("def create_token():\n    return 1\n", encoding="utf-8")

    without = runner.invoke(app, ["brief", "create token", "--json"])
    assert "emb1c check" not in json.loads(without.output)["content"]

    config = tmp_path / ".emb1c" / "config.yaml"
    data = yaml.safe_load(config.read_text(encoding="utf-8"))
    data["checks"] = ['python -c "print(1)"']
    config.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")

    with_checks = runner.invoke(app, ["brief", "create token", "--json"])
    assert "before_finishing=run `emb1c check`" in json.loads(with_checks.output)["content"]


def test_agents_protocol_mentions_brief_and_check() -> None:
    assert "emb1c brief" in PROTOCOL_BLOCK
    assert "emb1c check" in PROTOCOL_BLOCK
    assert len(PROTOCOL_BLOCK.splitlines()) <= 6


def test_dot_prefixed_task_files_keep_their_leading_dot(tmp_path: Path, monkeypatch) -> None:
    _init(tmp_path, monkeypatch)
    assert runner.invoke(app, ["plan", "create", "P", "--slug", "p"]).exit_code == 0
    res = runner.invoke(
        app,
        [
            "plan", "add-task", "CI", "--plan", "p",
            "--file", ".github/workflows/ci.yml",
            "--file", "./src/a.py",
            "--file", "././src/b.py",
            "--json",
        ],
    )
    assert res.exit_code == 0, res.output
    assert json.loads(res.output)["files"] == [
        ".github/workflows/ci.yml",
        "src/a.py",
        "src/b.py",
    ]
