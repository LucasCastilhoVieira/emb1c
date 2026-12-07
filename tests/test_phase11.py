from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from emb1c.cli import app
from emb1c.domain.search import is_doc_path
from emb1c.infrastructure.indexer import doc_summary

runner = CliRunner()
ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize(
    ("source", "suffix", "name", "expected"),
    [
        ("# Title\n\n## Install\ntext\n## Usage\n", ".md", "README.md", "Title Install Usage"),
        ("Title\n=====\n\nSub\n---\n", ".rst", "a.rst", "Title Sub"),
        ("name: ci\non:\n  push:\njobs:\n  test:\n    runs-on: x\n", ".yml", "ci.yml", "name on push jobs test"),
        ('[project]\nname="x"\n[tool.ruff]\nline-length=1\n', ".toml", "pyproject.toml", "project name tool.ruff line-length"),
        ('{"scripts":{"build":"x","lint":"y"},"name":"a"}', ".json", "package.json", "scripts build lint name"),
        ("CREATE TABLE IF NOT EXISTS users (id int);\ncreate view v as select 1;", ".sql", "a.sql", "users v"),
        ("FROM python:3.11 AS base\nRUN x\n", "", "Dockerfile", "python:3.11"),
        ("build:\n\tgo build\n.PHONY: build\ntest:\n\tgo test\n", "", "Makefile", "build test"),
    ],
)
def test_doc_summary_extracts_titles_and_keys(
    source: str, suffix: str, name: str, expected: str
) -> None:
    assert doc_summary(source, suffix, name) == expected


def test_invalid_or_huge_json_gives_empty_summary() -> None:
    assert doc_summary("{not json", ".json", "x.json") == ""
    assert doc_summary('{"a": "' + "x" * 300_000 + '"}', ".json", "x.json") == ""


def test_is_doc_path() -> None:
    for path in ("README.md", "docs/guide.rst", "config.yaml", "pyproject.toml", "Dockerfile",
                 "sub/Makefile", "requirements.txt", "db/schema.sql"):
        assert is_doc_path(path), path
    for path in ("src/app.py", "docs/conf.py", "web/app.ts", "notes.txt"):
        assert not is_doc_path(path), path


def _project(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    files = {
        "src/net.py": "def set_timeout(seconds):\n    return seconds\n",
        "src/billing.py": "def compute_total(items):\n    return sum(items)\n",
        "README.md": "# Demo\n\n## Installation\n\nRun the installer.\n\n## Usage\n",
        "config.yaml": "retry_policy:\n  max_attempts: 3\nrequest_timeout: 30\n",
        "package-lock.json": '{"name": "lock", "lockfileVersion": 3}',
        "uv.lock": "version = 1\n",
        "web/app.min.js": "function a(){}",
    }
    for rel, body in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0


def _brief(task: str) -> dict:
    res = runner.invoke(app, ["brief", task, "--json"])
    assert res.exit_code == 0, res.output
    return json.loads(res.output)


def test_documentation_and_config_files_are_found_by_title_and_keys(
    tmp_path: Path, monkeypatch
) -> None:
    _project(tmp_path, monkeypatch)
    assert _brief("update the installation section of the readme")["files"][0]["path"] == "README.md"
    assert _brief("change the retry policy max attempts in config")["files"][0]["path"] == "config.yaml"


def test_code_outranks_docs_unless_the_task_mentions_docs(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch)
    assert _brief("fix the timeout")["files"][0]["path"] == "src/net.py"
    assert _brief("change the request timeout in the config")["files"][0]["path"] == "config.yaml"


def test_lock_and_minified_files_are_not_indexed(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch)
    _brief("anything about billing")
    stored = json.loads((tmp_path / ".emb1c" / ".cache" / "index.json").read_text(encoding="utf-8"))
    paths = set(stored["files"])
    assert {"README.md", "config.yaml", "src/net.py"} <= paths
    assert not paths & {"package-lock.json", "uv.lock", "web/app.min.js"}


def test_related_tests_and_references_ignore_documents(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch)
    (tmp_path / "README.md").write_text("Call compute_total everywhere.\n", encoding="utf-8")
    data = _brief("fix compute total")
    assert all(not r["path"].endswith(".md") for r in data["used_by"])
    assert all(not t["path"].endswith(".md") for t in data["related_tests"])


def test_eval_script_runs_on_a_small_project(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "auth.py").write_text(
        "def create_jwt_token(user):\n    return user\n", encoding="utf-8"
    )
    (tmp_path / "src" / "billing.py").write_text(
        "def compute_invoice_total(items):\n    return sum(items)\n", encoding="utf-8"
    )
    cases = tmp_path / "cases.json"
    cases.write_text(
        json.dumps(
            [
                {"task": "create the jwt token", "gold": ["src/auth.py"]},
                {"task": "compute invoice total", "gold": ["src/billing.py"]},
            ]
        ),
        encoding="utf-8",
    )
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "eval_brief.py"), "cases", str(tmp_path),
         str(cases), "--limit", "1", "--json"],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout)
    assert result["cases"] == 2
    assert result["all"]["hit"] == 1.0
