from __future__ import annotations

import json
import os
import time
from pathlib import Path

from typer.testing import CliRunner

from emb1c.cli import app
from emb1c.domain.search import is_test_path, tokenize

runner = CliRunner()

AUTH = '''"""Login and token handling."""


def create_jwt_token(user_id: int) -> str:
    return f"tok-{user_id}"


class SessionManager:
    def refresh_session(self, token: str) -> str:
        return token


def helper() -> int:
    return 1
'''

BILLING = '''def compute_invoice_total(items: list[int]) -> int:
    return sum(items)


def apply_discount(total: int, pct: int) -> int:
    return total - total * pct // 100
'''

ORDERS = '''def list_orders() -> list[int]:
    return []
'''


def _project(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    for rel, body in {
        "src/api/auth.py": AUTH,
        "src/billing/invoice.py": BILLING,
        "src/orders/listing.py": ORDERS,
        "tests/test_auth.py": "def test_create_jwt_token():\n    assert True\n",
    }.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0


def _brief(task: str, *args: str) -> dict:
    res = runner.invoke(app, ["brief", task, "--json", *args])
    assert res.exit_code == 0, res.output
    return json.loads(res.output)


def test_tokenize_handles_case_accents_stopwords_and_plurals() -> None:
    assert tokenize("createJwtToken") == ["create", "jwt", "token"]
    assert tokenize("create_jwt_tokens") == ["create", "jwt", "token"]
    assert tokenize("Ação de validação") == ["acao", "validacao"]
    assert tokenize("the list of the orders") == ["list", "order"]
    assert tokenize("SessionManager.refresh_session") == ["session", "manager", "refresh"]


def test_is_test_path() -> None:
    assert is_test_path("tests/test_auth.py")
    assert is_test_path("src/app/test_utils.py")
    assert is_test_path("web/button.test.tsx")
    assert not is_test_path("src/api/auth.py")
    assert not is_test_path("src/contest/results.py")


def test_brief_ranks_the_right_file_first_with_symbol_line_ranges(
    tmp_path: Path, monkeypatch
) -> None:
    _project(tmp_path, monkeypatch)
    data = _brief("fix create jwt token for user")

    top = data["files"][0]
    assert top["path"] == "src/api/auth.py"
    assert any(s.startswith("create_jwt_token@4-5") for s in top["symbols"])
    assert data["confidence"] in ("high", "medium")
    assert data["indexed_files"] >= 4
    assert (tmp_path / ".emb1c" / ".cache" / "index.json").is_file()


def test_brief_plain_output_is_the_compact_content(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch)
    res = runner.invoke(app, ["brief", "compute invoice total discount", "--plain", "-n", "2"])
    assert res.exit_code == 0
    lines = res.output.splitlines()
    assert lines[0].startswith("confidence=")
    assert lines[1].startswith("file=src/billing/invoice.py|")
    assert sum(1 for line in lines if line.startswith("file=")) <= 2


def test_test_files_rank_lower_unless_the_task_mentions_tests(
    tmp_path: Path, monkeypatch
) -> None:
    _project(tmp_path, monkeypatch)
    plain = _brief("create jwt token")
    assert plain["files"][0]["path"] == "src/api/auth.py"

    with_tests = _brief("write test for create jwt token")
    paths = [f["path"] for f in with_tests["files"]]
    assert "tests/test_auth.py" in paths


def test_unknown_vocabulary_gives_low_confidence_without_rules_or_contexts(
    tmp_path: Path, monkeypatch
) -> None:
    _project(tmp_path, monkeypatch)
    assert runner.invoke(app, ["rule", "add", "Never log tokens", "--scope", "src/api/*"]).exit_code == 0
    data = _brief("calibrar sensor oceanico")
    assert data["confidence"] == "low"
    assert "sensor" in data["unknown_terms"]
    assert data["rules"] == []
    assert "not_found_in_code=" in data["content"]
    assert "verify candidates with grep" in data["content"]


def test_rules_and_stale_contexts_are_attached_to_matching_files(
    tmp_path: Path, monkeypatch
) -> None:
    _project(tmp_path, monkeypatch)
    assert runner.invoke(app, ["rule", "add", "Never log tokens", "--scope", "src/api/*"]).exit_code == 0
    add = runner.invoke(
        app,
        [
            "context", "add", "auth-flow", "--summary", "How login works",
            "--covers", "src/api/auth.py", "--body", "Tokens are signed JWTs.",
        ],
    )
    assert add.exit_code == 0, add.output

    data = _brief("fix create jwt token")
    assert any("Never log tokens" in r for r in data["rules"])
    assert [(c["topic"], c["status"]) for c in data["contexts"]] == [("auth-flow", "OK")]
    assert "Tokens are signed JWTs." in data["content"]

    (tmp_path / "src/api/auth.py").write_text(AUTH + "\nX = 1\n", encoding="utf-8")
    stale = _brief("fix create jwt token")
    assert stale["contexts"][0]["status"] == "STALE"
    assert "[WARNING: STALE]" in stale["content"]


def test_index_updates_incrementally_and_survives_corruption(
    tmp_path: Path, monkeypatch
) -> None:
    _project(tmp_path, monkeypatch)
    assert _brief("compute invoice")["files"][0]["path"] == "src/billing/invoice.py"

    new = tmp_path / "src" / "payments" / "refund.py"
    new.parent.mkdir(parents=True)
    new.write_text("def issue_refund(order_id: int) -> bool:\n    return True\n", encoding="utf-8")
    assert _brief("issue refund")["files"][0]["path"] == "src/payments/refund.py"

    new.write_text("def cancel_subscription() -> bool:\n    return True\n", encoding="utf-8")
    future = time.time() + 5
    os.utime(new, (future, future))
    assert _brief("cancel subscription")["files"][0]["path"] == "src/payments/refund.py"

    new.unlink()
    assert "src/payments/refund.py" not in [f["path"] for f in _brief("cancel subscription")["files"]]

    (tmp_path / ".emb1c" / ".cache" / "index.json").write_text("{not json", encoding="utf-8")
    assert _brief("compute invoice")["files"][0]["path"] == "src/billing/invoice.py"


def test_brief_respects_token_budget(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch)
    assert runner.invoke(app, ["rule", "add", "word " * 400, "--scope", "*"]).exit_code == 0
    data = _brief("fix create jwt token", "--max-tokens", "120")
    assert data["tokens"] <= 125
    assert data["truncated"] is True


def test_brief_requires_initialized_workspace(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "a.py").write_text("def f():\n    pass\n", encoding="utf-8")
    res = runner.invoke(app, ["brief", "anything here", "--plain"])
    assert res.exit_code == 1
    assert "emb1c init" in res.output
