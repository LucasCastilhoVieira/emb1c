from __future__ import annotations

import json
from pathlib import Path

import yaml
from typer.testing import CliRunner

from emb1c.cli import app
from emb1c.interface.container import build_container
from emb1c.interface.hooks import run_hook

runner = CliRunner()

TASK = "add a scope filter to the invoice export function"


def _project(tmp_path: Path, monkeypatch, require_approval: bool = False) -> None:
    monkeypatch.chdir(tmp_path)
    src = tmp_path / "src"
    src.mkdir()
    (src / "invoice.py").write_text(
        "def export_invoice(scope):\n    '''Export an invoice with a scope filter.'''\n    return scope\n",
        encoding="utf-8",
    )
    assert runner.invoke(app, ["init", "--plain"]).exit_code == 0
    path = tmp_path / ".emb1c" / "config.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data["require_approval"] = require_approval
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def _run(event: str, agent: str, payload: object, raw: str | None = None):
    text = raw if raw is not None else json.dumps(payload)
    return run_hook(event, agent, text, build_container())


def _usage(tmp_path: Path) -> list[dict[str, object]]:
    path = tmp_path / ".emb1c" / ".cache" / "usage.jsonl"
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_prompt_hook_injects_brief_for_task_prompts(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch)
    runner.invoke(app, ["brief", TASK, "--plain"])  # builds the index
    out = _run("prompt", "kiro", {"cwd": str(tmp_path), "prompt": TASK})
    assert out.code == 0
    assert "src/invoice.py" in out.stdout
    assert out.stdout.startswith("emb1c brief")
    assert _usage(tmp_path)[-1]["injected"] is True


def test_prompt_hook_ignores_short_or_command_prompts(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch)
    runner.invoke(app, ["brief", TASK, "--plain"])
    for prompt in ("ok", "thanks a lot"):
        out = _run("prompt", "kiro", {"cwd": str(tmp_path), "prompt": prompt})
        assert out.stdout.startswith("emb1c config:")
        assert "emb1c brief" not in out.stdout
    cmd_out = _run(
        "prompt", "kiro", {"cwd": str(tmp_path), "prompt": "/help me with the invoice export function"}
    )
    assert cmd_out.stdout == ""


def test_prompt_hook_does_not_build_index(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch)
    out = _run("prompt", "kiro", {"cwd": str(tmp_path), "prompt": TASK})
    assert "ACTION REQUIRED:" in out.stdout
    assert "emb1c brief" in out.stdout
    assert not (tmp_path / ".emb1c" / ".cache" / "index.json").exists()


def test_antigravity_prompt_emits_json_once_per_prompt(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch)
    runner.invoke(app, ["brief", TASK, "--plain"])
    payload = {"cwd": str(tmp_path), "lastUserInput": TASK, "hookEventName": "PreInvocation"}
    first = _run("prompt", "antigravity", payload)
    data = json.loads(first.stdout)
    assert "src/invoice.py" in data["injectSteps"][0]["systemMessage"]["systemMessage"]
    second = _run("prompt", "antigravity", payload)
    assert json.loads(second.stdout) == {}


def test_hooks_fail_open_on_garbage_and_outside_workspace(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert _run("prompt", "kiro", None, raw="{not json").stdout == ""
    assert _run("pre-write", "kiro", None, raw="[1,2]").code == 0
    assert _run("prompt", "kiro", {"cwd": str(tmp_path), "prompt": TASK}).stdout == ""
    assert json.loads(_run("prompt", "antigravity", None, raw="x").stdout) == {}
    assert not (tmp_path / ".emb1c").exists()


def test_hook_survives_internal_error(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch, require_approval=True)
    (tmp_path / ".emb1c" / "plans" / "bad").mkdir(parents=True)
    (tmp_path / ".emb1c" / "plans" / "bad" / "plan.json").write_text("{broken", encoding="utf-8")
    out = _run(
        "pre-write", "kiro", {"cwd": str(tmp_path), "tool_input": {"path": "src/invoice.py"}}
    )
    assert out.code == 0


def test_pre_write_allows_everything_when_approval_is_off(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch)
    out = _run("pre-write", "kiro", {"cwd": str(tmp_path), "tool_input": {"path": "src/x.py"}})
    assert out.code == 0 and out.stderr == ""


def test_pre_write_blocks_then_allows_after_approval_and_claim(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch, require_approval=True)
    write = {"cwd": str(tmp_path), "tool_input": {"path": "src/invoice.py"}}

    blocked = _run("pre-write", "kiro", write)
    assert blocked.code == 2 and "no task is claimed" in blocked.stderr

    runner.invoke(app, ["plan", "create", "Export", "--slug", "p"])
    runner.invoke(app, ["plan", "add-task", "Edit", "--plan", "p", "--file", "src/invoice.py"])
    assert runner.invoke(app, ["plan", "approve", "--plan", "p"]).exit_code == 0
    assert runner.invoke(app, ["plan", "next", "--claim", "a1", "--plain"]).exit_code == 0

    assert _run("pre-write", "kiro", write).code == 0
    other = {"cwd": str(tmp_path), "tool_input": {"path": str(tmp_path / "src" / "other.py")}}
    out = _run("pre-write", "kiro", other)
    assert out.code == 2 and "outside the claimed task files" in out.stderr
    meta = {"cwd": str(tmp_path), "tool_input": {"path": ".emb1c/rules.yaml"}}
    assert _run("pre-write", "kiro", meta).code == 0
    outside = {"cwd": str(tmp_path), "tool_input": {"path": "/etc/hosts"}}
    assert _run("pre-write", "kiro", outside).code == 0


def test_pre_write_blocks_when_plan_changed_after_claim(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch, require_approval=True)
    runner.invoke(app, ["plan", "create", "Export", "--slug", "p"])
    runner.invoke(app, ["plan", "add-task", "Edit", "--plan", "p", "--file", "src/invoice.py"])
    runner.invoke(app, ["plan", "approve", "--plan", "p"])
    runner.invoke(app, ["plan", "next", "--claim", "a1", "--plain"])
    runner.invoke(app, ["plan", "add-task", "More", "--plan", "p", "--file", "src/more.py"])
    out = _run(
        "pre-write", "kiro", {"cwd": str(tmp_path), "tool_input": {"path": "src/invoice.py"}}
    )
    assert out.code == 2 and "not approved" in out.stderr


def test_session_hook_lists_plans_and_stale_contexts(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch)
    empty_out = _run("session", "kiro", {"cwd": str(tmp_path)})
    assert "checks=0 (UNCONFIGURED)|plans=0|contexts=0|rules=0" in empty_out.stdout
    runner.invoke(app, ["plan", "create", "Export", "--slug", "p"])
    runner.invoke(app, ["plan", "add-task", "Edit", "--plan", "p", "--file", "src/invoice.py"])
    out = _run("session", "kiro", {"cwd": str(tmp_path)})
    assert "plan=p|approved=no|todo=1" in out.stdout


def test_log_hook_records_tool_without_prompt_text(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch)
    _run(
        "log",
        "kiro",
        {"cwd": str(tmp_path), "tool_name": "fs_write", "tool_input": {"path": "src/a.py"}},
    )
    entry = _usage(tmp_path)[-1]
    assert entry["tool"] == "fs_write" and entry["path"] == "src/a.py"


def test_cli_hook_command_reads_stdin_and_uses_exit_code_2(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch, require_approval=True)
    payload = json.dumps({"cwd": str(tmp_path), "tool_input": {"path": "src/invoice.py"}})
    res = runner.invoke(app, ["hook", "pre-write"], input=payload)
    assert res.exit_code == 2
    assert "no task is claimed" in res.output


def test_usage_log_rotates(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch)
    usage = tmp_path / ".emb1c" / ".cache" / "usage.jsonl"
    usage.write_text("x" * (300 * 1024), encoding="utf-8")
    _run("log", "kiro", {"cwd": str(tmp_path), "tool_name": "t"})
    assert (tmp_path / ".emb1c" / ".cache" / "usage.jsonl.1").is_file()
    assert usage.stat().st_size < 1024


def test_plan_prefix_is_ignored_when_judging_the_prompt(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch)
    runner.invoke(app, ["brief", TASK, "--plain"])
    out = _run("prompt", "kiro", {"cwd": str(tmp_path), "prompt": "/plan " + TASK})
    assert "src/invoice.py" in out.stdout


def _indexed(tmp_path: Path, monkeypatch, require_approval: bool = False) -> None:
    _project(tmp_path, monkeypatch, require_approval=require_approval)
    runner.invoke(app, ["brief", TASK, "--plain"])


def test_claude_and_codex_prompt_use_plain_text_context(tmp_path: Path, monkeypatch) -> None:
    _indexed(tmp_path, monkeypatch)
    for agent in ("claude", "codex"):
        out = _run("prompt", agent, {"cwd": str(tmp_path), "prompt": TASK})
        assert out.code == 0 and "src/invoice.py" in out.stdout
        assert not out.stdout.lstrip().startswith("{")


def test_claude_pre_write_blocks_with_exit_2(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch, require_approval=True)
    payload = {
        "cwd": str(tmp_path),
        "tool_name": "Write",
        "tool_input": {"file_path": str(tmp_path / "src" / "invoice.py"), "content": "x"},
    }
    out = _run("pre-write", "claude", payload)
    assert out.code == 2 and "no task is claimed" in out.stderr


def test_codex_apply_patch_paths_are_checked(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch, require_approval=True)
    runner.invoke(app, ["plan", "create", "Export", "--slug", "p"])
    runner.invoke(app, ["plan", "add-task", "Edit", "--plan", "p", "--file", "src/invoice.py"])
    runner.invoke(app, ["plan", "approve", "--plan", "p"])
    runner.invoke(app, ["plan", "next", "--claim", "a1", "--plain"])

    def patch(*lines: str) -> dict:
        body = "*** Begin Patch\n" + "\n".join(lines) + "\n*** End Patch"
        return {
            "cwd": str(tmp_path),
            "tool_name": "apply_patch",
            "tool_input": {"command": body},
        }

    ok = _run("pre-write", "codex", patch("*** Update File: src/invoice.py", "@@", "-a", "+b"))
    assert ok.code == 0
    both = patch(
        "*** Update File: src/invoice.py", "@@", "-a", "+b", "*** Add File: src/other.py", "+x"
    )
    blocked = _run("pre-write", "codex", both)
    assert blocked.code == 2 and "src/other.py" in blocked.stderr
    moved = patch("*** Update File: src/invoice.py", "*** Move to: src/renamed.py")
    assert _run("pre-write", "codex", moved).code == 2


def test_cursor_prompt_is_stashed_and_injected_after_first_tool(tmp_path: Path, monkeypatch) -> None:
    _indexed(tmp_path, monkeypatch)
    submit = _run("prompt", "cursor", {"workspace_roots": [str(tmp_path)], "prompt": TASK})
    assert json.loads(submit.stdout) == {"continue": True}

    first = _run("after-tool", "cursor", {"cwd": str(tmp_path), "tool_name": "Shell"})
    assert "src/invoice.py" in json.loads(first.stdout)["additional_context"]
    second = _run("after-tool", "cursor", {"cwd": str(tmp_path), "tool_name": "Shell"})
    assert json.loads(second.stdout) == {}


def test_cursor_pre_write_answers_json_in_every_case(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch, require_approval=True)
    write = {"cwd": str(tmp_path), "tool_name": "Write", "tool_input": {"file_path": "src/a.py"}}
    deny = _run("pre-write", "cursor", write)
    body = json.loads(deny.stdout)
    assert deny.code == 0 and body["permission"] == "deny" and "no task" in body["agent_message"]

    no_path = {"cwd": str(tmp_path), "tool_name": "Write", "tool_input": {}}
    assert json.loads(_run("pre-write", "cursor", no_path).stdout) == {"permission": "allow"}
    garbage = _run("pre-write", "cursor", None, raw="{broken")
    assert json.loads(garbage.stdout) == {"permission": "allow"}
    assert json.loads(_run("prompt", "cursor", None, raw="x").stdout) == {"continue": True}


def test_cursor_session_context_uses_additional_context(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch)
    runner.invoke(app, ["plan", "create", "Export", "--slug", "p"])
    runner.invoke(app, ["plan", "add-task", "Edit", "--plan", "p", "--file", "src/invoice.py"])
    out = _run("session", "cursor", {"workspace_roots": [str(tmp_path)]})
    assert "plan=p" in json.loads(out.stdout)["additional_context"]


def test_prompt_hook_action_required_on_low_or_mostly_unknown(tmp_path: Path, monkeypatch) -> None:
    _indexed(tmp_path, monkeypatch)

    # Low confidence: unknown terms not in code
    low_payload = {
        "cwd": str(tmp_path),
        "lastUserInput": "corrigir comportamento estranho na tela principal",
        "hookEventName": "PreInvocation",
    }
    low_out = _run("prompt", "antigravity", low_payload)
    low_msg = json.loads(low_out.stdout)["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "confidence=low" in low_msg
    assert "ACTION REQUIRED:" in low_msg
    assert "emb1c brief" in low_msg

    # Medium confidence / >50% unknown terms
    mixed_out = _run(
        "prompt",
        "kiro",
        {"cwd": str(tmp_path), "prompt": "export invoice alpha beta gamma delta epsilon zeta"},
    )
    assert "ACTION REQUIRED:" in mixed_out.stdout

    # High confidence without mostly unknown terms should NOT emit ACTION REQUIRED
    high_out = _run("prompt", "kiro", {"cwd": str(tmp_path), "prompt": TASK})
    assert "ACTION REQUIRED:" not in high_out.stdout


def test_prompt_hook_applies_config_glossary(tmp_path: Path, monkeypatch) -> None:
    _indexed(tmp_path, monkeypatch)
    cfg_path = tmp_path / ".emb1c" / "config.yaml"
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    cfg["glossary"] = {"boleto": ["invoice", "export"]}
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")

    out = _run(
        "prompt",
        "kiro",
        {"cwd": str(tmp_path), "prompt": "ajustar emissao de boleto com filtro de escopo"},
    )
    assert "src/invoice.py" in out.stdout


def test_antigravity_session_hook_summarizes_state(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch)
    empty = _run("session", "antigravity", {"cwd": str(tmp_path)})
    empty_msg = json.loads(empty.stdout)["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "checks=0 (UNCONFIGURED)|plans=0|contexts=0|rules=0" in empty_msg

    cfg_path = tmp_path / ".emb1c" / "config.yaml"
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    cfg["checks"] = ["python3 -m pytest -v"]
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")

    runner.invoke(app, ["plan", "create", "Export", "--slug", "p"])
    runner.invoke(app, ["plan", "add-task", "Edit", "--plan", "p", "--file", "src/invoice.py"])
    runner.invoke(
        app,
        ["context", "add", "billing", "--summary", "Invoice rules", "--covers", "src/invoice.py"],
    )
    (tmp_path / "src" / "invoice.py").write_text("# changed\n", encoding="utf-8")
    runner.invoke(app, ["rule", "add", "--scope", "src/**", "Always validate scope."])

    res = _run("session", "antigravity", {"cwd": str(tmp_path)})
    msg = json.loads(res.stdout)["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "checks=1|plans=1|contexts=1 (stale=1)|rules=1" in msg
    assert "plan=p|approved=no|todo=1" in msg
    assert "context=billing|STALE" in msg


def test_antigravity_pre_write_enforces_approval_and_logs_telemetry(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch, require_approval=True)
    payload = {
        "cwd": str(tmp_path),
        "toolCall": {"name": "write_to_file", "args": {"TargetFile": "src/invoice.py"}},
    }
    denied = json.loads(_run("pre-write", "antigravity", payload).stdout)
    assert denied["decision"] == "deny"
    assert "no task is claimed" in denied["reason"]

    cfg_path = tmp_path / ".emb1c" / "config.yaml"
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    cfg["require_approval"] = False
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")

    allowed = json.loads(_run("pre-write", "antigravity", payload).stdout)
    assert allowed["decision"] == "allow"
    assert _usage(tmp_path)[-1]["event"] == "pre-write"
    assert _usage(tmp_path)[-1]["blocked"] is False


def test_antigravity_warns_on_three_distinct_writes_without_plan(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch)
    for idx, fname in enumerate(("src/a.py", "src/b.py", "src/c.py"), start=1):
        out = _run(
            "log",
            "antigravity",
            {"cwd": str(tmp_path), "toolCall": {"name": "write_to_file", "args": {"TargetFile": fname}}},
        )
        if idx < 3:
            assert json.loads(out.stdout) == {}
        else:
            msg = json.loads(out.stdout)["injectSteps"][0]["systemMessage"]["systemMessage"]
            assert "ACTION REQUIRED:" in msg
            assert "3 distinct files" in msg


def test_session_and_prompt_hooks_warn_when_plan_pending_approval(tmp_path: Path, monkeypatch) -> None:
    _indexed(tmp_path, monkeypatch, require_approval=True)
    runner.invoke(app, ["plan", "create", "Export", "--quick", "--slug", "p", "--file", "src/invoice.py"])

    session_out = _run("session", "antigravity", {"cwd": str(tmp_path)})
    session_msg = json.loads(session_out.stdout)["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "require_approval=yes" in session_msg
    assert "APPROVAL REQUIRED:" in session_msg

    prompt_out = _run("prompt", "kiro", {"cwd": str(tmp_path), "prompt": TASK})
    assert "APPROVAL REQUIRED:" in prompt_out.stdout
    assert "emb1c plan approve --plan p" in prompt_out.stdout

    short_start = _run("prompt", "antigravity", {"cwd": str(tmp_path), "lastUserInput": "pode começar"})
    short_msg = json.loads(short_start.stdout)["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "APPROVAL REQUIRED:" in short_msg
    assert "emb1c plan next --claim" in short_msg


def test_kiro_log_warns_on_three_distinct_writes_without_plan(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch)
    for idx, fname in enumerate(("src/a.py", "src/b.py", "src/c.py"), start=1):
        out = _run(
            "log",
            "kiro",
            {"cwd": str(tmp_path), "tool_name": "fs_write", "tool_input": {"path": fname}},
        )
        if idx < 3:
            assert out.stdout == ""
        else:
            assert "ACTION REQUIRED:" in out.stdout
            assert "3 distinct files" in out.stdout


def test_prompt_hook_reminds_approval_gate_even_without_plan(tmp_path: Path, monkeypatch) -> None:
    _indexed(tmp_path, monkeypatch, require_approval=True)
    out = _run(
        "prompt",
        "antigravity",
        {"cwd": str(tmp_path), "lastUserInput": "crie sem pedir permissao"},
    )
    msg = json.loads(out.stdout)["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "APPROVAL GATE ACTIVE (require_approval=true)" in msg
    assert "do NOT bypass this gate" in msg


def test_allow_plan_create_false_disables_three_file_warning_and_plan_prompt(
    tmp_path: Path, monkeypatch
) -> None:
    _project(tmp_path, monkeypatch, require_approval=False)
    cfg_path = tmp_path / ".emb1c" / "config.yaml"
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    cfg["allow_plan_create"] = False
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")

    for fname in ("src/a.py", "src/b.py", "src/c.py"):
        out = _run(
            "log",
            "kiro",
            {"cwd": str(tmp_path), "tool_name": "fs_write", "tool_input": {"path": fname}},
        )
        assert out.stdout == ""

    cfg["require_approval"] = True
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    blocked = _run(
        "pre-write", "kiro", {"cwd": str(tmp_path), "tool_input": {"path": "src/invoice.py"}}
    )
    assert blocked.code == 2
    assert "allow_plan_create is false" in blocked.stderr
    assert "emb1c plan create" not in blocked.stderr

    # Scoped ad-hoc approval via `emb1c allow --file`
    assert runner.invoke(app, ["allow", "--file", "src/invoice.py", "--plain"]).exit_code == 0
    assert (
        _run("pre-write", "kiro", {"cwd": str(tmp_path), "tool_input": {"path": "src/invoice.py"}}).code
        == 0
    )
    assert (
        _run("pre-write", "kiro", {"cwd": str(tmp_path), "tool_input": {"path": "src/other.py"}}).code
        == 2
    )

    # Revoke blocks again, then global `emb1c allow` unlocks all
    assert runner.invoke(app, ["allow", "--revoke", "--plain"]).exit_code == 0
    assert (
        _run("pre-write", "kiro", {"cwd": str(tmp_path), "tool_input": {"path": "src/invoice.py"}}).code
        == 2
    )
    assert runner.invoke(app, ["allow", "--plain"]).exit_code == 0
    assert (
        _run("pre-write", "kiro", {"cwd": str(tmp_path), "tool_input": {"path": "src/other.py"}}).code
        == 0
    )


def test_prompt_hook_reads_updated_config_on_every_prompt(tmp_path: Path, monkeypatch) -> None:
    _indexed(tmp_path, monkeypatch, require_approval=False)
    payload = {"cwd": str(tmp_path), "lastUserInput": TASK, "hookEventName": "PreInvocation"}

    first = json.loads(_run("prompt", "antigravity", payload).stdout)
    msg1 = first["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "emb1c config: language=en|require_approval=no|allow_plan_create=yes" in msg1

    # Same prompt + unchanged config is still deduped
    assert json.loads(_run("prompt", "antigravity", payload).stdout) == {}

    # Updating config.yaml invalidates dedupe and surfaces new settings immediately
    cfg_path = tmp_path / ".emb1c" / "config.yaml"
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    cfg["require_approval"] = True
    cfg["language"] = "pt-BR"
    cfg["completed_plans"] = "archive"
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")

    second = json.loads(_run("prompt", "antigravity", payload).stdout)
    msg2 = second["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert (
        "emb1c config: language=pt-BR|require_approval=yes|allow_plan_create=yes"
        "|command_approval=no|completed_plans=archive"
    ) in msg2


def test_token_saver_surfaces_guidance_in_hook_and_agents_md(tmp_path: Path, monkeypatch) -> None:
    _indexed(tmp_path, monkeypatch, require_approval=False)
    cfg_path = tmp_path / ".emb1c" / "config.yaml"
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    cfg["token_saver"] = True
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")

    out = _run("prompt", "kiro", {"cwd": str(tmp_path), "prompt": TASK})
    assert "token_saver=yes" in out.stdout
    assert "TOKEN_SAVER=on" in out.stdout

    assert runner.invoke(app, ["sync", "--plain"]).exit_code == 0
    agents_md = (tmp_path / "AGENTS.md").read_text(encoding="utf-8")
    assert "TOKEN_SAVER=on" in agents_md


def test_pre_write_blocks_shell_write_bypass_when_require_approval_is_true(
    tmp_path: Path, monkeypatch
) -> None:
    _project(tmp_path, monkeypatch, require_approval=True)

    # Read-only and emb1c commands are allowed
    for cmd in ("git status", "emb1c brief foo --plain", "pytest -q"):
        ok_ag = json.loads(
            _run(
                "pre-write",
                "antigravity",
                {"cwd": str(tmp_path), "toolCall": {"name": "run_command", "args": {"CommandLine": cmd}}},
            ).stdout
        )
        assert ok_ag["decision"] == "allow"

    # Shell write commands are blocked
    for cmd in ("sed -i 's/a/b/' src/invoice.py", "echo hi > src/invoice.py", "python3 -c \"open('x','w').write('y')\""):
        deny_ag = json.loads(
            _run(
                "pre-write",
                "antigravity",
                {"cwd": str(tmp_path), "toolCall": {"name": "run_command", "args": {"CommandLine": cmd}}},
            ).stdout
        )
        assert deny_ag["decision"] == "deny"
        assert "shell command appears to modify files" in deny_ag["reason"]

        deny_claude = _run(
            "pre-write",
            "claude",
            {"cwd": str(tmp_path), "tool_name": "Bash", "tool_input": {"command": cmd}},
        )
        assert deny_claude.code == 2
