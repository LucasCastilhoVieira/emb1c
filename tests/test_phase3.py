from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from emb1c.cli import app
from emb1c.infrastructure.code_scanner import (
    extract_js_ts_skeleton,
    extract_python_skeleton,
)

runner = CliRunner()


def test_python_and_ts_skeleton_extraction() -> None:
    py_code = (
        "class AuthService:\n"
        "    secret: str\n"
        "    def verify(self, token: str) -> bool:\n"
        "        x = 1 + 2\n"
        "        y = x * 10\n"
        "        return bool(token) and y > 0\n\n"
        "async def refresh_token(user_id: int) -> str:\n"
        "    return f'tok-{user_id}'\n"
    )
    skel = extract_python_skeleton(py_code)
    assert "class AuthService:" in skel
    assert "def verify(self, token: str) -> bool:" in skel
    assert "async def refresh_token(user_id: int) -> str:" in skel
    assert "y = x * 10" not in skel

    ts_code = (
        "export interface User {\n"
        "  id: string;\n"
        "}\n"
        "export async function fetchUser(id: string): Promise<User> {\n"
        "  const res = await fetch('/api/users/' + id);\n"
        "  return res.json();\n"
        "}\n"
    )
    ts_skel = extract_js_ts_skeleton(ts_code)
    assert "export interface User" in ts_skel
    assert "export async function fetchUser(id: string): Promise<User>" in ts_skel
    assert "await fetch" not in ts_skel


def test_scan_and_skeleton_cli(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "demo"\n', encoding="utf-8")
    mod = tmp_path / "src" / "service.py"
    mod.parent.mkdir(parents=True)
    mod.write_text("def run_job(x: int) -> int:\n    return x * 2\n", encoding="utf-8")

    scan_res = runner.invoke(app, ["scan", "--json"])
    assert scan_res.exit_code == 0, scan_res.output
    data = json.loads(scan_res.output)
    assert "Python" in data["stack"]
    assert "src/service.py" in data["files"]

    skel_res = runner.invoke(app, ["scan", "--skeleton", "src/service.py", "--json"])
    assert skel_res.exit_code == 0, skel_res.output
    skel_data = json.loads(skel_res.output)
    assert "def run_job(x: int) -> int:" in skel_data["skeleton"]
    assert "return x * 2" not in skel_data["skeleton"]


def test_scoped_rules_and_token_budgeted_pack(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0

    api_file = tmp_path / "src" / "api" / "orders.py"
    api_file.parent.mkdir(parents=True)
    big_body = "\n".join(f"    val_{i} = {i} * 2" for i in range(120))
    api_file.write_text(
        f"def list_orders(limit: int = 20) -> list[dict]:\n{big_body}\n    return []\n",
        encoding="utf-8",
    )

    assert (
        runner.invoke(
            app,
            [
                "context",
                "add",
                "api-orders",
                "--summary",
                "Order API rules",
                "--covers",
                "src/api/orders.py",
                "--body",
                "Always paginate with limit <= 100.",
            ],
        ).exit_code
        == 0
    )
    assert (
        runner.invoke(
            app,
            [
                "context",
                "add",
                "ui-theme",
                "--summary",
                "Theme colors",
                "--covers",
                "src/ui/button.tsx",
                "--body",
                "Use blue #0055ff.",
            ],
        ).exit_code
        == 0
    )

    assert (
        runner.invoke(
            app, ["rule", "add", "--scope", "src/api/*", "Return errors in RFC 7807 format"]
        ).exit_code
        == 0
    )
    assert (
        runner.invoke(
            app, ["rule", "add", "--scope", "src/ui/*", "Use Tailwind only"]
        ).exit_code
        == 0
    )

    assert (
        runner.invoke(
            app,
            [
                "plan",
                "create",
                "Add status filter",
                "--quick",
                "--slug",
                "orders-status",
                "--file",
                "src/api/orders.py",
                "--criteria",
                "Accept status=paid|pending",
            ],
        ).exit_code
        == 0
    )

    pack_res = runner.invoke(app, ["pack", "--task", "01", "--max-tokens", "1500", "--json"])
    assert pack_res.exit_code == 0, pack_res.output
    pack_data = json.loads(pack_res.output)

    assert pack_data["included_contexts"] == ["api-orders"]
    assert "ui-theme" not in pack_data["included_contexts"]
    assert pack_data["matched_rules"] == ["R01"]
    assert pack_data["skeleton_files"] == ["src/api/orders.py"]
    assert "def list_orders(limit: int=20) -> list[dict]:" in pack_data["content"]
    assert "val_100" not in pack_data["content"]
    assert "RFC 7807" in pack_data["content"]
    assert "Tailwind" not in pack_data["content"]
    assert pack_data["saved_pct"] > 50.0

    tight_res = runner.invoke(app, ["pack", "--task", "01", "--max-tokens", "80", "--json"])
    assert tight_res.exit_code == 0
    tight_data = json.loads(tight_res.output)
    assert len(tight_data["truncated_sections"]) >= 1
