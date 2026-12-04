from __future__ import annotations

import json
import subprocess
from pathlib import Path

import yaml
from typer.testing import CliRunner

from emb1c.cli import app

runner = CliRunner()


def test_quick_plan_lifecycle(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0

    res = runner.invoke(
        app,
        [
            "plan",
            "create",
            "Date filter on orders",
            "--quick",
            "--slug",
            "orders-filter",
            "--file",
            "src/orders.py",
            "--criteria",
            "Accept start_date and end_date",
            "--json",
        ],
    )
    assert res.exit_code == 0, res.output
    data = json.loads(res.output)
    assert data["mode"] == "quick"
    assert data["tasks"] == 1
    assert (tmp_path / ".emb1c" / "plans" / "orders-filter" / "TASK.md").is_file()

    nxt = runner.invoke(app, ["plan", "next", "--claim", "kiro-1", "--json"])
    assert nxt.exit_code == 0, nxt.output
    nxt_data = json.loads(nxt.output)
    assert nxt_data["id"] == "01"
    assert nxt_data["owner"] == "kiro-1"
    assert nxt_data["role"] == "coder"

    done_res = runner.invoke(
        app, ["done", "01", "--summary", "Added date filter with validation", "--json"]
    )
    assert done_res.exit_code == 0, done_res.output
    assert json.loads(done_res.output)["next_task"] == "NONE"

    handoff = (tmp_path / ".emb1c" / "plans" / "orders-filter" / "handoff.md").read_text(
        encoding="utf-8"
    )
    assert "Added date filter with validation" in handoff
    assert "1/1" in handoff


def test_multi_agent_claim_and_file_conflict_lock(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0
    assert runner.invoke(app, ["plan", "create", "Auth Feature", "--slug", "auth"]).exit_code == 0

    assert (
        runner.invoke(
            app,
            ["plan", "add-task", "Create register endpoint", "--role", "coder", "--file", "backend/auth.py"],
        ).exit_code
        == 0
    )
    assert (
        runner.invoke(
            app,
            ["plan", "add-task", "Create register form", "--role", "coder", "--file", "frontend/Register.tsx"],
        ).exit_code
        == 0
    )
    assert (
        runner.invoke(
            app,
            ["plan", "add-task", "Refactor tokens", "--role", "coder", "--file", "backend/auth.py"],
        ).exit_code
        == 0
    )
    assert (
        runner.invoke(
            app,
            [
                "plan",
                "add-task",
                "Test register endpoint",
                "--role",
                "tester",
                "--depends",
                "01",
                "--file",
                "tests/test_auth.py",
            ],
        ).exit_code
        == 0
    )

    a = json.loads(runner.invoke(app, ["plan", "next", "--claim", "agent-a", "--json"]).output)
    assert a["id"] == "01"

    b = json.loads(runner.invoke(app, ["plan", "next", "--claim", "agent-b", "--json"]).output)
    assert b["id"] == "02"

    c_res = runner.invoke(app, ["plan", "next", "--claim", "agent-c", "--json"])
    assert c_res.exit_code == 1
    assert "conflict" in c_res.output

    assert runner.invoke(app, ["done", "01", "--summary", "Endpoint ready"]).exit_code == 0
    c_after = json.loads(runner.invoke(app, ["plan", "next", "--claim", "agent-c", "--json"]).output)
    assert c_after["id"] == "03"


def test_quality_gate_checks_and_git_scope_drift(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)

    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "dev@example.com"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "Dev"], cwd=tmp_path, check=True)

    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "other.py").write_text("y = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "app.py", "other.py"], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=tmp_path, check=True, capture_output=True)

    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0

    cfg_path = tmp_path / ".emb1c" / "config.yaml"
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    cfg["checks"] = ['python -c "import sys; sys.exit(1)"']
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")

    assert (
        runner.invoke(
            app, ["plan", "create", "Fix app", "--quick", "--slug", "fix-app", "--file", "app.py"]
        ).exit_code
        == 0
    )

    blocked_check = runner.invoke(app, ["done", "01", "--summary", "Attempt", "--json"])
    assert blocked_check.exit_code == 1
    assert len(json.loads(blocked_check.output)["failed_checks"]) == 1

    cfg["checks"] = ['python -c "print(123)"']
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    (tmp_path / "other.py").write_text("y = 2\n", encoding="utf-8")

    blocked_scope = runner.invoke(app, ["done", "01", "--summary", "Out of scope edit", "--json"])
    assert blocked_scope.exit_code == 1
    assert json.loads(blocked_scope.output)["out_of_scope_files"] == ["other.py"]

    allowed = runner.invoke(
        app, ["done", "01", "--summary", "Completed with exception", "--allow-extra-files", "--json"]
    )
    assert allowed.exit_code == 0, allowed.output


def test_status_reports_plan_and_stale_context(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0

    mod = tmp_path / "mod.py"
    mod.write_text("v = 1\n", encoding="utf-8")
    assert (
        runner.invoke(
            app, ["context", "add", "mod-doc", "--summary", "Module rules", "--covers", "mod.py"]
        ).exit_code
        == 0
    )
    mod.write_text("v = 2\n", encoding="utf-8")

    assert runner.invoke(app, ["plan", "create", "Demo", "--quick", "--slug", "demo"]).exit_code == 0

    st = runner.invoke(app, ["status", "--json"])
    assert st.exit_code == 0, st.output
    data = json.loads(st.output)
    assert data["plan"]["slug"] == "demo"
    assert len(data["stale_contexts"]) == 1
    assert data["stale_contexts"][0]["topic"] == "mod-doc"


def _ctx(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("y = 2\n", encoding="utf-8")
    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0
    res = runner.invoke(
        app, ["context", "add", "api", "--summary", "API", "--covers", "a.py", "--body", "First."]
    )
    assert res.exit_code == 0, res.output


def test_context_append_adds_note_and_new_cover(tmp_path: Path, monkeypatch) -> None:
    _ctx(tmp_path, monkeypatch)
    res = runner.invoke(
        app, ["context", "append", "api", "Errors use RFC 7807.", "--covers", "b.py", "--json"]
    )
    assert res.exit_code == 0, res.output
    assert json.loads(res.output)["added_covers"] == ["b.py"]
    shown = runner.invoke(app, ["context", "show", "api", "--json"])
    doc = json.loads(shown.output)
    assert doc["body"] == "First.\n- Errors use RFC 7807."
    assert doc["covers"] == ["a.py", "b.py"]
    assert doc["status"] == "OK"


def test_context_append_does_not_hide_stale_files(tmp_path: Path, monkeypatch) -> None:
    _ctx(tmp_path, monkeypatch)
    (tmp_path / "a.py").write_text("x = 99\n", encoding="utf-8")
    assert runner.invoke(app, ["context", "append", "api", "Note.", "-c", "b.py"]).exit_code == 0
    assert "STALE" in runner.invoke(app, ["context", "list", "--plain"]).output


def test_context_append_rejects_unknown_topic_empty_and_long_notes(
    tmp_path: Path, monkeypatch
) -> None:
    _ctx(tmp_path, monkeypatch)
    assert runner.invoke(app, ["context", "append", "nope", "Note."]).exit_code == 1
    assert runner.invoke(app, ["context", "append", "api", "   "]).exit_code == 1
    assert runner.invoke(app, ["context", "append", "api", "x" * 501]).exit_code == 1


def test_context_append_ignores_missing_files_and_caps_body(tmp_path: Path, monkeypatch) -> None:
    _ctx(tmp_path, monkeypatch)
    res = runner.invoke(app, ["context", "append", "api", "Note.", "-c", "ghost.py", "--json"])
    payload = json.loads(res.output)
    assert payload["missing_files"] == ["ghost.py"] and payload["added_covers"] == []
    last = None
    for i in range(20):
        last = runner.invoke(app, ["context", "append", "api", f"{i} " + "w" * 450])
    assert last is not None and last.exit_code == 1
