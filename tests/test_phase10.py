from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from emb1c.cli import app
from emb1c.domain.search import Symbol, reference_names

runner = CliRunner()


def _project(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    files = {
        "src/billing/invoice.py": "def compute_invoice_total(items):\n    return sum(items)\n",
        "src/checkout.py": (
            "from billing.invoice import compute_invoice_total\n\n\n"
            "def pay(items):\n    return compute_invoice_total(items) * 2\n"
        ),
        "src/reports.py": "def monthly(items):\n    return compute_invoice_total(items)\n",
        "src/other.py": "def unrelated():\n    return 1\n",
        "tests/test_invoice.py": (
            "def test_compute_invoice_total_sums_items():\n    assert True\n"
        ),
        "tests/test_misc.py": "def test_other_thing():\n    assert True\n",
    }
    for rel, body in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0


def _brief(task: str, *args: str) -> dict:
    res = runner.invoke(app, ["brief", task, "--json", *args])
    assert res.exit_code == 0, res.output
    return json.loads(res.output)


def test_brief_lists_related_tests_apart_from_main_files(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch)
    data = _brief("fix compute invoice total", "-n", "1")
    assert data["files"][0]["path"] == "src/billing/invoice.py"
    assert data["related_tests"][0]["path"] == "tests/test_invoice.py"
    assert "test=tests/test_invoice.py|" in data["content"]


def test_brief_lists_files_that_use_the_matched_symbols(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch)
    data = _brief("fix compute invoice total", "-n", "1")
    users = {u["path"]: u for u in data["used_by"]}
    assert set(users) >= {"src/checkout.py", "src/reports.py"}
    assert "compute_invoice_total" in users["src/checkout.py"]["names"]
    assert "src/billing/invoice.py" not in users
    assert "used_by=src/checkout.py|names=compute_invoice_total" in data["content"]


def test_low_confidence_brief_skips_tests_and_users(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch)
    data = _brief("calibrar sensor oceanico")
    assert data["confidence"] == "low"
    assert data["related_tests"] == []
    assert data["used_by"] == []


def test_reference_names_skip_short_generic_and_dunder_names() -> None:
    symbols = [
        Symbol("Service.run", "method", 1, 2),
        Symbol("Service.__init__", "method", 3, 4),
        Symbol("Service.compute_total", "method", 5, 6),
        Symbol("get", "def", 7, 8),
        Symbol("Service.compute_total", "method", 9, 10),
    ]
    assert reference_names(symbols) == ["compute_total"]
