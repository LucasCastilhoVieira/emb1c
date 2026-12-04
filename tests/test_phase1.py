from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from emb1c.cli import app
from emb1c.infrastructure.hashing import Sha256FileHasher

runner = CliRunner()


def test_init_and_sync_preserves_user_agents_md(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)

    agents = tmp_path / "AGENTS.md"
    agents.write_text("# Team Rules\n\nAlways write clean code.\n", encoding="utf-8")

    result = runner.invoke(app, ["init", "--json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert data["ok"] is True

    assert (tmp_path / ".emb1c" / "config.yaml").is_file()
    assert (tmp_path / ".emb1c" / "rules.yaml").is_file()
    assert (tmp_path / ".emb1c" / "general-context" / "INDEX.md").is_file()
    assert (tmp_path / ".emb1c" / "plans").is_dir()

    content = agents.read_text(encoding="utf-8")
    assert "Always write clean code." in content
    assert "<!-- emb1c:start -->" in content
    assert "<!-- emb1c:end -->" in content

    sync_res = runner.invoke(app, ["sync", "--json"])
    assert sync_res.exit_code == 0
    assert json.loads(sync_res.output)["action"] == "updated"
    assert agents.read_text(encoding="utf-8").count("<!-- emb1c:start -->") == 1


def test_context_lifecycle_and_stale_detection(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0

    src_file = tmp_path / "src" / "api" / "auth.py"
    src_file.parent.mkdir(parents=True)
    src_file.write_text("def verify_token(tok: str) -> bool:\n    return bool(tok)\n", encoding="utf-8")

    add_res = runner.invoke(
        app,
        [
            "context",
            "add",
            "api-rules",
            "--summary",
            "JWT authentication rules",
            "--covers",
            "src/api/auth.py",
            "--body",
            "Use verify_token on private routes.",
            "--json",
        ],
    )
    assert add_res.exit_code == 0, add_res.output
    add_data = json.loads(add_res.output)
    assert add_data["topic"] == "api-rules"
    assert add_data["hashed_files"] == ["src/api/auth.py"]

    index_text = (tmp_path / ".emb1c" / "general-context" / "INDEX.md").read_text(encoding="utf-8")
    assert "`api-rules`: JWT authentication rules" in index_text

    list_ok = runner.invoke(app, ["context", "list", "--json"])
    assert list_ok.exit_code == 0
    items = json.loads(list_ok.output)
    assert len(items) == 1
    assert items[0]["status"] == "OK"

    src_file.write_text("def verify_token(tok: str) -> bool:\n    return tok.startswith('jwt_')\n", encoding="utf-8")
    list_stale = runner.invoke(app, ["context", "list", "--plain"])
    assert list_stale.exit_code == 0
    assert "api-rules|STALE|JWT authentication rules|changed=src/api/auth.py" in list_stale.output

    show_res = runner.invoke(app, ["context", "show", "api-rules", "--json"])
    assert show_res.exit_code == 0
    show_data = json.loads(show_res.output)
    assert show_data["status"] == "STALE"
    assert show_data["changed_files"] == ["src/api/auth.py"]
    assert "Use verify_token" in show_data["body"]

    src_file.unlink()
    list_missing = runner.invoke(app, ["context", "list", "--json"])
    assert list_missing.exit_code == 0
    assert json.loads(list_missing.output)[0]["status"] == "MISSING"


def test_crlf_normalization_in_hash(tmp_path: Path) -> None:
    hasher = Sha256FileHasher()
    lf_file = tmp_path / "lf.py"
    crlf_file = tmp_path / "crlf.py"
    lf_file.write_bytes(b"a = 1\nb = 2\n")
    crlf_file.write_bytes(b"a = 1\r\nb = 2\r\n")
    assert hasher.compute_hash(lf_file) == hasher.compute_hash(crlf_file)


def test_invalid_topic_rejected(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    runner.invoke(app, ["init", "--plain"])
    res = runner.invoke(app, ["context", "add", "bad topic!", "--summary", "x", "--plain"])
    assert res.exit_code == 1
    assert "ERROR:" in res.output
