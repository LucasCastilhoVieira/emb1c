from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml
from typer.testing import CliRunner

from emb1c.cli import app

runner = CliRunner()


def _init(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0


def _set_config(tmp_path: Path, **values: object) -> None:
    cfg_path = tmp_path / ".emb1c" / "config.yaml"
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    cfg.update(values)
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")


def _plan_path(tmp_path: Path, slug: str = "p") -> Path:
    return tmp_path / ".emb1c" / "plans" / slug / "plan.json"


def test_check_timeout_fails_the_gate(tmp_path: Path, monkeypatch) -> None:
    _init(tmp_path, monkeypatch)
    _set_config(tmp_path, checks=['python -c "import time; time.sleep(30)"'], check_timeout=1)
    assert runner.invoke(app, ["plan", "create", "Slow", "--quick", "--slug", "p"]).exit_code == 0

    started = time.monotonic()
    res = runner.invoke(app, ["done", "01", "--summary", "x", "--json"])
    elapsed = time.monotonic() - started

    assert res.exit_code == 1
    payload = json.loads(res.output)
    assert len(payload["failed_checks"]) == 1
    assert any("timed out after 1s" in r for r in payload["reasons"])
    assert elapsed < 15


def test_check_within_timeout_passes(tmp_path: Path, monkeypatch) -> None:
    _init(tmp_path, monkeypatch)
    _set_config(tmp_path, checks=['python -c "print(1)"'], check_timeout=30)
    assert runner.invoke(app, ["plan", "create", "Fast", "--quick", "--slug", "p"]).exit_code == 0
    assert runner.invoke(app, ["done", "01", "--summary", "x"]).exit_code == 0


def test_plan_list(tmp_path: Path, monkeypatch) -> None:
    _init(tmp_path, monkeypatch)
    empty = runner.invoke(app, ["plan", "list", "--plain"])
    assert empty.exit_code == 0
    assert "EMPTY" in empty.output

    assert runner.invoke(app, ["plan", "create", "One", "--slug", "one"]).exit_code == 0
    assert runner.invoke(app, ["plan", "create", "Two", "--quick", "--slug", "two"]).exit_code == 0

    res = runner.invoke(app, ["plan", "list", "--json"])
    rows = {r["slug"]: r for r in json.loads(res.output)}
    assert rows["one"]["total"] == 0
    assert rows["two"]["mode"] == "quick"
    assert rows["two"]["total"] == 1


def test_context_remove_updates_index(tmp_path: Path, monkeypatch) -> None:
    _init(tmp_path, monkeypatch)
    assert (
        runner.invoke(app, ["context", "add", "api-rules", "--summary", "Rules"]).exit_code == 0
    )
    index = tmp_path / ".emb1c" / "general-context" / "INDEX.md"
    assert "api-rules" in index.read_text(encoding="utf-8")

    assert runner.invoke(app, ["context", "remove", "api-rules"]).exit_code == 0
    assert not (tmp_path / ".emb1c" / "general-context" / "api-rules.md").exists()
    assert "api-rules" not in index.read_text(encoding="utf-8")
    assert runner.invoke(app, ["context", "remove", "api-rules"]).exit_code == 1


def test_rule_remove_and_ids_are_not_reused(tmp_path: Path, monkeypatch) -> None:
    _init(tmp_path, monkeypatch)
    for text in ("first", "second"):
        assert runner.invoke(app, ["rule", "add", text]).exit_code == 0

    assert runner.invoke(app, ["rule", "remove", "R01"]).exit_code == 0
    added = runner.invoke(app, ["rule", "add", "third", "--json"])
    assert json.loads(added.output)["id"] == "R03"

    assert runner.invoke(app, ["rule", "remove", "2"]).exit_code == 0
    remaining = json.loads(runner.invoke(app, ["rule", "list", "--json"]).output)
    assert [r["id"] for r in remaining] == ["R03"]
    assert runner.invoke(app, ["rule", "remove", "R99"]).exit_code == 1


def test_depends_on_rejects_unknown_forward_and_self_references(
    tmp_path: Path, monkeypatch
) -> None:
    _init(tmp_path, monkeypatch)
    assert runner.invoke(app, ["plan", "create", "P", "--slug", "p"]).exit_code == 0
    assert runner.invoke(app, ["plan", "add-task", "A", "--plan", "p"]).exit_code == 0

    for dep in ("02", "99"):
        res = runner.invoke(app, ["plan", "add-task", "B", "--plan", "p", "--depends", dep])
        assert res.exit_code == 1, dep

    plan = json.loads(_plan_path(tmp_path).read_text(encoding="utf-8"))
    assert [t["id"] for t in plan["tasks"]] == ["01"]


def test_hand_edited_dependency_cycle_blocks_without_hanging(
    tmp_path: Path, monkeypatch
) -> None:
    _init(tmp_path, monkeypatch)
    assert runner.invoke(app, ["plan", "create", "P", "--slug", "p"]).exit_code == 0
    assert runner.invoke(app, ["plan", "add-task", "A", "--plan", "p"]).exit_code == 0
    assert (
        runner.invoke(app, ["plan", "add-task", "B", "--plan", "p", "--depends", "01"]).exit_code
        == 0
    )

    path = _plan_path(tmp_path)
    plan = json.loads(path.read_text(encoding="utf-8"))
    plan["tasks"][0]["depends_on"] = ["02"]
    path.write_text(json.dumps(plan), encoding="utf-8")

    res = runner.invoke(app, ["plan", "next", "--plan", "p", "--claim", "a1", "--json"])
    assert res.exit_code == 1
    assert "pending dependencies" in json.loads(res.output)["message"]


def test_claim_records_time_and_stale_claims_show_in_status(
    tmp_path: Path, monkeypatch
) -> None:
    _init(tmp_path, monkeypatch)
    assert runner.invoke(app, ["plan", "create", "P", "--slug", "p"]).exit_code == 0
    assert runner.invoke(app, ["plan", "add-task", "A", "--plan", "p"]).exit_code == 0
    assert runner.invoke(app, ["plan", "next", "--plan", "p", "--claim", "kiro-1"]).exit_code == 0

    fresh = json.loads(runner.invoke(app, ["status", "--plan", "p", "--json"]).output)
    assert fresh["plan"]["tasks"][0]["claimed_at"]
    assert fresh["stale_claims"] == []

    path = _plan_path(tmp_path)
    plan = json.loads(path.read_text(encoding="utf-8"))
    old = datetime.now(timezone.utc) - timedelta(hours=5)
    plan["tasks"][0]["claimed_at"] = old.replace(microsecond=0).isoformat()
    path.write_text(json.dumps(plan), encoding="utf-8")

    stale = json.loads(runner.invoke(app, ["status", "--plan", "p", "--json"]).output)
    assert len(stale["stale_claims"]) == 1
    assert stale["stale_claims"][0]["owner"] == "kiro-1"
    assert stale["stale_claims"][0]["age_minutes"] >= 300

    plain = runner.invoke(app, ["status", "--plan", "p", "--plain"])
    assert "stale_claim=01|owner=kiro-1" in plain.output

    _set_config(tmp_path, claim_ttl_minutes=1000)
    relaxed = json.loads(runner.invoke(app, ["status", "--plan", "p", "--json"]).output)
    assert relaxed["stale_claims"] == []

    assert runner.invoke(app, ["plan", "release", "01", "--plan", "p", "--force"]).exit_code == 0
    released = json.loads(path.read_text(encoding="utf-8"))
    assert released["tasks"][0]["claimed_at"] is None


def test_status_shows_detected_root_from_subdirectory(tmp_path: Path, monkeypatch) -> None:
    _init(tmp_path, monkeypatch)
    sub = tmp_path / "src" / "deep"
    sub.mkdir(parents=True)
    monkeypatch.chdir(sub)

    plain = runner.invoke(app, ["status", "--plain"])
    assert f"root={tmp_path.resolve()}" in plain.output

    as_json = json.loads(runner.invoke(app, ["status", "--json"]).output)
    assert as_json["root"] == str(tmp_path.resolve())

    rule = json.loads(runner.invoke(app, ["rule", "add", "x", "--json"]).output)
    assert rule["root"] == str(tmp_path.resolve())
