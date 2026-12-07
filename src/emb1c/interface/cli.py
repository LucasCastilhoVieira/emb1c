from __future__ import annotations

import re
import sys
from pathlib import Path

import typer

from emb1c import __version__
from emb1c.domain.errors import Emb1cError, QualityGateError
from emb1c.infrastructure.fs_store import find_project_root
from emb1c.interface.container import AppContainer, build_container
from emb1c.interface.hooks import AGENTS, MAX_STDIN_CHARS, run_hook
from emb1c.interface.mcp_server import (
    MCP_CONFIG_SNIPPET,
    install_mcp_config,
    serve_stdio,
    uninstall_mcp_config,
)
from emb1c.interface.output import (
    OutputMode,
    render_brief,
    render_context_doc,
    render_context_list,
    render_message,
    render_pack,
    render_plans_list,
    render_rules_list,
    render_scan,
    render_skeleton,
    render_status,
    render_task_brief,
    resolve_output_mode,
)

app = typer.Typer(
    name="emb1c",
    help="Zero-LLM CLI for AI coding agent orchestration, shared memory (.emb1c/), and token-budgeted context packing.",
    no_args_is_help=True,
)
context_app = typer.Typer(
    name="context",
    help="Manage shared project memory in .emb1c/general-context/.",
    no_args_is_help=True,
)
plan_app = typer.Typer(
    name="plan",
    help="Create plans, manage tasks, and coordinate multi-agents (--claim).",
    no_args_is_help=True,
)
rule_app = typer.Typer(
    name="rule",
    help="Manage path-scoped rules and pitfalls in .emb1c/rules.yaml.",
    no_args_is_help=True,
)
decision_app = typer.Typer(
    name="decision",
    help="Record architecture decisions and intentional removals in .emb1c/decisions.md.",
    no_args_is_help=True,
)
hook_app = typer.Typer(
    name="hook",
    help="Entry points for agent hooks. They read JSON on stdin and never fail the agent.",
    no_args_is_help=True,
)
app.add_typer(context_app, name="context")
app.add_typer(plan_app, name="plan")
app.add_typer(rule_app, name="rule")
app.add_typer(decision_app, name="decision")
app.add_typer(hook_app, name="hook")


def _with_language_details(
    container: AppContainer, root: Path, details: dict[str, object], mode: OutputMode
) -> dict[str, object]:
    if mode == "plain":
        lang = container.workspace.load_config(root).language
        if lang.strip().lower().startswith("pt"):
            details["language"] = lang
    return details


def _fail(exc: Emb1cError, mode: OutputMode) -> None:
    if isinstance(exc, QualityGateError):
        render_message(
            str(exc),
            details={
                "failed_checks": exc.failed_checks,
                "out_of_scope_files": exc.out_of_scope_files,
                "reasons": exc.reasons,
            },
            mode=mode,
            ok=False,
        )
    else:
        render_message(str(exc), mode=mode, ok=False)
    raise typer.Exit(code=1)


def _use_utf8_output() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                continue


def _version_callback(value: bool) -> None:
    if value:
        print(f"emb1c {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: bool = typer.Option(
        False,
        "--version",
        "-V",
        help="Show emb1c version.",
        callback=_version_callback,
        is_eager=True,
    ),
) -> None:
    _use_utf8_output()


@app.command(help="Initialize .emb1c/ workspace and sync AGENTS.md.")
def init(
    no_sync: bool = typer.Option(False, "--no-sync", help="Skip generating or updating AGENTS.md."),
    language: str = typer.Option(
        "en",
        "--language",
        "-l",
        help="Language for generated templates and agent instructions (e.g. en, pt-BR).",
    ),
    plain: bool = typer.Option(False, "--plain", help="Compact plain-text output for agents."),
    as_json: bool = typer.Option(False, "--json", help="Structured JSON output."),
) -> None:
    mode = resolve_output_mode(plain=plain, as_json=as_json)
    container = build_container()
    root = Path.cwd().resolve()
    try:
        details = container.workspace.init(root, sync_agents=not no_sync, language=language)
    except Emb1cError as exc:
        _fail(exc, mode)
    render_message("Workspace .emb1c initialized.", details=details, mode=mode)


@app.command(help="Remove .emb1c/, the emb1c block in AGENTS.md and the .gitignore entries added by init.")
def remove(
    yes: bool = typer.Option(False, "--yes", "-y", help="Do not ask for confirmation."),
    plain: bool = typer.Option(False, "--plain", help="Compact plain-text output for agents."),
    as_json: bool = typer.Option(False, "--json", help="Structured JSON output."),
) -> None:
    mode = resolve_output_mode(plain=plain, as_json=as_json)
    container = build_container()
    root = find_project_root()
    if not yes:
        typer.confirm(
            f"Delete {root / '.emb1c'} (contexts, plans, rules, config) and the emb1c "
            "entries in AGENTS.md and .gitignore?",
            abort=True,
        )
    details = container.workspace.remove(root)
    render_message("Workspace .emb1c removed.", details=details, mode=mode)


@app.command(help="Create or update the compact emb1c protocol in AGENTS.md.")
def sync(
    plain: bool = typer.Option(False, "--plain", help="Compact plain-text output for agents."),
    as_json: bool = typer.Option(False, "--json", help="Structured JSON output."),
) -> None:
    mode = resolve_output_mode(plain=plain, as_json=as_json)
    container = build_container()
    root = find_project_root()
    agents_path, action = container.workspace.sync(root)
    render_message(
        f"AGENTS.md synced ({action}).",
        details={"root": str(root), "path": str(agents_path), "action": action},
        mode=mode,
    )


@context_app.command("list")
def context_list(
    plain: bool = typer.Option(False, "--plain", help="Compact plain-text output for agents."),
    as_json: bool = typer.Option(False, "--json", help="Structured JSON output."),
) -> None:
    mode = resolve_output_mode(plain=plain, as_json=as_json)
    container = build_container()
    try:
        items = container.context.list_with_status(find_project_root())
    except Emb1cError as exc:
        _fail(exc, mode)
    render_context_list(items, mode=mode)


@context_app.command("add")
def context_add(
    topic: str = typer.Argument(..., help="Context topic slug (e.g. api-rules, auth-flow)."),
    summary: str = typer.Option(..., "--summary", "-s", help="One-line summary for INDEX.md."),
    covers: list[str] = typer.Option(
        [], "--covers", "-c", help="Covered source file path (repeatable)."
    ),
    body: str = typer.Option("", "--body", "-b", help="Markdown body content."),
    body_file: Path | None = typer.Option(
        None, "--body-file", help="Read markdown body from a file."
    ),
    plain: bool = typer.Option(False, "--plain", help="Compact plain-text output for agents."),
    as_json: bool = typer.Option(False, "--json", help="Structured JSON output."),
) -> None:
    mode = resolve_output_mode(plain=plain, as_json=as_json)
    container = build_container()
    root = find_project_root()
    try:
        doc, saved_path, missing = container.context.add(
            root=root,
            topic=topic,
            summary=summary,
            covers=covers,
            body=body,
            body_file=body_file,
        )
    except Emb1cError as exc:
        _fail(exc, mode)

    details: dict[str, object] = {
        "root": str(root),
        "topic": doc.topic,
        "path": saved_path.relative_to(root).as_posix(),
        "hashed_files": list(doc.hashes.keys()),
    }
    if missing:
        details["missing_files"] = missing
    render_message(
        f"Context '{doc.topic}' saved.",
        details=_with_language_details(container, root, details, mode),
        mode=mode,
    )


@context_app.command(
    "append", help="Add one short note to an existing context (keeps its STALE tracking)."
)
def context_append(
    topic: str = typer.Argument(..., help="Existing context topic slug."),
    note: str = typer.Argument(..., help="One fact worth keeping, in a sentence (500 chars max)."),
    covers: list[str] = typer.Option(
        [], "--covers", "-c", help="Source file the note is about (repeatable)."
    ),
    plain: bool = typer.Option(False, "--plain", help="Compact plain-text output for agents."),
    as_json: bool = typer.Option(False, "--json", help="Structured JSON output."),
) -> None:
    mode = resolve_output_mode(plain=plain, as_json=as_json)
    container = build_container()
    root = find_project_root()
    try:
        doc, added, missing = container.context.append(root, topic, note, covers)
    except Emb1cError as exc:
        _fail(exc, mode)
    details: dict[str, object] = {
        "root": str(root),
        "topic": doc.topic,
        "added_covers": added,
        "body_chars": len(doc.body),
    }
    if missing:
        details["missing_files"] = missing
    render_message(
        f"Note added to '{doc.topic}'.",
        details=_with_language_details(container, root, details, mode),
        mode=mode,
    )


@context_app.command("show")
def context_show(
    topic: str = typer.Argument(..., help="Context topic slug."),
    plain: bool = typer.Option(False, "--plain", help="Compact plain-text output for agents."),
    as_json: bool = typer.Option(False, "--json", help="Structured JSON output."),
) -> None:
    mode = resolve_output_mode(plain=plain, as_json=as_json)
    container = build_container()
    try:
        doc, stale = container.context.show(find_project_root(), topic)
    except Emb1cError as exc:
        _fail(exc, mode)
    render_context_doc(doc, stale, mode=mode)


@context_app.command(
    "refresh",
    help="Recalculate hashes of a STALE context after confirming it still matches the files.",
)
def context_refresh(
    topic: str = typer.Argument(..., help="Context topic slug."),
    plain: bool = typer.Option(False, "--plain", help="Compact plain-text output for agents."),
    as_json: bool = typer.Option(False, "--json", help="Structured JSON output."),
) -> None:
    mode = resolve_output_mode(plain=plain, as_json=as_json)
    container = build_container()
    root = find_project_root()
    try:
        doc, changed = container.context.refresh(root, topic)
    except Emb1cError as exc:
        _fail(exc, mode)
    render_message(
        f"Context '{doc.topic}' refreshed.",
        details={
            "root": str(root),
            "topic": doc.topic,
            "acknowledged_changes": changed,
            "hashed_files": list(doc.hashes.keys()),
        },
        mode=mode,
    )


@context_app.command("remove")
def context_remove(
    topic: str = typer.Argument(..., help="Context topic slug to delete."),
    plain: bool = typer.Option(False, "--plain", help="Compact plain-text output for agents."),
    as_json: bool = typer.Option(False, "--json", help="Structured JSON output."),
) -> None:
    mode = resolve_output_mode(plain=plain, as_json=as_json)
    container = build_container()
    root = find_project_root()
    try:
        slug = container.context.remove(root, topic)
    except Emb1cError as exc:
        _fail(exc, mode)
    render_message(f"Context '{slug}' removed.", details={"root": str(root), "topic": slug}, mode=mode)


@plan_app.command("list")
def plan_list(
    plain: bool = typer.Option(False, "--plain", help="Compact plain-text output for agents."),
    as_json: bool = typer.Option(False, "--json", help="Structured JSON output."),
) -> None:
    mode = resolve_output_mode(plain=plain, as_json=as_json)
    container = build_container()
    try:
        plans = container.plan.list_plans(find_project_root())
    except Emb1cError as exc:
        _fail(exc, mode)
    render_plans_list(plans, mode=mode)


@plan_app.command("create")
def plan_create(
    title: str = typer.Argument(..., help="Feature or request title."),
    quick: bool = typer.Option(
        False, "--quick", "-q", help="Lightweight single-task mode (creates TASK.md)."
    ),
    slug: str | None = typer.Option(None, "--slug", help="Custom plan directory slug."),
    role: str = typer.Option("coder", "--role", "-r", help="Task role for --quick mode."),
    files: list[str] = typer.Option([], "--file", "-f", help="Target file(s) for --quick mode."),
    criteria: list[str] = typer.Option(
        [], "--criteria", "-c", help="Acceptance criteria for --quick mode."
    ),
    authorized: bool = typer.Option(
        False,
        "--authorized",
        help="Confirm user authorization when allow_plan_create is false.",
    ),
    plain: bool = typer.Option(False, "--plain", help="Compact plain-text output for agents."),
    as_json: bool = typer.Option(False, "--json", help="Structured JSON output."),
) -> None:
    mode = resolve_output_mode(plain=plain, as_json=as_json)
    container = build_container()
    root = find_project_root()
    try:
        plan, saved = container.plan.create_plan(
            root=root,
            title=title,
            quick=quick,
            slug=slug,
            role=role,
            files=files,
            criteria=criteria,
            authorized=authorized,
        )
    except Emb1cError as exc:
        _fail(exc, mode)

    config = container.workspace.load_config(root)
    details: dict[str, object] = {
        "root": str(root),
        "slug": plan.slug,
        "mode": plan.mode,
        "path": saved.relative_to(root).as_posix(),
        "tasks": len(plan.tasks),
    }
    if config.require_approval and not plan.approved:
        details["approval_required"] = True
        details["warning"] = (
            f"APPROVAL REQUIRED: Plan '{plan.slug}' is not approved yet. "
            f"Stop and ask the user to review PLAN.md/TASK.md and run "
            f"'emb1c plan approve --plan {plan.slug}' before editing any code."
        )
    if config.language.strip().lower().startswith("pt"):
        details["language"] = config.language
        details["language_note"] = (
            "Write plan/task titles, criteria, summaries, contexts, and rules in pt-BR."
        )
    if re.search(r"\s+(?:\+|e|and)\s+", title, re.IGNORECASE):
        details["split_warning"] = (
            "Plan title appears to combine multiple objectives ('+' / 'e' / 'and'); "
            "consider splitting into separate plans."
        )
    render_message(
        f"Plan '{plan.slug}' created ({plan.mode}).",
        details=details,
        mode=mode,
    )


@plan_app.command("add-task")
def plan_add_task(
    title: str = typer.Argument(..., help="Task title."),
    plan_slug: str | None = typer.Option(None, "--plan", "-p", help="Plan slug (default: active)."),
    role: str = typer.Option("coder", "--role", "-r", help="Role: architect, coder, tester, or reviewer."),
    depends: list[str] = typer.Option([], "--depends", "-d", help="Dependency task ID(s)."),
    files: list[str] = typer.Option([], "--file", "-f", help="Target file(s) for this task."),
    criteria: list[str] = typer.Option([], "--criteria", "-c", help="Acceptance criteria."),
    plain: bool = typer.Option(False, "--plain", help="Compact plain-text output for agents."),
    as_json: bool = typer.Option(False, "--json", help="Structured JSON output."),
) -> None:
    mode = resolve_output_mode(plain=plain, as_json=as_json)
    container = build_container()
    root = find_project_root()
    try:
        plan, task = container.plan.add_task(
            root=root,
            title=title,
            plan_slug=plan_slug,
            role=role,
            depends=depends,
            files=files,
            criteria=criteria,
        )
    except Emb1cError as exc:
        _fail(exc, mode)

    render_message(
        f"Task '{task.id}' added to plan '{plan.slug}'.",
        details=_with_language_details(
            container,
            root,
            {
                "root": str(root),
                "plan": plan.slug,
                "task": task.id,
                "role": task.role,
                "files": task.files,
                "depends_on": task.depends_on,
            },
            mode,
        ),
        mode=mode,
    )


@plan_app.command("next")
def plan_next(
    plan_slug: str | None = typer.Option(None, "--plan", "-p", help="Plan slug (default: active)."),
    claim: str | None = typer.Option(None, "--claim", help="Claim the next free task for this agent."),
    plain: bool = typer.Option(False, "--plain", help="Compact plain-text output for agents."),
    as_json: bool = typer.Option(False, "--json", help="Structured JSON output."),
) -> None:
    mode = resolve_output_mode(plain=plain, as_json=as_json)
    container = build_container()
    root = find_project_root()
    try:
        plan, task, reason = container.plan.next_task(
            root=root, plan_slug=plan_slug, claim_agent=claim
        )
    except Emb1cError as exc:
        _fail(exc, mode)

    if task is None:
        render_message(reason or "No available task.", details={"root": str(root), "plan": plan.slug}, mode=mode, ok=False)
        raise typer.Exit(code=1)

    render_task_brief(plan, task, mode=mode, root=root)


@plan_app.command("approve", help="Approve a plan after reviewing .emb1c/plans/<slug>/PLAN.md.")
def plan_approve(
    plan_slug: str | None = typer.Option(None, "--plan", "-p", help="Plan slug (default: active)."),
    plain: bool = typer.Option(False, "--plain", help="Compact plain-text output for agents."),
    as_json: bool = typer.Option(False, "--json", help="Structured JSON output."),
) -> None:
    mode = resolve_output_mode(plain=plain, as_json=as_json)
    container = build_container()
    root = find_project_root()
    try:
        plan = container.plan.approve_plan(root, plan_slug)
    except Emb1cError as exc:
        _fail(exc, mode)
    render_message(
        f"Plan '{plan.slug}' approved.",
        details={"root": str(root), "plan": plan.slug, "approved_at": plan.approved_at or ""},
        mode=mode,
    )


@plan_app.command("release")
def plan_release(
    task_id: str = typer.Argument(..., help="Task ID to release back to 'todo' (e.g. 01)."),
    plan_slug: str | None = typer.Option(None, "--plan", "-p", help="Plan slug (default: active)."),
    agent: str | None = typer.Option(None, "--agent", help="Current owner of the task."),
    force: bool = typer.Option(False, "--force", help="Release even if owned by another agent."),
    plain: bool = typer.Option(False, "--plain", help="Compact plain-text output for agents."),
    as_json: bool = typer.Option(False, "--json", help="Structured JSON output."),
) -> None:
    mode = resolve_output_mode(plain=plain, as_json=as_json)
    container = build_container()
    root = find_project_root()
    try:
        plan, task = container.plan.release_task(
            root=root,
            task_id=task_id,
            plan_slug=plan_slug,
            agent=agent,
            force=force,
        )
    except Emb1cError as exc:
        _fail(exc, mode)

    render_message(
        f"Task '{task.id}' released.",
        details={"root": str(root), "plan": plan.slug, "task": task.id, "status": task.status},
        mode=mode,
    )


@app.command(help="Run the checks from config.yaml without completing any task.")
def check(
    approve_commands: bool = typer.Option(
        False,
        "--approve-commands",
        "-y",
        help="Approve running configured checks when require_command_approval is true.",
    ),
    plain: bool = typer.Option(False, "--plain", help="Compact plain-text output for agents."),
    as_json: bool = typer.Option(False, "--json", help="Structured JSON output."),
) -> None:
    mode = resolve_output_mode(plain=plain, as_json=as_json)
    container = build_container()
    root = find_project_root()
    try:
        total, gate = container.plan.run_checks(root, approve_commands=approve_commands)
    except Emb1cError as exc:
        _fail(exc, mode)

    if not gate.passed:
        render_message(
            f"{len(gate.failed_checks)} of {max(total, len(gate.failed_checks))} check(s) failed.",
            details={
                "root": str(root),
                "checks": total,
                "failed_checks": gate.failed_checks,
                "reasons": gate.messages,
            },
            mode=mode,
            ok=False,
        )
        raise typer.Exit(code=1)
    if total == 0:
        render_message(
            "UNCONFIGURED: No checks configured in .emb1c/config.yaml. Add test/lint commands under `checks` in .emb1c/config.yaml.",
            details={"root": str(root), "checks": 0, "status": "UNCONFIGURED"},
            mode=mode,
        )
        return
    render_message(f"All {total} check(s) passed.", details={"root": str(root), "checks": total}, mode=mode)


@app.command(help="Grant or revoke ad-hoc write approval when allow_plan_create is false.")
def allow(
    files: list[str] = typer.Option(
        [], "--file", "-f", help="Limit approval to specific file(s)/glob(s) (default: all)."
    ),
    revoke: bool = typer.Option(False, "--revoke", "-r", help="Revoke ad-hoc write approval."),
    plain: bool = typer.Option(False, "--plain", help="Compact plain-text output for agents."),
    as_json: bool = typer.Option(False, "--json", help="Structured JSON output."),
) -> None:
    mode = resolve_output_mode(plain=plain, as_json=as_json)
    container = build_container()
    root = find_project_root()
    if revoke:
        container.hook.revoke_write_approval(root)
        render_message("Ad-hoc write approval revoked.", details={"root": str(root)}, mode=mode)
        return
    scope = container.hook.grant_write_approval(root, files=files or None)
    render_message(
        "Ad-hoc write approval granted.",
        details={"root": str(root), "scope": scope},
        mode=mode,
    )


@app.command(help="Run quality gates, mark task done, and update handoff.md.")
def done(
    task_id: str = typer.Argument(..., help="Completed task ID (e.g. 01)."),
    summary: str = typer.Option(..., "--summary", "-s", help="Short summary written to handoff.md."),
    plan_slug: str | None = typer.Option(None, "--plan", "-p", help="Plan slug (default: active)."),
    skip_checks: bool = typer.Option(False, "--skip-checks", help="Skip checks from config.yaml."),
    allow_extra_files: bool = typer.Option(
        False, "--allow-extra-files", help="Allow completion with changes outside task files."
    ),
    approve_commands: bool = typer.Option(
        False,
        "--approve-commands",
        "-y",
        help="Approve running configured checks when require_command_approval is true.",
    ),
    plain: bool = typer.Option(False, "--plain", help="Compact plain-text output for agents."),
    as_json: bool = typer.Option(False, "--json", help="Structured JSON output."),
) -> None:
    mode = resolve_output_mode(plain=plain, as_json=as_json)
    container = build_container()
    root = find_project_root()
    try:
        plan, task, nxt = container.plan.complete_task(
            root=root,
            task_id=task_id,
            summary=summary,
            plan_slug=plan_slug,
            skip_checks=skip_checks,
            allow_extra_files=allow_extra_files,
            approve_commands=approve_commands,
        )
    except Emb1cError as exc:
        _fail(exc, mode)

    config = container.workspace.load_config(root)
    done_details: dict[str, object] = {
        "root": str(root),
        "plan": plan.slug,
        "task": task.id,
        "next_task": nxt.id if nxt else "NONE",
        "handoff": f".emb1c/plans/{plan.slug}/handoff.md",
    }
    if all(t.status == "done" for t in plan.tasks) and config.completed_plans != "keep":
        done_details["plan_cleanup"] = config.completed_plans
    render_message(
        f"Task '{task.id}' completed.",
        details=done_details,
        mode=mode,
    )


@app.command(help="Show active plan progress and stale context warnings.")
def status(
    plan_slug: str | None = typer.Option(None, "--plan", "-p", help="Plan slug (default: active)."),
    plain: bool = typer.Option(False, "--plain", help="Compact plain-text output for agents."),
    as_json: bool = typer.Option(False, "--json", help="Structured JSON output."),
) -> None:
    mode = resolve_output_mode(plain=plain, as_json=as_json)
    container = build_container()
    root = find_project_root()
    try:
        plan, contexts, stale_claims = container.plan.get_status(root, plan_slug=plan_slug)
    except Emb1cError as exc:
        _fail(exc, mode)
    render_status(plan, contexts, mode=mode, stale_claims=stale_claims, root=root)


@app.command(help="Scan repository locally (0 tokens) or extract a code skeleton.")
def scan(
    max_files: int = typer.Option(
        60, "--max-files", help="Maximum entries (files or directory summaries) to list."
    ),
    skeleton: str | None = typer.Option(
        None, "--skeleton", "-k", help="Extract code skeleton (signatures/types) of one file."
    ),
    plain: bool = typer.Option(False, "--plain", help="Compact plain-text output for agents."),
    as_json: bool = typer.Option(False, "--json", help="Structured JSON output."),
) -> None:
    mode = resolve_output_mode(plain=plain, as_json=as_json)
    container = build_container()
    root = find_project_root()

    if skeleton:
        try:
            rel, content = container.workspace.extract_skeleton(root, skeleton)
        except Emb1cError as exc:
            _fail(exc, mode)
        render_skeleton(rel, content, mode=mode)
        return

    report = container.workspace.scan(root, max_files=max_files)
    render_scan(report, mode=mode)


@rule_app.command("add")
def rule_add(
    text: str = typer.Argument(..., help="Short rule or pitfall description."),
    scope: str = typer.Option("*", "--scope", "-s", help="Glob scope (e.g. src/api/*)."),
    priority: str = typer.Option("must", "--priority", "-p", help="Rule priority: must or prefer."),
    plain: bool = typer.Option(False, "--plain", help="Compact plain-text output for agents."),
    as_json: bool = typer.Option(False, "--json", help="Structured JSON output."),
) -> None:
    mode = resolve_output_mode(plain=plain, as_json=as_json)
    container = build_container()
    root = find_project_root()
    try:
        rule = container.workspace.add_rule(root, scope=scope, text=text, priority=priority)
    except Emb1cError as exc:
        _fail(exc, mode)

    render_message(
        f"Rule '{rule.id}' saved.",
        details=_with_language_details(
            container,
            root,
            {
                "root": str(root),
                "id": rule.id,
                "priority": rule.priority,
                "scope": rule.scope,
                "text": rule.text,
            },
            mode,
        ),
        mode=mode,
    )


@decision_app.command("add")
def decision_add(
    title: str = typer.Argument(..., help="Short decision title (e.g. Unified photo endpoint)."),
    why: str = typer.Option(..., "--why", "-w", help="Reason / why not to undo this decision."),
    plain: bool = typer.Option(False, "--plain", help="Compact plain-text output for agents."),
    as_json: bool = typer.Option(False, "--json", help="Structured JSON output."),
) -> None:
    mode = resolve_output_mode(plain=plain, as_json=as_json)
    container = build_container()
    root = find_project_root()
    try:
        path = container.workspace.add_decision(root, title=title, why=why)
    except Emb1cError as exc:
        _fail(exc, mode)
    render_message(
        f"Decision '{title.strip()}' recorded.",
        details={"root": str(root), "path": path.relative_to(root).as_posix()},
        mode=mode,
    )


@decision_app.command("list")
def decision_list(
    plain: bool = typer.Option(False, "--plain", help="Compact plain-text output for agents."),
    as_json: bool = typer.Option(False, "--json", help="Structured JSON output."),
) -> None:
    mode = resolve_output_mode(plain=plain, as_json=as_json)
    container = build_container()
    root = find_project_root()
    content = container.workspace.read_decisions(root)
    if mode == "json":
        from emb1c.interface.output import render_json

        render_json({"root": str(root), "content": content})
        return
    print(content.strip() if content.strip() else "EMPTY: no decisions recorded")


@rule_app.command("remove")
def rule_remove(
    rule_id: str = typer.Argument(..., help="Rule ID to delete (e.g. R01 or 1)."),
    plain: bool = typer.Option(False, "--plain", help="Compact plain-text output for agents."),
    as_json: bool = typer.Option(False, "--json", help="Structured JSON output."),
) -> None:
    mode = resolve_output_mode(plain=plain, as_json=as_json)
    container = build_container()
    root = find_project_root()
    try:
        rule = container.workspace.remove_rule(root, rule_id)
    except Emb1cError as exc:
        _fail(exc, mode)
    render_message(
        f"Rule '{rule.id}' removed.",
        details={"root": str(root), "id": rule.id, "scope": rule.scope, "text": rule.text},
        mode=mode,
    )


@rule_app.command("list")
def rule_list(
    plain: bool = typer.Option(False, "--plain", help="Compact plain-text output for agents."),
    as_json: bool = typer.Option(False, "--json", help="Structured JSON output."),
) -> None:
    mode = resolve_output_mode(plain=plain, as_json=as_json)
    container = build_container()
    try:
        rules = container.workspace.list_rules(find_project_root())
    except Emb1cError as exc:
        _fail(exc, mode)
    render_rules_list(rules, mode=mode)


@app.command(help="Find the most likely files for a task (local index, 0 tokens) with scoped rules and context.")
def brief(
    task: str = typer.Argument(..., help="Task description, in plain words."),
    max_files: int = typer.Option(5, "--files", "-n", min=1, help="Maximum candidate files."),
    max_tokens: int | None = typer.Option(None, "--max-tokens", "-m", help="Token budget limit."),
    plain: bool = typer.Option(False, "--plain", help="Compact plain-text output for agents."),
    as_json: bool = typer.Option(False, "--json", help="Structured JSON output."),
) -> None:
    mode = resolve_output_mode(plain=plain, as_json=as_json)
    container = build_container()
    try:
        result = container.brief.build_brief(
            root=find_project_root(),
            task=task,
            max_files=max_files,
            max_tokens=max_tokens,
        )
    except Emb1cError as exc:
        _fail(exc, mode)
    render_brief(result, mode=mode)


@app.command(help="Build a token-budgeted context pack for a task.")
def pack(
    task_id: str = typer.Option(..., "--task", "-t", help="Task ID (e.g. 01)."),
    plan_slug: str | None = typer.Option(None, "--plan", "-p", help="Plan slug (default: active)."),
    max_tokens: int | None = typer.Option(None, "--max-tokens", "-m", help="Token budget limit."),
    plain: bool = typer.Option(False, "--plain", help="Compact plain-text output for agents."),
    as_json: bool = typer.Option(False, "--json", help="Structured JSON output."),
) -> None:
    mode = resolve_output_mode(plain=plain, as_json=as_json)
    container = build_container()
    try:
        result = container.pack.build_pack(
            root=find_project_root(),
            task_id=task_id,
            plan_slug=plan_slug,
            max_tokens=max_tokens,
        )
    except Emb1cError as exc:
        _fail(exc, mode)
    render_pack(result, mode=mode)



def _hook(event: str, agent: str) -> None:
    raw = "" if sys.stdin is None or sys.stdin.isatty() else sys.stdin.read(MAX_STDIN_CHARS)
    outcome = run_hook(event, agent if agent in AGENTS else "kiro", raw, build_container())
    if outcome.stdout:
        sys.stdout.write(outcome.stdout)
        sys.stdout.flush()
    if outcome.stderr:
        sys.stderr.write(outcome.stderr)
        sys.stderr.flush()
    raise typer.Exit(code=outcome.code)


_AGENT_OPTION = typer.Option(
    "kiro", "--agent", help="Hook protocol: kiro, claude, codex, cursor or antigravity."
)


@hook_app.command("prompt", help="Inject the brief for the user's prompt (UserPromptSubmit/PreInvocation).")
def hook_prompt(agent: str = _AGENT_OPTION) -> None:
    _hook("prompt", agent)


@hook_app.command("session", help="Print plans in progress and stale contexts (session start).")
def hook_session(agent: str = _AGENT_OPTION) -> None:
    _hook("session", agent)


@hook_app.command("pre-write", help="Block writes outside the approved, claimed task (needs require_approval).")
def hook_pre_write(agent: str = _AGENT_OPTION) -> None:
    _hook("pre-write", agent)


@hook_app.command("after-tool", help="Cursor postToolUse: inject the stored prompt's brief once.")
def hook_after_tool(agent: str = _AGENT_OPTION) -> None:
    _hook("after-tool", agent)


@hook_app.command("log", help="Record a tool call in .emb1c/usage.jsonl (no prompt text).")
def hook_log(agent: str = _AGENT_OPTION) -> None:
    _hook("log", agent)


@app.command(help="Run the local emb1c MCP server over stdio, install client config, or print config.")
def mcp(
    print_config: bool = typer.Option(
        False,
        "--print-config",
        help="Print ready-to-paste MCP client JSON configuration and exit.",
    ),
    install: list[str] = typer.Option(
        [],
        "--install",
        "-i",
        help="Install emb1c MCP server into an agent config (repeatable): kiro, antigravity, cursor, claude.",
    ),
    uninstall: list[str] = typer.Option(
        [],
        "--uninstall",
        "-u",
        help="Remove emb1c MCP server from an agent config (repeatable): kiro, antigravity, cursor, claude.",
    ),
    project: bool = typer.Option(
        False,
        "--project",
        help="Install/uninstall into the current project instead of global user config.",
    ),
    plain: bool = typer.Option(False, "--plain", help="Compact plain-text output for agents."),
    as_json: bool = typer.Option(False, "--json", help="Structured JSON output."),
) -> None:
    if print_config:
        import json

        print(json.dumps(MCP_CONFIG_SNIPPET, indent=2))
        return
    if install or uninstall:
        mode = resolve_output_mode(plain=plain, as_json=as_json)
        project_root = find_project_root() if project else None
        details: dict[str, object] = {}
        try:
            for agent in install:
                details[agent] = install_mcp_config(agent, project_root=project_root)
            for agent in uninstall:
                details[agent] = uninstall_mcp_config(agent, project_root=project_root)
        except Emb1cError as exc:
            _fail(exc, mode)
        msg = "MCP server configured." if install else "MCP server removed."
        render_message(msg, details=details, mode=mode)
        return
    serve_stdio(build_container())
