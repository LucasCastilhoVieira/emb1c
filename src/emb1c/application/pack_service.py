from __future__ import annotations

from pathlib import Path

from emb1c.application.context_service import ContextService
from emb1c.domain.entities import ROLE_GUIDELINES, PackResult
from emb1c.domain.ports import (
    CodeScanner,
    ContextStore,
    PlanStore,
    RuleStore,
    WorkspaceStore,
)
from emb1c.domain.rules import (
    context_is_relevant,
    estimate_tokens,
    get_task,
    match_rules_for_files,
    truncate_to_tokens,
)


class PackService:
    def __init__(
        self,
        workspace: WorkspaceStore,
        plans: PlanStore,
        contexts: ContextStore,
        rules: RuleStore,
        scanner: CodeScanner,
        context_service: ContextService,
    ) -> None:
        self._workspace = workspace
        self._plans = plans
        self._contexts = contexts
        self._rules = rules
        self._scanner = scanner
        self._context_service = context_service

    def build_pack(
        self,
        root: Path,
        task_id: str,
        plan_slug: str | None = None,
        max_tokens: int | None = None,
    ) -> PackResult:
        plan = self._plans.load_plan(root, plan_slug)
        task = get_task(plan, task_id)
        config = self._workspace.load_config(root)
        budget = max_tokens if max_tokens is not None else config.default_max_tokens

        sections: list[tuple[str, str]] = []
        truncated_sections: list[str] = []

        brief_lines = [
            f"# TASK {task.id}: {task.title}",
            f"plan={plan.slug} | role={task.role} | status={task.status}",
            f"role_rule: {ROLE_GUIDELINES[task.role]}",
        ]
        if task.files:
            brief_lines.append("files: " + ", ".join(task.files))
        if task.criteria:
            brief_lines.append("criteria:")
            brief_lines.extend(f"- {c}" for c in task.criteria)
        sections.append(("task", "\n".join(brief_lines)))

        matched_rules = match_rules_for_files(self._rules.load_rules(root), task.files)
        if matched_rules:
            rule_lines = ["## RULES (scoped)"]
            rule_lines.extend(f"- [{r.id} | {r.scope}] {r.text}" for r in matched_rules)
            sections.append(("rules", "\n".join(rule_lines)))

        if task.depends_on:
            by_id = {t.id: t for t in plan.tasks}
            dep_summaries = [
                f"- {by_id[dep_id].id} ({by_id[dep_id].title}): {by_id[dep_id].summary}"
                for dep_id in task.depends_on
                if dep_id in by_id and by_id[dep_id].summary
            ]
            if dep_summaries:
                sections.append(("dependencies", "## DEPENDENCIES DONE\n" + "\n".join(dep_summaries)))

        all_docs = self._contexts.list_contexts(root)
        included_contexts: list[str] = []
        stale_contexts: list[str] = []
        raw_tokens = 0

        for doc in all_docs:
            raw_tokens += estimate_tokens(doc.body) + estimate_tokens(doc.summary)
            if not context_is_relevant(doc, task.files):
                continue
            stale = self._context_service.check_staleness(root, doc)
            included_contexts.append(doc.topic)
            warn = ""
            if stale.status != "OK":
                stale_contexts.append(doc.topic)
                affected = stale.changed_files or stale.missing_files
                warn = f" [WARNING: {stale.status} - changed: {', '.join(affected)}]"
            ctx_block = f"## CONTEXT: {doc.topic}{warn}\n{doc.summary}\n{doc.body}".strip()
            sections.append((f"context:{doc.topic}", ctx_block))

        skeleton_files: list[str] = []
        for rel_file in task.files:
            target = root / rel_file
            if self._workspace.file_exists(target):
                raw_tokens += estimate_tokens(self._workspace.read_text_file(target))
                skel = self._scanner.extract_skeleton(target)
                skeleton_files.append(rel_file)
                sections.append((f"skeleton:{rel_file}", f"## SKELETON: {rel_file}\n{skel}"))
            else:
                sections.append((f"skeleton:{rel_file}", f"## SKELETON: {rel_file}\n# new file"))

        assembled: list[str] = []
        used_tokens = 0

        for name, block in sections:
            block_tokens = estimate_tokens(block)
            if not assembled or used_tokens + block_tokens <= budget:
                assembled.append(block)
                used_tokens += block_tokens
            else:
                remaining = budget - used_tokens
                if remaining >= 40:
                    assembled.append(truncate_to_tokens(block, remaining))
                    used_tokens = budget
                truncated_sections.append(name)

        final_content = "\n\n".join(assembled)
        pack_tokens = estimate_tokens(final_content)
        agents_path = root / "AGENTS.md"
        overhead_tokens = (
            estimate_tokens(self._workspace.read_text_file(agents_path))
            if self._workspace.file_exists(agents_path)
            else 0
        )
        spent = pack_tokens + overhead_tokens
        baseline = max(raw_tokens, spent)
        saved_pct = round((1 - (spent / baseline)) * 100, 1) if baseline > 0 else 0.0

        return PackResult(
            plan=plan.slug,
            task_id=task.id,
            content=final_content,
            pack_tokens=pack_tokens,
            overhead_tokens=overhead_tokens,
            raw_tokens=raw_tokens,
            saved_pct=saved_pct,
            max_tokens=budget,
            included_contexts=included_contexts,
            stale_contexts=stale_contexts,
            matched_rules=[r.id for r in matched_rules],
            skeleton_files=skeleton_files,
            truncated_sections=truncated_sections,
        )
