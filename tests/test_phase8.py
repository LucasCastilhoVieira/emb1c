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
    assert payload["status"] == "UNCONFIGURED"
    assert "UNCONFIGURED" in payload["message"]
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
    assert "Optional" not in PROTOCOL_BLOCK
    assert "PreInvocation" in PROTOCOL_BLOCK
    assert "confidence != high" in PROTOCOL_BLOCK
    assert "not_found_in_code" in PROTOCOL_BLOCK
    assert "3+ files" in PROTOCOL_BLOCK
    assert "emb1c plan create" in PROTOCOL_BLOCK
    assert "emb1c done" in PROTOCOL_BLOCK
    assert "emb1c context add" in PROTOCOL_BLOCK
    assert "emb1c rule add" in PROTOCOL_BLOCK
    assert len(PROTOCOL_BLOCK.splitlines()) <= 6


def test_init_autodetects_checks(tmp_path: Path, monkeypatch) -> None:
    # Python (tests/)
    py_dir = tmp_path / "py"
    (py_dir / "tests").mkdir(parents=True)
    monkeypatch.chdir(py_dir)
    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0
    py_cfg = yaml.safe_load((py_dir / ".emb1c" / "config.yaml").read_text(encoding="utf-8"))
    assert py_cfg["checks"] == ["python3 -m pytest -v"]

    # Node (package.json + pnpm-lock.yaml)
    node_dir = tmp_path / "node"
    node_dir.mkdir()
    (node_dir / "package.json").write_text(
        json.dumps({"scripts": {"test": "vitest run"}}), encoding="utf-8"
    )
    (node_dir / "pnpm-lock.yaml").write_text("", encoding="utf-8")
    monkeypatch.chdir(node_dir)
    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0
    node_cfg = yaml.safe_load((node_dir / ".emb1c" / "config.yaml").read_text(encoding="utf-8"))
    assert node_cfg["checks"] == ["pnpm test"]

    # Go + Rust
    poly_dir = tmp_path / "poly"
    poly_dir.mkdir()
    (poly_dir / "go.mod").write_text("module example.com/app\n", encoding="utf-8")
    (poly_dir / "Cargo.toml").write_text("[package]\nname = 'app'\n", encoding="utf-8")
    monkeypatch.chdir(poly_dir)
    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0
    poly_cfg = yaml.safe_load((poly_dir / ".emb1c" / "config.yaml").read_text(encoding="utf-8"))
    assert poly_cfg["checks"] == ["go test ./...", "cargo test"]


def test_pt_br_language_localizes_agents_and_templates(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")

    init_res = runner.invoke(app, ["init", "--language", "pt-BR", "--plain"])
    assert init_res.exit_code == 0, init_res.output
    cfg = yaml.safe_load((tmp_path / ".emb1c" / "config.yaml").read_text(encoding="utf-8"))
    assert cfg["language"] == "pt-BR"

    agents_md = (tmp_path / "AGENTS.md").read_text(encoding="utf-8")
    assert "LANGUAGE=pt-BR" in agents_md
    assert "require_approval: true" in agents_md

    index_md = (tmp_path / ".emb1c" / "general-context" / "INDEX.md").read_text(encoding="utf-8")
    assert "# Índice de Contexto Geral" in index_md

    create_res = runner.invoke(
        app,
        [
            "plan", "create", "Corrigir fluxo", "--quick", "--slug", "fix-pt",
            "--file", "app.py", "--criteria", "Testes passando", "--plain",
        ],
    )
    assert create_res.exit_code == 0, create_res.output
    assert "language=pt-BR" in create_res.output

    plan_md = (tmp_path / ".emb1c" / "plans" / "fix-pt" / "PLAN.md").read_text(encoding="utf-8")
    assert "# Plano: Corrigir fluxo" in plan_md
    assert "## Tarefas" in plan_md
    assert "aguardando revisão" in plan_md

    task_md = (tmp_path / ".emb1c" / "plans" / "fix-pt" / "TASK.md").read_text(encoding="utf-8")
    assert "## Critérios de Aceite" in task_md

    done_res = runner.invoke(
        app, ["done", "01", "--plan", "fix-pt", "--summary", "Fluxo corrigido", "--plain"]
    )
    assert done_res.exit_code == 0, done_res.output
    handoff_md = (tmp_path / ".emb1c" / "plans" / "fix-pt" / "handoff.md").read_text(encoding="utf-8")
    assert "## Concluídas" in handoff_md
    assert "concluídas" in handoff_md


def test_brief_shows_require_approval_and_done_reminder(tmp_path: Path, monkeypatch) -> None:
    _init(tmp_path, monkeypatch, require_approval=True, checks=['python -c "print(1)"'])
    (tmp_path / "svc.py").write_text("def create_token():\n    return 1\n", encoding="utf-8")

    res = runner.invoke(app, ["brief", "create token", "--json"])
    assert res.exit_code == 0, res.output
    content = json.loads(res.output)["content"]
    assert "require_approval=true|plan_required_if_files>=3" in content
    assert "emb1c done" in content


def test_check_fails_when_three_git_files_changed_without_approved_plan(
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

    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0
    for name in ("a.py", "b.py", "c.py"):
        (tmp_path / name).write_text("x = 2\n", encoding="utf-8")

    blocked = runner.invoke(app, ["check", "--json"])
    assert blocked.exit_code == 1
    payload = json.loads(blocked.output)
    assert "plan-gate" in payload["failed_checks"]

    assert runner.invoke(app, ["plan", "create", "Refactor", "--quick", "--slug", "ref"]).exit_code == 0
    assert runner.invoke(app, ["plan", "approve", "--plan", "ref"]).exit_code == 0

    ok = runner.invoke(app, ["check", "--json"])
    assert ok.exit_code == 0, ok.output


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
