from __future__ import annotations

import io
import json
from pathlib import Path

import yaml
from typer.testing import CliRunner

from emb1c.cli import app
from emb1c.interface.container import build_container
from emb1c.interface.mcp_server import handle_message, serve_stdio

runner = CliRunner()


def _setup_repo(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    src = tmp_path / "src"
    src.mkdir()
    (src / "invoice.py").write_text(
        "def export_invoice(scope):\n    '''Export an invoice.'''\n    return scope\n",
        encoding="utf-8",
    )
    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0


def test_mcp_print_config_cli() -> None:
    res = runner.invoke(app, ["mcp", "--print-config"])
    assert res.exit_code == 0, res.output
    data = json.loads(res.output)
    assert data["mcpServers"]["emb1c"] == {"command": "emb1c", "args": ["mcp"]}


def test_mcp_handshake_lists_tools_resources_and_prompts(tmp_path: Path, monkeypatch) -> None:
    _setup_repo(tmp_path, monkeypatch)
    container = build_container()

    init = handle_message(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
        container,
    )
    assert init is not None
    assert init["result"]["serverInfo"]["name"] == "emb1c"
    assert handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"}, container) is None

    tools = handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, container)
    assert tools is not None
    names = {t["name"] for t in tools["result"]["tools"]}
    assert {"emb1c_brief", "emb1c_status", "emb1c_plan_create", "emb1c_check", "emb1c_done"} <= names

    resources = handle_message({"jsonrpc": "2.0", "id": 3, "method": "resources/list"}, container)
    assert resources is not None
    uris = {r["uri"] for r in resources["result"]["resources"]}
    assert {"emb1c://config", "emb1c://status", "emb1c://overview", "emb1c://decisions"} == uris

    prompts = handle_message({"jsonrpc": "2.0", "id": 4, "method": "prompts/list"}, container)
    assert prompts is not None
    assert prompts["result"]["prompts"][0]["name"] == "emb1c_task"


def test_mcp_brief_reads_live_config_and_enforces_approval_tools(
    tmp_path: Path, monkeypatch
) -> None:
    _setup_repo(tmp_path, monkeypatch)
    container = build_container()

    cfg_path = tmp_path / ".emb1c" / "config.yaml"
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    cfg["require_approval"] = True
    cfg["language"] = "pt-BR"
    cfg["token_saver"] = True
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")

    brief_resp = handle_message(
        {
            "jsonrpc": "2.0",
            "id": 10,
            "method": "tools/call",
            "params": {
                "name": "emb1c_brief",
                "arguments": {"task": "export invoice scope", "root": str(tmp_path)},
            },
        },
        container,
    )
    assert brief_resp is not None
    brief_text = brief_resp["result"]["content"][0]["text"]
    assert "language=pt-BR" in brief_text
    assert "require_approval=yes" in brief_text
    assert "TOKEN_SAVER=on" in brief_text
    assert "src/invoice.py" in brief_text

    create_resp = handle_message(
        {
            "jsonrpc": "2.0",
            "id": 11,
            "method": "tools/call",
            "params": {
                "name": "emb1c_plan_create",
                "arguments": {
                    "title": "Exportar fatura",
                    "slug": "exp",
                    "files": ["src/invoice.py"],
                    "root": str(tmp_path),
                },
            },
        },
        container,
    )
    assert create_resp is not None
    assert "APPROVAL REQUIRED:" in create_resp["result"]["content"][0]["text"]

    done_resp = handle_message(
        {
            "jsonrpc": "2.0",
            "id": 12,
            "method": "tools/call",
            "params": {
                "name": "emb1c_done",
                "arguments": {
                    "task_id": "01",
                    "summary": "Concluido",
                    "plan": "exp",
                    "root": str(tmp_path),
                },
            },
        },
        container,
    )
    assert done_resp is not None
    assert done_resp["result"].get("isError") is True


def test_mcp_stdio_loop_and_resources_and_prompt(tmp_path: Path, monkeypatch) -> None:
    _setup_repo(tmp_path, monkeypatch)
    container = build_container()
    requests = "\n".join(
        [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "resources/read",
                    "params": {"uri": "emb1c://config"},
                }
            ),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "prompts/get",
                    "params": {"name": "emb1c_task", "arguments": {"task": "export invoice"}},
                }
            ),
        ]
    ) + "\n"
    out = io.StringIO()
    serve_stdio(container, stdin=io.StringIO(requests), stdout=out)
    responses = [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]
    assert len(responses) == 3
    assert responses[0]["result"] == {}
    assert "completed_plans:" in responses[1]["result"]["contents"][0]["text"]
    prompt_text = responses[2]["result"]["messages"][0]["content"]["text"]
    assert "emb1c config:" in prompt_text
    assert "src/invoice.py" in prompt_text


def test_mcp_uninitialized_project_returns_friendly_message(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    container = build_container()
    resp = handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "emb1c_brief", "arguments": {"task": "something", "root": str(tmp_path)}},
        },
        container,
    )
    assert resp is not None
    assert "not initialized" in resp["result"]["content"][0]["text"]
    assert not (tmp_path / ".emb1c").exists()


def test_mcp_install_and_uninstall_merges_and_preserves_other_servers(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.chdir(tmp_path)
    kiro_mcp = tmp_path / ".kiro" / "settings" / "mcp.json"
    kiro_mcp.parent.mkdir(parents=True)
    kiro_mcp.write_text(
        json.dumps({"mcpServers": {"other": {"command": "other-mcp", "args": []}}}),
        encoding="utf-8",
    )

    res_install = runner.invoke(app, ["mcp", "--install", "kiro", "--project", "--plain"])
    assert res_install.exit_code == 0, res_install.output
    assert "(updated)" in res_install.output
    data = json.loads(kiro_mcp.read_text(encoding="utf-8"))
    assert data["mcpServers"]["other"] == {"command": "other-mcp", "args": []}
    assert data["mcpServers"]["emb1c"] == {"command": "emb1c", "args": ["mcp"]}

    res_again = runner.invoke(app, ["mcp", "--install", "kiro", "--project", "--plain"])
    assert res_again.exit_code == 0
    assert "(unchanged)" in res_again.output

    res_uninstall = runner.invoke(app, ["mcp", "--uninstall", "kiro", "--project", "--plain"])
    assert res_uninstall.exit_code == 0, res_uninstall.output
    after = json.loads(kiro_mcp.read_text(encoding="utf-8"))
    assert "emb1c" not in after["mcpServers"]
    assert after["mcpServers"]["other"] == {"command": "other-mcp", "args": []}


def test_mcp_context_show_and_refresh(tmp_path: Path, monkeypatch) -> None:
    _setup_repo(tmp_path, monkeypatch)
    container = build_container()

    add_resp = handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "emb1c_context_add",
                "arguments": {
                    "topic": "billing",
                    "summary": "Invoice rules",
                    "covers": ["src/invoice.py"],
                    "body": "Always pass scope.",
                    "root": str(tmp_path),
                },
            },
        },
        container,
    )
    assert add_resp is not None and "OK:" in add_resp["result"]["content"][0]["text"]

    (tmp_path / "src" / "invoice.py").write_text("# modified\n", encoding="utf-8")
    show_stale = handle_message(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "emb1c_context_show", "arguments": {"topic": "billing", "root": str(tmp_path)}},
        },
        container,
    )
    assert show_stale is not None and "status=STALE" in show_stale["result"]["content"][0]["text"]

    refresh_resp = handle_message(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "emb1c_context_refresh", "arguments": {"topic": "billing", "root": str(tmp_path)}},
        },
        container,
    )
    assert refresh_resp is not None and "refreshed" in refresh_resp["result"]["content"][0]["text"]

    show_ok = handle_message(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "emb1c_context_show", "arguments": {"topic": "billing", "root": str(tmp_path)}},
        },
        container,
    )
    assert show_ok is not None and "status=OK" in show_ok["result"]["content"][0]["text"]


def test_overview_decisions_rule_priority_and_cache_layout(tmp_path: Path, monkeypatch) -> None:
    _setup_repo(tmp_path, monkeypatch)
    container = build_container()

    assert (tmp_path / ".emb1c" / "overview.md").is_file()
    assert (tmp_path / ".emb1c" / "decisions.md").is_file()
    assert (tmp_path / ".emb1c" / ".cache").is_dir()

    # Decision add via MCP + read via resource & CLI
    dec = handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "emb1c_decision_add",
                "arguments": {
                    "title": "Unified photo route",
                    "why": "Do not recreate GET /photo/{id}.",
                    "root": str(tmp_path),
                },
            },
        },
        container,
    )
    assert dec is not None and "OK:" in dec["result"]["content"][0]["text"]

    dec_res = handle_message(
        {"jsonrpc": "2.0", "id": 2, "method": "resources/read", "params": {"uri": "emb1c://decisions"}},
        container,
    )
    assert dec_res is not None
    assert "Unified photo route" in dec_res["result"]["contents"][0]["text"]

    ov_res = handle_message(
        {"jsonrpc": "2.0", "id": 3, "method": "resources/read", "params": {"uri": "emb1c://overview"}},
        container,
    )
    assert ov_res is not None
    assert "Stack:" in ov_res["result"]["contents"][0]["text"]

    # Rule priority ordering (MUST before PREFER)
    assert runner.invoke(
        app, ["rule", "add", "--scope", "src/*", "--priority", "prefer", "Prefer dataclasses"]
    ).exit_code == 0
    assert runner.invoke(
        app, ["rule", "add", "--scope", "src/*", "--priority", "must", "Never log secrets"]
    ).exit_code == 0
    brief = json.loads(runner.invoke(app, ["brief", "export invoice", "--json"]).output)
    assert brief["rules"][0].startswith("[R02 | MUST |")
    assert brief["rules"][1].startswith("[R01 | PREFER |")
    assert (tmp_path / ".emb1c" / ".cache" / "index.json").is_file()
