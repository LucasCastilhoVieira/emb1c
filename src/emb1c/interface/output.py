from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Literal

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from emb1c.domain.entities import (
    ROLE_GUIDELINES,
    BriefResult,
    ContextDoc,
    ContextSummary,
    PackResult,
    Plan,
    ScanReport,
    ScopedRule,
    StaleClaim,
    StaleStatus,
    TaskItem,
)

OutputMode = Literal["rich", "plain", "json"]


def resolve_output_mode(plain: bool = False, as_json: bool = False) -> OutputMode:
    if as_json:
        return "json"
    if plain or not sys.stdout.isatty():
        return "plain"
    return "rich"


def render_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def render_message(
    title: str,
    details: dict[str, Any] | None = None,
    mode: OutputMode = "rich",
    ok: bool = True,
) -> None:
    payload: dict[str, Any] = {"ok": ok, "message": title}
    if details:
        payload.update(details)

    if mode == "json":
        render_json(payload)
        return

    if mode == "plain":
        prefix = "OK" if ok else "ERROR"
        print(f"{prefix}: {title}")
        if details:
            for key, value in details.items():
                if isinstance(value, list):
                    print(f"{key}={','.join(str(v) for v in value)}")
                else:
                    print(f"{key}={value}")
        return

    console = Console()
    style = "green" if ok else "red"
    lines = [f"[bold {style}]{title}[/]"]
    if details:
        for key, value in details.items():
            if isinstance(value, list):
                lines.append(f"[dim]{key}:[/] {', '.join(str(v) for v in value) or '-'}")
            else:
                lines.append(f"[dim]{key}:[/] {value}")
    console.print(Panel("\n".join(lines), border_style=style, expand=False))


def render_context_list(items: list[ContextSummary], mode: OutputMode) -> None:
    if mode == "json":
        render_json([item.model_dump() for item in items])
        return

    if mode == "plain":
        if not items:
            print("EMPTY: no context documents found")
            return
        for item in items:
            extra = ""
            if item.changed_files:
                extra += f"|changed={','.join(item.changed_files)}"
            if item.missing_files:
                extra += f"|missing={','.join(item.missing_files)}"
            print(f"{item.topic}|{item.status}|{item.summary}{extra}")
        return

    console = Console()
    if not items:
        console.print("[yellow]No context documents found in .emb1c/general-context/.[/]")
        console.print('Run [bold]emb1c context add <topic> --summary "..."[/] to create one.')
        return

    table = Table(title="emb1c — General Context", show_lines=False)
    table.add_column("Topic", style="cyan", no_wrap=True)
    table.add_column("Status", no_wrap=True)
    table.add_column("Summary")
    table.add_column("Covers", style="dim")

    for item in items:
        if item.status == "OK":
            status_str = "[green]OK[/]"
        elif item.status == "STALE":
            status_str = f"[yellow]STALE[/] ({', '.join(item.changed_files)})"
        else:
            status_str = f"[red]MISSING[/] ({', '.join(item.missing_files)})"
        table.add_row(item.topic, status_str, item.summary, ", ".join(item.covers) or "-")

    console.print(table)


def render_context_doc(doc: ContextDoc, stale: StaleStatus, mode: OutputMode) -> None:
    if mode == "json":
        payload = doc.model_dump()
        payload["status"] = stale.status
        payload["changed_files"] = stale.changed_files
        payload["missing_files"] = stale.missing_files
        render_json(payload)
        return

    if mode == "plain":
        print(f"topic={doc.topic}")
        print(f"status={stale.status}")
        print(f"summary={doc.summary}")
        if doc.covers:
            print(f"covers={','.join(doc.covers)}")
        if stale.changed_files:
            print(f"changed_files={','.join(stale.changed_files)}")
        if stale.missing_files:
            print(f"missing_files={','.join(stale.missing_files)}")
        print("---")
        print(doc.body)
        return

    console = Console()
    status_badge = (
        "[green]OK[/]"
        if stale.status == "OK"
        else f"[yellow]STALE ({', '.join(stale.changed_files)})[/]"
        if stale.status == "STALE"
        else f"[red]MISSING ({', '.join(stale.missing_files)})[/]"
    )
    header = (
        f"[bold cyan]{doc.topic}[/]  {status_badge}\n"
        f"[dim]Summary:[/] {doc.summary}\n"
        f"[dim]Covers:[/] {', '.join(doc.covers) or '-'}\n"
        f"[dim]Updated:[/] {doc.updated_at}"
    )
    console.print(Panel(header, border_style="cyan", expand=False))
    if doc.body:
        console.print(doc.body)


def render_task_brief(
    plan: Plan, task: TaskItem, mode: OutputMode, root: Path | None = None
) -> None:
    guideline = ROLE_GUIDELINES[task.role]

    if mode == "json":
        payload = task.model_dump()
        payload["plan"] = plan.slug
        payload["role_guideline"] = guideline
        if root is not None:
            payload["root"] = str(root)
        render_json(payload)
        return

    if mode == "plain":
        if root is not None:
            print(f"root={root}")
        print(f"plan={plan.slug}")
        print(f"task={task.id}")
        print(f"title={task.title}")
        print(f"role={task.role}")
        print(f"role_guideline={guideline}")
        print(f"status={task.status}")
        if task.owner:
            print(f"owner={task.owner}")
        if task.files:
            print(f"files={','.join(task.files)}")
        if task.depends_on:
            print(f"depends_on={','.join(task.depends_on)}")
        for idx, c in enumerate(task.criteria, start=1):
            print(f"criteria_{idx}={c}")
        return

    console = Console()
    lines = [
        f"[bold cyan]{task.id} — {task.title}[/]",
        f"[dim]Plan:[/] {plan.slug}  [dim]Role:[/] [bold magenta]{task.role}[/]  [dim]Status:[/] {task.status}",
        f"[dim]Role rule:[/] {guideline}",
        f"[dim]Owner:[/] {task.owner or '-'}",
        f"[dim]Files:[/] {', '.join(task.files) or '-'}",
        f"[dim]Depends on:[/] {', '.join(task.depends_on) or '-'}",
    ]
    if task.criteria:
        lines.append("[dim]Criteria:[/]")
        lines.extend(f"  - {c}" for c in task.criteria)
    console.print(Panel("\n".join(lines), border_style="cyan", expand=False))


def render_status(
    plan: Plan | None,
    contexts: list[ContextSummary],
    mode: OutputMode,
    stale_claims: list[StaleClaim] | None = None,
    root: Path | None = None,
) -> None:
    stale_contexts = [c for c in contexts if c.status != "OK"]
    claims = stale_claims or []

    if mode == "json":
        render_json(
            {
                "root": str(root) if root else None,
                "plan": plan.model_dump() if plan else None,
                "stale_claims": [c.model_dump() for c in claims],
                "contexts_total": len(contexts),
                "stale_contexts": [c.model_dump() for c in stale_contexts],
            }
        )
        return

    if mode == "plain":
        if root is not None:
            print(f"root={root}")
        if plan:
            done_count = sum(1 for t in plan.tasks if t.status == "done")
            print(f"plan={plan.slug}|mode={plan.mode}|progress={done_count}/{len(plan.tasks)}")
            for t in plan.tasks:
                owner = f"|owner={t.owner}" if t.owner else ""
                print(f"task={t.id}|{t.status}|{t.role}|{t.title}{owner}")
        else:
            print("plan=NONE")
        print(f"contexts={len(contexts)}|stale={len(stale_contexts)}")
        for c in stale_contexts:
            print(f"stale_context={c.topic}|{c.status}")
        for claim in claims:
            print(
                f"stale_claim={claim.task_id}|owner={claim.owner or '-'}"
                f"|claimed_at={claim.claimed_at}|age_minutes={claim.age_minutes}"
            )
        return

    console = Console()
    if root is not None:
        console.print(f"[dim]Root:[/] {root}")
    if plan:
        done_count = sum(1 for t in plan.tasks if t.status == "done")
        table = Table(
            title=f"emb1c — Plan: {plan.title} ({plan.slug}) [{done_count}/{len(plan.tasks)}]",
            show_lines=False,
        )
        table.add_column("ID", style="cyan", no_wrap=True)
        table.add_column("Status", no_wrap=True)
        table.add_column("Role", style="magenta", no_wrap=True)
        table.add_column("Owner", style="dim", no_wrap=True)
        table.add_column("Task")
        table.add_column("Files", style="dim")

        for t in plan.tasks:
            st = (
                "[green]done[/]"
                if t.status == "done"
                else "[yellow]doing[/]"
                if t.status == "doing"
                else "[dim]todo[/]"
            )
            table.add_row(t.id, st, t.role, t.owner or "-", t.title, ", ".join(t.files) or "-")
        console.print(table)
    else:
        console.print('[yellow]No active plan.[/] Run [bold]emb1c plan create "..."[/].')

    for claim in claims:
        console.print(
            f"[yellow]Stale claim:[/] task {claim.task_id} by {claim.owner or '-'} "
            f"({claim.age_minutes} min). Use 'emb1c plan release {claim.task_id} --force'."
        )

    if stale_contexts:
        console.print(
            f"[yellow]Warning: {len(stale_contexts)} stale context(s):[/] "
            + ", ".join(f"{c.topic} ({c.status})" for c in stale_contexts)
        )
    else:
        console.print(f"[green]Contexts OK:[/] {len(contexts)} registered.")


def render_plans_list(plans: list[Plan], mode: OutputMode) -> None:
    rows = [
        {
            "slug": p.slug,
            "title": p.title,
            "mode": p.mode,
            "done": sum(1 for t in p.tasks if t.status == "done"),
            "total": len(p.tasks),
            "created_at": p.created_at,
        }
        for p in plans
    ]
    if mode == "json":
        render_json(rows)
        return

    if mode == "plain":
        if not rows:
            print("EMPTY: no plans found")
            return
        for r in rows:
            print(f"{r['slug']}|{r['mode']}|{r['done']}/{r['total']}|{r['title']}")
        return

    console = Console()
    if not rows:
        console.print('[yellow]No plans found.[/] Run [bold]emb1c plan create "..."[/].')
        return

    table = Table(title="emb1c — Plans", show_lines=False)
    table.add_column("Slug", style="cyan", no_wrap=True)
    table.add_column("Mode", style="magenta", no_wrap=True)
    table.add_column("Progress", no_wrap=True)
    table.add_column("Title")
    for r in rows:
        table.add_row(str(r["slug"]), str(r["mode"]), f"{r['done']}/{r['total']}", str(r["title"]))
    console.print(table)


def render_rules_list(rules: list[ScopedRule], mode: OutputMode) -> None:
    if mode == "json":
        render_json([r.model_dump() for r in rules])
        return

    if mode == "plain":
        if not rules:
            print("EMPTY: no rules registered")
            return
        for r in rules:
            print(f"{r.id}|{r.scope}|{r.text}")
        return

    console = Console()
    if not rules:
        console.print("[yellow]No rules registered in .emb1c/rules.yaml.[/]")
        return

    table = Table(title="emb1c — Scoped Rules", show_lines=False)
    table.add_column("ID", style="cyan", no_wrap=True)
    table.add_column("Scope", style="magenta", no_wrap=True)
    table.add_column("Rule")
    for r in rules:
        table.add_row(r.id, r.scope, r.text)
    console.print(table)


def _scan_entries(report: ScanReport) -> list[str]:
    entries: list[tuple[str, str]] = [(f, f) for f in report.files]
    for d in report.directories:
        exts = ",".join(f"{k}:{v}" for k, v in d.by_extension.items())
        label = f"{d.path}(+{d.dirs} more dirs)" if d.more else d.path
        entries.append((d.path + ("\uffff" if d.more else ""), f"{label}|{d.files} files|{exts}"))
    return [text for _, text in sorted(entries, key=lambda e: e[0])]


def render_scan(report: ScanReport, mode: OutputMode) -> None:
    if mode == "json":
        render_json(report.model_dump())
        return

    if mode == "plain":
        print(f"stack={','.join(report.stack)}")
        print(
            f"total_files={report.total_files}|shown={report.shown_files}"
            f"|dirs={len(report.directories)}"
        )
        for line in _scan_entries(report):
            print(line)
        return

    console = Console()
    exts = ", ".join(f"{k}:{v}" for k, v in report.by_extension.items())
    header = (
        f"[bold cyan]Stack:[/] {', '.join(report.stack)}\n"
        f"[dim]Files:[/] {report.total_files} (showing {report.shown_files})\n"
        f"[dim]Extensions:[/] {exts or '-'}"
    )
    console.print(Panel(header, title="emb1c scan (0 tokens)", border_style="cyan", expand=False))
    for line in _scan_entries(report):
        console.print(f"  {line}")


def render_skeleton(rel_path: str, skeleton: str, mode: OutputMode) -> None:
    if mode == "json":
        render_json({"file": rel_path, "skeleton": skeleton})
        return
    print(f"# SKELETON: {rel_path}\n{skeleton}")


def render_pack(result: PackResult, mode: OutputMode) -> None:
    if mode == "json":
        render_json(result.model_dump())
        return

    if mode == "plain":
        print(
            f"# pack_tokens={result.pack_tokens} overhead_tokens={result.overhead_tokens} "
            f"raw_tokens={result.raw_tokens} saved={result.saved_pct}% estimated=true "
            f"max_tokens={result.max_tokens}"
        )
        print(result.content)
        return

    console = Console()
    meta = (
        f"[bold green]Pack generated:[/] ~{result.pack_tokens} tokens "
        f"(+~{result.overhead_tokens} AGENTS.md | raw ~{result.raw_tokens} | "
        f"saved ~[bold]{result.saved_pct}%[/] estimated | budget {result.max_tokens})\n"
        f"[dim]Contexts:[/] {', '.join(result.included_contexts) or '-'}  "
        f"[dim]Rules:[/] {', '.join(result.matched_rules) or '-'}  "
        f"[dim]Skeletons:[/] {', '.join(result.skeleton_files) or '-'}"
    )
    if result.stale_contexts:
        meta += f"\n[yellow]Stale contexts:[/] {', '.join(result.stale_contexts)}"
    if result.truncated_sections:
        meta += f"\n[yellow]Truncated by budget:[/] {', '.join(result.truncated_sections)}"
    console.print(
        Panel(
            meta,
            title=f"emb1c pack — {result.plan} #{result.task_id}",
            border_style="green",
            expand=False,
        )
    )
    console.print(result.content)


def render_brief(result: BriefResult, mode: OutputMode) -> None:
    if mode == "json":
        render_json(result.model_dump())
        return

    if mode == "plain":
        print(result.content)
        return

    console = Console()
    color = {"high": "green", "medium": "yellow", "low": "red"}[result.confidence]
    meta = (
        f"[bold {color}]confidence: {result.confidence}[/]  "
        f"[dim]{result.tokens}/{result.max_tokens} tokens | indexed {result.indexed_files} files[/]"
    )
    console.print(Panel(meta, title="emb1c brief", border_style=color, expand=False))
    console.print(result.content)
