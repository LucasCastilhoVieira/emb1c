from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from emb1c.cli import app

runner = CliRunner()


def _init(tmp_path: Path, monkeypatch, *agents: str):
    monkeypatch.chdir(tmp_path)
    args = ["init", "--plain"]
    for agent in agents:
        args += ["--agent", agent]
    return runner.invoke(app, args)


def test_init_without_agent_writes_no_agent_files(tmp_path: Path, monkeypatch) -> None:
    assert _init(tmp_path, monkeypatch).exit_code == 0
    assert not (tmp_path / ".kiro").exists()
    assert not (tmp_path / ".agents").exists()
    assert not (tmp_path / ".emb1c" / "index.json").exists()


def test_init_kiro_writes_agent_and_warms_index(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "app.py").write_text("def run():\n    return 1\n", encoding="utf-8")
    res = _init(tmp_path, monkeypatch, "kiro")
    assert res.exit_code == 0, res.output
    data = json.loads((tmp_path / ".kiro" / "agents" / "emb1c.json").read_text("utf-8"))
    assert data["name"] == "emb1c"
    assert data["hooks"]["userPromptSubmit"][0]["command"] == "emb1c hook prompt --agent kiro"
    assert data["hooks"]["preToolUse"][0]["matcher"] == "write"
    assert data["hooks"]["preToolUse"][1]["matcher"] == "execute_bash"
    assert (tmp_path / ".emb1c" / "index.json").is_file()
    assert "indexed_files=2" in res.output  # app.py and AGENTS.md


def test_init_is_idempotent_and_keeps_foreign_kiro_agent(tmp_path: Path, monkeypatch) -> None:
    assert _init(tmp_path, monkeypatch, "kiro").exit_code == 0
    again = _init(tmp_path, monkeypatch, "kiro")
    assert "(unchanged)" in again.output

    path = tmp_path / ".kiro" / "agents" / "emb1c.json"
    path.write_text(json.dumps({"name": "emb1c", "prompt": "mine"}), encoding="utf-8")
    res = _init(tmp_path, monkeypatch, "kiro")
    assert "skipped" in res.output
    assert json.loads(path.read_text("utf-8")) == {"name": "emb1c", "prompt": "mine"}


def test_init_antigravity_merges_with_existing_hooks(tmp_path: Path, monkeypatch) -> None:
    hooks = tmp_path / ".agents" / "hooks.json"
    hooks.parent.mkdir()
    mine = {"mine": {"enabled": True, "Stop": [{"command": "echo hi"}]}}
    hooks.write_text(json.dumps(mine), encoding="utf-8")
    assert _init(tmp_path, monkeypatch, "antigravity").exit_code == 0
    data = json.loads(hooks.read_text("utf-8"))
    assert data["mine"] == mine["mine"]
    entry = data["emb1c"]
    assert entry["SessionStart"][0]["command"] == "emb1c hook session --agent antigravity"
    assert entry["PreInvocation"][0]["command"] == "emb1c hook prompt --agent antigravity"
    assert entry["PreToolUse"][0]["hooks"][0]["command"] == "emb1c hook pre-write --agent antigravity"


def test_init_antigravity_skips_invalid_json(tmp_path: Path, monkeypatch) -> None:
    hooks = tmp_path / ".agents" / "hooks.json"
    hooks.parent.mkdir()
    hooks.write_text("{oops", encoding="utf-8")
    res = _init(tmp_path, monkeypatch, "antigravity")
    assert res.exit_code == 0
    assert "skipped" in res.output
    assert hooks.read_text("utf-8") == "{oops"


def test_init_unknown_agent_fails(tmp_path: Path, monkeypatch) -> None:
    res = _init(tmp_path, monkeypatch, "vim")
    assert res.exit_code == 1
    assert "Unknown agent" in res.output


def test_remove_cleans_only_emb1c_entries(tmp_path: Path, monkeypatch) -> None:
    hooks = tmp_path / ".agents" / "hooks.json"
    hooks.parent.mkdir()
    mine = {"mine": {"enabled": True}}
    hooks.write_text(json.dumps(mine), encoding="utf-8")
    assert _init(tmp_path, monkeypatch, "kiro", "antigravity").exit_code == 0
    assert (tmp_path / ".kiro" / "agents" / "emb1c.json").is_file()

    res = runner.invoke(app, ["remove", "--yes", "--plain"])
    assert res.exit_code == 0, res.output
    assert not (tmp_path / ".kiro").exists()
    assert json.loads(hooks.read_text("utf-8")) == mine


def test_remove_deletes_agents_dir_when_only_emb1c_was_there(tmp_path: Path, monkeypatch) -> None:
    assert _init(tmp_path, monkeypatch, "antigravity").exit_code == 0
    assert runner.invoke(app, ["remove", "--yes", "--plain"]).exit_code == 0
    assert not (tmp_path / ".agents").exists()


def test_remove_keeps_foreign_kiro_agent(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / ".kiro" / "agents" / "emb1c.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"name": "emb1c", "prompt": "mine"}), encoding="utf-8")
    assert _init(tmp_path, monkeypatch).exit_code == 0
    assert runner.invoke(app, ["remove", "--yes", "--plain"]).exit_code == 0
    assert path.is_file()


def _read(tmp_path: Path, relative: str) -> dict:
    return json.loads((tmp_path / relative).read_text("utf-8"))


def test_init_claude_writes_local_settings_and_keeps_user_hooks(tmp_path: Path, monkeypatch) -> None:
    settings = tmp_path / ".claude" / "settings.local.json"
    settings.parent.mkdir()
    mine = {
        "permissions": {"allow": ["Bash(ls)"]},
        "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "x"}]}]},
    }
    settings.write_text(json.dumps(mine), encoding="utf-8")
    assert _init(tmp_path, monkeypatch, "claude").exit_code == 0

    data = _read(tmp_path, ".claude/settings.local.json")
    assert data["permissions"] == mine["permissions"]
    pre = data["hooks"]["PreToolUse"]
    assert pre[0] == mine["hooks"]["PreToolUse"][0]
    assert pre[1]["matcher"] == "Edit|Write|NotebookEdit|Bash"
    assert pre[1]["hooks"][0]["command"] == "emb1c hook pre-write --agent claude"
    assert data["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"] == (
        "emb1c hook prompt --agent claude"
    )

    again = _init(tmp_path, monkeypatch, "claude")
    assert "(unchanged)" in again.output
    assert len(_read(tmp_path, ".claude/settings.local.json")["hooks"]["PreToolUse"]) == 2

    assert runner.invoke(app, ["remove", "--yes", "--plain"]).exit_code == 0
    assert json.loads(settings.read_text("utf-8")) == mine


def test_init_codex_writes_project_hooks_and_remove_deletes_empty_file(
    tmp_path: Path, monkeypatch
) -> None:
    res = _init(tmp_path, monkeypatch, "codex")
    assert res.exit_code == 0, res.output
    data = _read(tmp_path, ".codex/hooks.json")
    assert data["hooks"]["PreToolUse"][0]["matcher"] == "apply_patch"
    assert data["hooks"]["SessionStart"][0]["hooks"][0]["timeout"] == 8
    assert runner.invoke(app, ["remove", "--yes", "--plain"]).exit_code == 0
    assert not (tmp_path / ".codex").exists()


def test_init_cursor_uses_flat_entries_and_keeps_foreign_ones(tmp_path: Path, monkeypatch) -> None:
    hooks = tmp_path / ".cursor" / "hooks.json"
    hooks.parent.mkdir()
    mine = {"version": 1, "hooks": {"afterFileEdit": [{"command": "./fmt.sh"}]}}
    hooks.write_text(json.dumps(mine), encoding="utf-8")
    assert _init(tmp_path, monkeypatch, "cursor").exit_code == 0

    data = _read(tmp_path, ".cursor/hooks.json")
    assert data["version"] == 1
    assert data["hooks"]["afterFileEdit"] == [{"command": "./fmt.sh"}]
    assert data["hooks"]["beforeSubmitPrompt"][0]["command"] == "emb1c hook prompt --agent cursor"
    assert data["hooks"]["preToolUse"][0]["matcher"] == "Write"
    assert data["hooks"]["preToolUse"][1]["matcher"] == "Shell"
    assert data["hooks"]["postToolUse"][0]["command"] == "emb1c hook after-tool --agent cursor"

    assert runner.invoke(app, ["remove", "--yes", "--plain"]).exit_code == 0
    assert json.loads(hooks.read_text("utf-8")) == mine


def test_init_cursor_remove_deletes_file_with_only_emb1c_hooks(tmp_path: Path, monkeypatch) -> None:
    assert _init(tmp_path, monkeypatch, "cursor").exit_code == 0
    assert runner.invoke(app, ["remove", "--yes", "--plain"]).exit_code == 0
    assert not (tmp_path / ".cursor").exists()


def test_init_all_agents_then_remove_leaves_nothing(tmp_path: Path, monkeypatch) -> None:
    res = _init(tmp_path, monkeypatch, "kiro", "claude", "codex", "cursor", "antigravity")
    assert res.exit_code == 0, res.output
    assert runner.invoke(app, ["remove", "--yes", "--plain"]).exit_code == 0
    assert sorted(p.name for p in tmp_path.iterdir()) == []


def test_shared_hook_file_with_invalid_json_is_not_touched(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / ".codex" / "hooks.json"
    path.parent.mkdir()
    path.write_text("{oops", encoding="utf-8")
    res = _init(tmp_path, monkeypatch, "codex")
    assert "skipped" in res.output
    assert path.read_text("utf-8") == "{oops"
