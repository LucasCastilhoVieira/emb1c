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


def test_allow_plan_create_false_blocks_until_authorized(tmp_path: Path, monkeypatch) -> None:
    _init(tmp_path, monkeypatch, require_approval=False)
    cfg_path = tmp_path / ".emb1c" / "config.yaml"
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    cfg["allow_plan_create"] = False
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")

    blocked = runner.invoke(app, ["plan", "create", "Blocked", "--quick", "--slug", "b1", "--plain"])
    assert blocked.exit_code == 1
    assert "allow_plan_create: false" in blocked.output

    ok = runner.invoke(
        app, ["plan", "create", "Allowed", "--quick", "--slug", "b1", "--authorized", "--plain"]
    )
    assert ok.exit_code == 0, ok.output


def test_require_command_approval_blocks_check_and_done_until_approved(
    tmp_path: Path, monkeypatch
) -> None:
    _init(tmp_path, monkeypatch, require_approval=False)
    cfg_path = tmp_path / ".emb1c" / "config.yaml"
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    cfg["checks"] = ['python -c "print(1)"']
    cfg["require_command_approval"] = True
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")

    blocked_check = runner.invoke(app, ["check", "--plain"])
    assert blocked_check.exit_code == 1
    assert "require_command_approval: true" in blocked_check.output

    ok_check = runner.invoke(app, ["check", "--approve-commands", "--plain"])
    assert ok_check.exit_code == 0, ok_check.output

    assert runner.invoke(app, ["plan", "create", "Task", "--quick", "--slug", "cmd"]).exit_code == 0
    blocked_done = runner.invoke(app, ["done", "01", "--summary", "Done", "--plain"])
    assert blocked_done.exit_code == 1
    assert "require_command_approval: true" in blocked_done.output

    ok_done = runner.invoke(app, ["done", "01", "--summary", "Done", "--approve-commands", "--plain"])
    assert ok_done.exit_code == 0, ok_done.output


def test_completed_plans_archive_and_delete(tmp_path: Path, monkeypatch) -> None:
    _init(tmp_path, monkeypatch, require_approval=False)
    cfg_path = tmp_path / ".emb1c" / "config.yaml"
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    cfg["completed_plans"] = "archive"
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")

    assert runner.invoke(app, ["plan", "create", "Arch", "--quick", "--slug", "arch"]).exit_code == 0
    res_arch = runner.invoke(app, ["done", "01", "--summary", "Done", "--plain"])
    assert res_arch.exit_code == 0, res_arch.output
    assert not (tmp_path / ".emb1c" / "plans" / "arch").exists()
    assert (tmp_path / ".emb1c" / "plans" / "_archive" / "arch" / "plan.json").is_file()

    cfg["completed_plans"] = "delete"
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    assert runner.invoke(app, ["plan", "create", "Del", "--quick", "--slug", "del"]).exit_code == 0
    res_del = runner.invoke(app, ["done", "01", "--summary", "Done", "--plain"])
    assert res_del.exit_code == 0, res_del.output
    assert not (tmp_path / ".emb1c" / "plans" / "del").exists()
    assert not (tmp_path / ".emb1c" / "plans" / "_archive" / "del").exists()


def test_allow_plan_create_false_skips_plan_gate_in_check(tmp_path: Path, monkeypatch) -> None:
    import subprocess

    monkeypatch.chdir(tmp_path)
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "dev@example.com"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "Dev"], cwd=tmp_path, check=True)
    for name in ("a.py", "b.py", "c.py"):
        (tmp_path / name).write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "a.py", "b.py", "c.py"], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=tmp_path, check=True, capture_output=True)

    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0
    cfg_path = tmp_path / ".emb1c" / "config.yaml"
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    cfg["allow_plan_create"] = False
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")

    for name in ("a.py", "b.py", "c.py"):
        (tmp_path / name).write_text("x = 2\n", encoding="utf-8")

    res = runner.invoke(app, ["check", "--json"])
    assert res.exit_code == 0, res.output


def test_toggling_require_approval_from_true_to_false_unblocks_existing_plan(
    tmp_path: Path, monkeypatch
) -> None:
    import subprocess

    monkeypatch.chdir(tmp_path)
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "dev@example.com"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "Dev"], cwd=tmp_path, check=True)
    for name in ("a.py", "b.py", "c.py"):
        (tmp_path / name).write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "a.py", "b.py", "c.py"], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=tmp_path, check=True, capture_output=True)

    _init(tmp_path, monkeypatch, require_approval=True)
    assert (
        runner.invoke(
            app,
            [
                "plan", "create", "Toggle", "--quick", "--slug", "tog",
                "--file", "a.py", "--file", "b.py", "--file", "c.py",
            ],
        ).exit_code
        == 0
    )
    assert runner.invoke(app, ["plan", "next", "--claim", "a1", "--plain"]).exit_code == 1

    # Switch require_approval to false without running `plan approve`
    cfg_path = tmp_path / ".emb1c" / "config.yaml"
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    cfg["require_approval"] = False
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")

    for name in ("a.py", "b.py", "c.py"):
        (tmp_path / name).write_text("x = 2\n", encoding="utf-8")

    assert runner.invoke(app, ["plan", "next", "--claim", "a1", "--plain"]).exit_code == 0
    assert runner.invoke(app, ["check", "--json"]).exit_code == 0
    assert runner.invoke(app, ["done", "01", "--summary", "Done", "--plain"]).exit_code == 0
