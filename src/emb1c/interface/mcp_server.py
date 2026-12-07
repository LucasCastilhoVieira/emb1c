from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import IO, Any

from emb1c import __version__
from emb1c.domain.errors import Emb1cError, ValidationError
from emb1c.infrastructure.fs_store import atomic_write_text, find_project_root
from emb1c.interface.container import AppContainer

PROTOCOL_VERSION = "2024-11-05"
MCP_AGENTS = ("kiro", "antigravity", "cursor", "claude")
MCP_SERVER_ENTRY: dict[str, Any] = {"command": "emb1c", "args": ["mcp"]}

MCP_CONFIG_SNIPPET = {
    "mcpServers": {
        "emb1c": MCP_SERVER_ENTRY,
    }
}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "emb1c_brief",
        "description": (
            "ALWAYS call this FIRST on any coding task before reading or grepping files. "
            "Reads live .emb1c/config.yaml rules and returns relevant files, line ranges, "
            "HTTP routes, related tests, callers, doc/code mismatches, git history, rules, and contexts."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "task": {"type": "string", "description": "Task description or English/identifier keywords."},
                "max_files": {"type": "integer", "default": 5},
                "root": {"type": "string", "description": "Optional project root directory."},
            },
            "required": ["task"],
        },
    },
    {
        "name": "emb1c_status",
        "description": "Read live .emb1c/config.yaml, active plan progress, stale claims, and stale contexts.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "plan": {"type": "string", "description": "Optional plan slug."},
                "root": {"type": "string", "description": "Optional project root directory."},
            },
        },
    },
    {
        "name": "emb1c_plan_create",
        "description": (
            "Create a plan in .emb1c/plans/. Splits multi-layer --quick files into ordered tasks "
            "with inferred criteria. Respects allow_plan_create and warns APPROVAL REQUIRED when require_approval=true."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Plan title."},
                "quick": {"type": "boolean", "default": True},
                "slug": {"type": "string"},
                "files": {"type": "array", "items": {"type": "string"}},
                "criteria": {"type": "array", "items": {"type": "string"}},
                "authorized": {"type": "boolean", "default": False},
                "root": {"type": "string"},
            },
            "required": ["title"],
        },
    },
    {
        "name": "emb1c_plan_next",
        "description": "Get or claim the next available task in the active plan. Enforces require_approval when claiming.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "plan": {"type": "string"},
                "claim": {"type": "string", "description": "Agent name to claim the task."},
                "root": {"type": "string"},
            },
        },
    },
    {
        "name": "emb1c_check",
        "description": "Run configured checks from .emb1c/config.yaml and verify plan-gate.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "approve_commands": {"type": "boolean", "default": False},
                "root": {"type": "string"},
            },
        },
    },
    {
        "name": "emb1c_done",
        "description": "Run quality gates, mark a task done, and update handoff.md.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string", "description": "Task ID (e.g. 01)."},
                "summary": {"type": "string", "description": "Short completion summary."},
                "plan": {"type": "string"},
                "skip_checks": {"type": "boolean", "default": False},
                "allow_extra_files": {"type": "boolean", "default": False},
                "approve_commands": {"type": "boolean", "default": False},
                "root": {"type": "string"},
            },
            "required": ["task_id", "summary"],
        },
    },
    {
        "name": "emb1c_context_add",
        "description": "Save a durable project context note in .emb1c/general-context/ with SHA-256 STALE tracking.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "topic": {"type": "string"},
                "summary": {"type": "string"},
                "covers": {"type": "array", "items": {"type": "string"}},
                "body": {"type": "string", "default": ""},
                "root": {"type": "string"},
            },
            "required": ["topic", "summary"],
        },
    },
    {
        "name": "emb1c_context_show",
        "description": "Read a saved context document and its STALE/OK status.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "topic": {"type": "string"},
                "root": {"type": "string"},
            },
            "required": ["topic"],
        },
    },
    {
        "name": "emb1c_context_refresh",
        "description": "Recompute SHA-256 hashes for a STALE context after verifying it still matches the code.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "topic": {"type": "string"},
                "root": {"type": "string"},
            },
            "required": ["topic"],
        },
    },
    {
        "name": "emb1c_rule_add",
        "description": "Add a path-scoped rule/convention in .emb1c/rules.yaml (priority: must or prefer).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string"},
                "scope": {"type": "string", "default": "*"},
                "priority": {"type": "string", "enum": ["must", "prefer"], "default": "must"},
                "root": {"type": "string"},
            },
            "required": ["text"],
        },
    },
    {
        "name": "emb1c_decision_add",
        "description": "Record an architecture decision or intentional removal in .emb1c/decisions.md.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "why": {"type": "string"},
                "root": {"type": "string"},
            },
            "required": ["title", "why"],
        },
    },
    {
        "name": "emb1c_decisions_list",
        "description": "Read .emb1c/decisions.md to see recorded technical decisions and intentional removals.",
        "inputSchema": {
            "type": "object",
            "properties": {"root": {"type": "string"}},
        },
    },
    {
        "name": "emb1c_scan",
        "description": "Scan repository structure or extract a file skeleton at zero token cost.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "skeleton": {"type": "string", "description": "Optional file path to extract skeleton from."},
                "max_files": {"type": "integer", "default": 60},
                "root": {"type": "string"},
            },
        },
    },
]

RESOURCES: list[dict[str, Any]] = [
    {
        "uri": "emb1c://config",
        "name": "emb1c project config",
        "description": "Live .emb1c/config.yaml settings for the current workspace.",
        "mimeType": "text/plain",
    },
    {
        "uri": "emb1c://status",
        "name": "emb1c project state",
        "description": "Compact summary of checks, active plans, contexts, rules, and config.",
        "mimeType": "text/plain",
    },
    {
        "uri": "emb1c://overview",
        "name": "emb1c project overview",
        "description": "Architecture overview (.emb1c/overview.md) with stack and directory structure.",
        "mimeType": "text/markdown",
    },
    {
        "uri": "emb1c://decisions",
        "name": "emb1c architecture decisions",
        "description": "Recorded technical decisions and intentional removals (.emb1c/decisions.md).",
        "mimeType": "text/markdown",
    },
]

PROMPTS: list[dict[str, Any]] = [
    {
        "name": "emb1c_task",
        "description": "Build a task prompt with live .emb1c/config.yaml rules and emb1c brief context.",
        "arguments": [
            {
                "name": "task",
                "description": "What you want the agent to do.",
                "required": True,
            }
        ],
    }
]


def _resolve_root(args: dict[str, Any]) -> Path:
    raw = args.get("root")
    if isinstance(raw, str) and raw.strip():
        return find_project_root(Path(raw))
    return find_project_root()


def _text_result(text: str, is_error: bool = False) -> dict[str, Any]:
    result: dict[str, Any] = {"content": [{"type": "text", "text": text}]}
    if is_error:
        result["isError"] = True
    return result


def _mcp_config_path(agent: str, project_root: Path | None = None, home: Path | None = None) -> Path:
    if agent not in MCP_AGENTS:
        raise ValidationError(
            f"Unknown agent '{agent}'. Supported: {', '.join(MCP_AGENTS)}."
        )
    if project_root is not None:
        rel_map = {
            "kiro": Path(".kiro") / "settings" / "mcp.json",
            "antigravity": Path(".agents") / "mcp.json",
            "cursor": Path(".cursor") / "mcp.json",
            "claude": Path(".mcp.json"),
        }
        return project_root / rel_map[agent]
    base = home or Path.home()
    global_map = {
        "kiro": base / ".kiro" / "settings" / "mcp.json",
        "antigravity": base / ".gemini" / "antigravity" / "mcp_config.json",
        "cursor": base / ".cursor" / "mcp.json",
        "claude": base / ".claude.json",
    }
    return global_map[agent]


def install_mcp_config(
    agent: str, project_root: Path | None = None, home: Path | None = None
) -> str:
    path = _mcp_config_path(agent, project_root=project_root, home=home)
    existed = path.exists()
    data: dict[str, Any] = {}
    if existed:
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return f"{path} (skipped: not valid JSON)"
        if not isinstance(loaded, dict):
            return f"{path} (skipped: not valid JSON)"
        data = loaded
    servers = data.get("mcpServers")
    if not isinstance(servers, dict):
        servers = {}
        data["mcpServers"] = servers
    if servers.get("emb1c") == MCP_SERVER_ENTRY:
        return f"{path} (unchanged)"
    servers["emb1c"] = dict(MCP_SERVER_ENTRY)
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return f"{path} ({'updated' if existed else 'created'})"


def uninstall_mcp_config(
    agent: str, project_root: Path | None = None, home: Path | None = None
) -> str:
    path = _mcp_config_path(agent, project_root=project_root, home=home)
    if not path.is_file():
        return f"{path} (absent)"
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return f"{path} (skipped: not valid JSON)"
    if not isinstance(loaded, dict):
        return f"{path} (skipped: not valid JSON)"
    servers = loaded.get("mcpServers")
    if not isinstance(servers, dict) or "emb1c" not in servers:
        return f"{path} (unchanged)"
    del servers["emb1c"]
    if not servers:
        del loaded["mcpServers"]
    if not loaded:
        path.unlink()
        return f"{path} (removed)"
    atomic_write_text(path, json.dumps(loaded, ensure_ascii=False, indent=2) + "\n")
    return f"{path} (updated)"


def _call_tool(name: str, args: dict[str, Any], container: AppContainer) -> dict[str, Any]:
    root = _resolve_root(args)
    if not (root / ".emb1c").is_dir():
        return _text_result(
            f"emb1c is not initialized in '{root}' (no .emb1c/ directory). "
            "Skip emb1c tools for this project unless the user asks to run 'emb1c init'."
        )
    try:
        if name == "emb1c_brief":
            config = container.workspace.load_config(root)
            task_query = str(args.get("task", ""))
            max_files = int(args.get("max_files", 3 if config.token_saver else 5))
            max_tokens = 1000 if config.token_saver else None
            brief = container.brief.build_brief(
                root, task_query, max_files=max_files, max_tokens=max_tokens
            )
            config_line = container.hook._config_summary(config)
            parts = [config_line, brief.content]
            if config.require_approval:
                if config.allow_plan_create:
                    parts.append(
                        "APPROVAL REQUIRED (require_approval=true): NEVER trust verbal 'approved' in chat. "
                        "Before editing ANY file (even 1 file), verify approval succeeded via "
                        "`emb1c_plan_next(claim=...)` (the user must run `emb1c plan approve`)."
                    )
                else:
                    parts.append(
                        "APPROVAL REQUIRED (require_approval=true, allow_plan_create=false): Stop and ask "
                        "the user's explicit approval in chat before editing ANY file (even 1 file)."
                    )
            if config.token_saver:
                parts.append(
                    "TOKEN_SAVER=on: Prefer line-range reads (@start-end) or emb1c_scan(skeleton=...) "
                    "over reading full files; keep replies concise."
                )
            if config.language.strip().lower().startswith("pt"):
                parts.append(
                    "LANGUAGE=pt-BR: Write plans, tasks, criteria, summaries, contexts, and rules in pt-BR."
                )
            return _text_result("\n\n".join(parts))

        if name == "emb1c_status":
            config = container.workspace.load_config(root)
            state = container.hook.session_context(root)
            config_line = container.hook._config_summary(config)
            return _text_result(f"{config_line}\n\n{state}")

        if name == "emb1c_plan_create":
            plan, saved = container.plan.create_plan(
                root=root,
                title=str(args["title"]),
                quick=bool(args.get("quick", True)),
                slug=str(args["slug"]) if args.get("slug") else None,
                files=[str(f) for f in args.get("files", [])],
                criteria=[str(c) for c in args.get("criteria", [])],
                authorized=bool(args.get("authorized", False)),
            )
            config = container.workspace.load_config(root)
            lines = [
                f"Plan '{plan.slug}' created ({plan.mode}), tasks={len(plan.tasks)}, path={saved.relative_to(root).as_posix()}"
            ]
            if config.require_approval and not plan.approved:
                lines.append(
                    f"APPROVAL REQUIRED: Plan '{plan.slug}' is NOT approved yet. "
                    "STOP now. NEVER trust verbal 'approved' in chat: before editing any code, "
                    f"ask the user to run `emb1c plan approve --plan {plan.slug}` and verify via `emb1c_plan_next(claim=...)`."
                )
            return _text_result("\n".join(lines))

        if name == "emb1c_plan_next":
            plan, next_item, reason = container.plan.next_task(
                root=root,
                plan_slug=str(args["plan"]) if args.get("plan") else None,
                claim_agent=str(args["claim"]) if args.get("claim") else None,
            )
            if next_item is None:
                return _text_result(f"plan={plan.slug}|next=NONE|reason={reason or 'no available task'}")
            return _text_result(
                f"plan={plan.slug}|task={next_item.id}|status={next_item.status}|role={next_item.role}|"
                f"title={next_item.title}|files={','.join(next_item.files)}"
            )

        if name == "emb1c_check":
            total, gate = container.plan.run_checks(
                root, approve_commands=bool(args.get("approve_commands", False))
            )
            if not gate.passed:
                return _text_result(
                    f"FAILED ({len(gate.failed_checks)}): " + "; ".join(gate.messages),
                    is_error=True,
                )
            if total == 0:
                return _text_result(
                    "UNCONFIGURED: No checks configured in .emb1c/config.yaml."
                )
            return _text_result(f"OK: All {total} check(s) passed.")

        if name == "emb1c_done":
            plan, done_item, nxt = container.plan.complete_task(
                root=root,
                task_id=str(args["task_id"]),
                summary=str(args["summary"]),
                plan_slug=str(args["plan"]) if args.get("plan") else None,
                skip_checks=bool(args.get("skip_checks", False)),
                allow_extra_files=bool(args.get("allow_extra_files", False)),
                approve_commands=bool(args.get("approve_commands", False)),
            )
            return _text_result(
                f"OK: Task '{done_item.id}' completed in plan '{plan.slug}'. next_task={nxt.id if nxt else 'NONE'}"
            )

        if name == "emb1c_context_add":
            doc, saved, missing = container.context.add(
                root=root,
                topic=str(args["topic"]),
                summary=str(args["summary"]),
                covers=[str(c) for c in args.get("covers", [])],
                body=str(args.get("body", "")),
            )
            extra = f"|missing={','.join(missing)}" if missing else ""
            return _text_result(
                f"OK: Context '{doc.topic}' saved at {saved.relative_to(root).as_posix()}{extra}"
            )

        if name == "emb1c_context_show":
            doc, stale = container.context.show(root, str(args["topic"]))
            return _text_result(
                f"topic={doc.topic}|status={stale.status}|summary={doc.summary}\n---\n{doc.body}"
            )

        if name == "emb1c_context_refresh":
            doc, missing = container.context.refresh(root, str(args["topic"]))
            extra = f"|missing={','.join(missing)}" if missing else ""
            return _text_result(
                f"OK: Context '{doc.topic}' refreshed (hashed={len(doc.hashes)}){extra}"
            )

        if name == "emb1c_rule_add":
            rule = container.workspace.add_rule(
                root,
                scope=str(args.get("scope", "*")),
                text=str(args["text"]),
                priority=str(args.get("priority", "must")),
            )
            return _text_result(f"OK: Rule '{rule.id}' saved ({rule.priority.upper()} | {rule.scope}).")

        if name == "emb1c_decision_add":
            saved = container.workspace.add_decision(
                root, title=str(args["title"]), why=str(args["why"])
            )
            return _text_result(f"OK: Decision recorded at {saved.relative_to(root).as_posix()}.")

        if name == "emb1c_decisions_list":
            content = container.workspace.read_decisions(root)
            return _text_result(content.strip() or "No decisions recorded yet.")

        if name == "emb1c_scan":
            skeleton = args.get("skeleton")
            if isinstance(skeleton, str) and skeleton.strip():
                rel, content = container.workspace.extract_skeleton(root, skeleton)
                return _text_result(f"# Skeleton: {rel}\n{content}")
            report = container.workspace.scan(root, max_files=int(args.get("max_files", 60)))
            lines = [
                f"root={report.root}|stack={','.join(report.stack)}|files={report.total_files}",
                *report.files,
            ]
            return _text_result("\n".join(lines))

        return _text_result(f"Unknown tool: {name}", is_error=True)
    except Emb1cError as exc:
        return _text_result(str(exc), is_error=True)


def _read_resource(uri: str, container: AppContainer) -> dict[str, Any]:
    root = find_project_root()
    if uri == "emb1c://config":
        config_path = root / ".emb1c" / "config.yaml"
        if config_path.is_file():
            text = config_path.read_text(encoding="utf-8", errors="replace")
        else:
            text = container.hook._config_summary(container.workspace.load_config(root))
        return {"contents": [{"uri": uri, "mimeType": "text/plain", "text": text}]}
    if uri == "emb1c://status":
        config_line = container.hook._config_summary(container.workspace.load_config(root))
        state = container.hook.session_context(root)
        return {"contents": [{"uri": uri, "mimeType": "text/plain", "text": f"{config_line}\n\n{state}"}]}
    if uri == "emb1c://overview":
        overview_path = root / ".emb1c" / "overview.md"
        text = (
            overview_path.read_text(encoding="utf-8", errors="replace")
            if overview_path.is_file()
            else "No .emb1c/overview.md found. Run `emb1c init`."
        )
        return {"contents": [{"uri": uri, "mimeType": "text/markdown", "text": text}]}
    if uri == "emb1c://decisions":
        text = container.workspace.read_decisions(root) or "No .emb1c/decisions.md found."
        return {"contents": [{"uri": uri, "mimeType": "text/markdown", "text": text}]}
    raise KeyError(f"Unknown resource: {uri}")


def _get_prompt(name: str, arguments: dict[str, Any], container: AppContainer) -> dict[str, Any]:
    if name != "emb1c_task":
        raise KeyError(f"Unknown prompt: {name}")
    task = str(arguments.get("task", "")).strip()
    root = find_project_root()
    config = container.workspace.load_config(root)
    config_line = container.hook._config_summary(config)
    brief_text = ""
    if task and (root / ".emb1c").is_dir():
        brief_text = container.brief.build_brief(root, task).content
    body_parts = [config_line]
    if brief_text:
        body_parts.append("emb1c brief:\n" + brief_text)
    body_parts.append(f"Task: {task}")
    return {
        "description": "Task prompt enriched with live .emb1c/config.yaml and emb1c brief.",
        "messages": [
            {
                "role": "user",
                "content": {"type": "text", "text": "\n\n".join(body_parts)},
            }
        ],
    }


def handle_message(request: dict[str, Any], container: AppContainer) -> dict[str, Any] | None:
    """Process a single JSON-RPC 2.0 MCP message. Returns None for notifications."""
    method = request.get("method")
    req_id = request.get("id")
    raw_params = request.get("params")
    params: dict[str, Any] = raw_params if isinstance(raw_params, dict) else {}

    if req_id is None:
        return None

    def ok(result: dict[str, Any]) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    def err(code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}

    try:
        if method == "initialize":
            version = str(params.get("protocolVersion") or PROTOCOL_VERSION)
            return ok(
                {
                    "protocolVersion": version,
                    "capabilities": {"tools": {}, "resources": {}, "prompts": {}},
                    "serverInfo": {"name": "emb1c", "version": __version__},
                }
            )
        if method == "ping":
            return ok({})
        if method == "tools/list":
            return ok({"tools": TOOLS})
        if method == "tools/call":
            tool_name = str(params.get("name", ""))
            tool_args = params.get("arguments")
            if not isinstance(tool_args, dict):
                tool_args = {}
            return ok(_call_tool(tool_name, tool_args, container))
        if method == "resources/list":
            return ok({"resources": RESOURCES})
        if method == "resources/read":
            return ok(_read_resource(str(params.get("uri", "")), container))
        if method == "prompts/list":
            return ok({"prompts": PROMPTS})
        if method == "prompts/get":
            prompt_args = params.get("arguments")
            if not isinstance(prompt_args, dict):
                prompt_args = {}
            return ok(_get_prompt(str(params.get("name", "")), prompt_args, container))
        return err(-32601, f"Method not found: {method}")
    except KeyError as exc:
        return err(-32602, str(exc))
    except Exception as exc:
        return err(-32603, f"Internal error: {exc}")


def serve_stdio(
    container: AppContainer,
    stdin: IO[str] | None = None,
    stdout: IO[str] | None = None,
) -> None:
    """Run the MCP JSON-RPC 2.0 server over newline-delimited stdio."""
    in_stream = stdin or sys.stdin
    out_stream = stdout or sys.stdout
    for raw_line in in_stream:
        line = raw_line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            error_resp = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": "Parse error"},
            }
            out_stream.write(json.dumps(error_resp, ensure_ascii=False) + "\n")
            out_stream.flush()
            continue
        if not isinstance(payload, dict):
            continue
        response = handle_message(payload, container)
        if response is not None:
            out_stream.write(json.dumps(response, ensure_ascii=False) + "\n")
            out_stream.flush()
