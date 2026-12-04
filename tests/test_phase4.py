from __future__ import annotations

import json
import multiprocessing as mp
import subprocess
from pathlib import Path

from typer.testing import CliRunner

from emb1c.application.workspace_service import GITIGNORE_ENTRIES
from emb1c.cli import app
from emb1c.domain.rules import path_in_scope, scopes_overlap
from emb1c.infrastructure.fs_store import FileSystemStore, atomic_write_text

runner = CliRunner()


def _init_with_tasks(tmp_path: Path, monkeypatch, n_tasks: int) -> None:
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0
    assert runner.invoke(app, ["plan", "create", "P", "--slug", "p"]).exit_code == 0
    for i in range(n_tasks):
        res = runner.invoke(app, ["plan", "add-task", f"T{i}", "--plan", "p"])
        assert res.exit_code == 0, res.output



def test_init_creates_gitignore(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0
    lines = (tmp_path / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert lines == GITIGNORE_ENTRIES


def test_init_appends_to_existing_gitignore_without_duplicates(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".gitignore").write_text("node_modules", encoding="utf-8")
    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0
    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0
    lines = (tmp_path / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert lines == ["node_modules", *GITIGNORE_ENTRIES]



def test_atomic_write_leaves_no_temp_files(tmp_path: Path) -> None:
    target = tmp_path / "a.json"
    atomic_write_text(target, "one")
    atomic_write_text(target, "two")
    assert target.read_text(encoding="utf-8") == "two"
    assert [p.name for p in tmp_path.iterdir()] == ["a.json"]



def _claim_worker(root: str, agent: str, out: mp.Queue) -> None:
    from emb1c.interface.container import build_container

    container = build_container()
    _, task, _ = container.plan.next_task(Path(root), plan_slug="p", claim_agent=agent)
    out.put(task.id if task else None)


def test_concurrent_claims_never_hand_out_the_same_task(tmp_path: Path, monkeypatch) -> None:
    _init_with_tasks(tmp_path, monkeypatch, n_tasks=6)
    ctx = mp.get_context("spawn")
    out = ctx.Queue()
    procs = [
        ctx.Process(target=_claim_worker, args=(str(tmp_path), f"a{i}", out)) for i in range(6)
    ]
    for p in procs:
        p.start()
    claimed = [out.get(timeout=60) for _ in procs]
    for p in procs:
        p.join(timeout=60)
        assert p.exitcode == 0
    assert None not in claimed
    assert len(set(claimed)) == 6


def test_lock_is_released_after_use(tmp_path: Path, monkeypatch) -> None:
    _init_with_tasks(tmp_path, monkeypatch, n_tasks=1)
    store = FileSystemStore()
    with store.locked(tmp_path):
        pass
    with store.locked(tmp_path):
        pass



def test_release_requires_owner_or_force(tmp_path: Path, monkeypatch) -> None:
    _init_with_tasks(tmp_path, monkeypatch, n_tasks=1)
    assert runner.invoke(app, ["plan", "next", "--plan", "p", "--claim", "kiro-1"]).exit_code == 0

    denied = runner.invoke(
        app, ["plan", "release", "01", "--plan", "p", "--agent", "other", "--json"]
    )
    assert denied.exit_code == 1

    ok = runner.invoke(
        app, ["plan", "release", "01", "--plan", "p", "--agent", "kiro-1", "--json"]
    )
    assert ok.exit_code == 0, ok.output
    assert json.loads(ok.output)["status"] == "todo"

    assert runner.invoke(app, ["plan", "next", "--plan", "p", "--claim", "kiro-2"]).exit_code == 0
    assert runner.invoke(app, ["plan", "release", "01", "--plan", "p", "--force"]).exit_code == 0


def test_release_rejects_unclaimed_task(tmp_path: Path, monkeypatch) -> None:
    _init_with_tasks(tmp_path, monkeypatch, n_tasks=1)
    assert runner.invoke(app, ["plan", "release", "01", "--plan", "p", "--force"]).exit_code == 1



def test_path_in_scope_supports_exact_dir_and_glob() -> None:
    assert path_in_scope("src/a.py", ["src/a.py"])
    assert path_in_scope("src/api/auth.py", ["src/api"])
    assert path_in_scope("src/api/auth.py", ["src/api/"])
    assert path_in_scope("src/api/auth.py", ["src/api/*.py"])
    assert not path_in_scope("src/apix/auth.py", ["src/api"])
    assert not path_in_scope("src/other.py", ["src/api/"])


def test_scopes_overlap_detects_dir_vs_file() -> None:
    assert scopes_overlap(["src/api"], ["src/api/auth.py"]) == ["src/api"]
    assert scopes_overlap(["src/api/auth.py"], ["src/api"]) == ["src/api/auth.py"]
    assert scopes_overlap(["src/a.py"], ["src/b.py"]) == []


def test_directory_scope_passes_done_gate_and_blocks_overlapping_claim(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.chdir(tmp_path)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.email", "t@t"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=tmp_path, check=True)
    (tmp_path / "src" / "api").mkdir(parents=True)
    (tmp_path / "src" / "api" / "auth.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=tmp_path, check=True)

    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0
    assert runner.invoke(app, ["plan", "create", "P", "--slug", "p"]).exit_code == 0
    assert (
        runner.invoke(app, ["plan", "add-task", "A", "--plan", "p", "--file", "src/api"]).exit_code
        == 0
    )
    assert (
        runner.invoke(
            app, ["plan", "add-task", "B", "--plan", "p", "--file", "src/api/auth.py"]
        ).exit_code
        == 0
    )

    assert runner.invoke(app, ["plan", "next", "--plan", "p", "--claim", "a1"]).exit_code == 0
    blocked = runner.invoke(app, ["plan", "next", "--plan", "p", "--claim", "a2"])
    assert blocked.exit_code == 1

    (tmp_path / "src" / "api" / "auth.py").write_text("x = 2\n", encoding="utf-8")
    done = runner.invoke(app, ["done", "01", "--plan", "p", "--summary", "ok", "--json"])
    assert done.exit_code == 0, done.output
