from __future__ import annotations

import hashlib
from pathlib import Path

from emb1c.application.brief_service import BriefService
from emb1c.application.context_service import ContextService
from emb1c.domain.entities import Plan, TaskItem
from emb1c.domain.ports import HookStateStore, IndexStore, PlanStore, RuleStore, WorkspaceStore
from emb1c.domain.rules import path_in_scope
from emb1c.domain.search import tokenize

HOOK_BRIEF_TOKENS = 600
MIN_PROMPT_CHARS = 20
MIN_PROMPT_WORDS = 4
SESSION_MAX_CHARS = 800
PLAN_PREFIX = "/plan "
ACTION_REQUIRED_BRIEF = (
    'ACTION REQUIRED: Automatic brief did not reach high confidence. '
    'Run emb1c brief "<english/identifier keywords>" --plain before reading or grepping files.'
)
ACTION_REQUIRED_NO_INDEX = (
    'ACTION REQUIRED: Local index not built yet. '
    'Run emb1c brief "<english/identifier keywords>" --plain before reading or grepping files.'
)
MULTI_FILE_EDIT_THRESHOLD = 3


class HookService:
    """Decisions behind the agent hooks. Callers must treat any exception as 'do nothing'."""

    def __init__(
        self,
        workspace: WorkspaceStore,
        plans: PlanStore,
        index_store: IndexStore,
        contexts: ContextService,
        brief: BriefService,
        state: HookStateStore,
        rules: RuleStore,
    ) -> None:
        self._workspace = workspace
        self._plans = plans
        self._index_store = index_store
        self._contexts = contexts
        self._brief = brief
        self._state = state
        self._rules = rules

    def prompt_context(self, root: Path, prompt: str, dedupe: bool = False) -> str:
        text = self._strip_plan_prefix(prompt.strip())
        if dedupe:
            digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
            if self._state.load_marker(root) == digest:
                return ""
            self._state.save_marker(root, digest)
        approval_note = None if text.startswith("/") else self._pending_approval_note(root)
        if not self._looks_like_task(text):
            if approval_note:
                self._state.append_usage(
                    root, {"event": "prompt", "injected": True, "why": "approval-gate"}
                )
                return approval_note
            return ""
        if self._index_store.load_index(root) is None:
            self._state.append_usage(root, {"event": "prompt", "injected": True, "why": "no-index"})
            output = ACTION_REQUIRED_NO_INDEX
            if approval_note:
                output += "\n\n" + approval_note
            return output
        result = self._brief.build_brief(root, text, max_tokens=HOOK_BRIEF_TOKENS)
        total_terms = len(tokenize(text))
        mostly_unknown = total_terms > 0 and len(result.unknown_terms) * 2 > total_terms
        needs_manual_brief = result.confidence != "high" or mostly_unknown
        self._state.append_usage(
            root,
            {
                "event": "prompt",
                "injected": True,
                "confidence": result.confidence,
                "tokens": result.tokens,
                "needs_manual_brief": needs_manual_brief,
            },
        )
        output = "emb1c brief (automatic, local index):\n" + result.content
        if needs_manual_brief:
            output += "\n\n" + ACTION_REQUIRED_BRIEF
        approval_note = self._pending_approval_note(root)
        if approval_note:
            output += "\n\n" + approval_note
        return output

    def _pending_approval_note(self, root: Path) -> str | None:
        config = self._workspace.load_config(root)
        if not config.require_approval:
            return None
        pending = [
            p.slug
            for p in self._plans.list_plans(root)
            if not p.approved and any(t.status != "done" for t in p.tasks)
        ]
        if not pending:
            if any(any(t.status != "done" for t in p.tasks) for p in self._plans.list_plans(root)):
                return None
            return (
                "APPROVAL GATE ACTIVE (require_approval=true): Chat instructions do NOT bypass this gate. "
                "Create a plan and wait for the user to run `emb1c plan approve` before editing any code."
            )
        return (
            f"APPROVAL REQUIRED: Active plan '{pending[-1]}' is NOT approved yet. "
            f"Even if the user asked to start, do NOT edit any code until you verify approval with "
            f"`emb1c plan next --claim <agent>` or the user runs `emb1c plan approve --plan {pending[-1]}`."
        )

    def stash_prompt(self, root: Path, prompt: str) -> None:
        """Remember a task-like prompt for agents whose prompt hook cannot inject context."""
        text = self._strip_plan_prefix(prompt.strip())
        if self._looks_like_task(text):
            self._state.save_marker(root, text, name="pending")

    def pending_context(self, root: Path) -> str:
        text = self._state.load_marker(root, name="pending")
        if text is None:
            return ""
        self._state.clear_marker(root, name="pending")
        return self.prompt_context(root, text)

    @staticmethod
    def _strip_plan_prefix(text: str) -> str:
        return text[len(PLAN_PREFIX) :].strip() if text.startswith(PLAN_PREFIX) else text

    @staticmethod
    def _looks_like_task(text: str) -> bool:
        if text.startswith("/") or len(text) < MIN_PROMPT_CHARS:
            return False
        return len(text.split()) >= MIN_PROMPT_WORDS

    def session_context(self, root: Path) -> str:
        config = self._workspace.load_config(root)
        checks_count = len(config.checks)
        checks_str = f"checks={checks_count}" if checks_count else "checks=0 (UNCONFIGURED)"

        plan_lines: list[str] = []
        for plan in self._plans.list_plans(root):
            todo = sum(1 for t in plan.tasks if t.status == "todo")
            doing = [t for t in plan.tasks if t.status == "doing"]
            if not todo and not doing:
                continue
            owners = ",".join(f"{t.id}:{t.owner or '?'}" for t in doing) or "none"
            plan_lines.append(
                f"plan={plan.slug}|approved={'yes' if plan.approved else 'no'}"
                f"|todo={todo}|doing={owners}"
            )

        contexts = self._contexts.list_with_status(root)
        stale_contexts = [ctx for ctx in contexts if ctx.status != "OK"]
        ctx_str = (
            f"contexts={len(contexts)} (stale={len(stale_contexts)})"
            if stale_contexts
            else f"contexts={len(contexts)}"
        )
        rules_count = len(self._rules.load_rules(root))

        summary_parts = [checks_str, f"plans={len(plan_lines)}", ctx_str, f"rules={rules_count}"]
        if config.require_approval:
            summary_parts.append("require_approval=yes")
        if config.language != "en":
            summary_parts.append(f"language={config.language}")
        lines = ["|".join(summary_parts)]
        lines.extend(plan_lines)
        for ctx in stale_contexts:
            lines.append(f"context={ctx.topic}|{ctx.status}")
        if config.require_approval:
            pending_slugs = [
                plan.slug
                for plan in self._plans.list_plans(root)
                if not plan.approved and any(t.status != "done" for t in plan.tasks)
            ]
            if pending_slugs:
                lines.append(
                    f"APPROVAL REQUIRED: Plan(s) pending approval ({','.join(pending_slugs)}). "
                    "Ask user to run `emb1c plan approve` before editing code."
                )
        return ("emb1c state:\n" + "\n".join(lines))[:SESSION_MAX_CHARS]

    def check_write(self, root: Path, raw_path: str) -> str | None:
        """Return a reason to block the write, or None to allow it."""
        if not self._workspace.load_config(root).require_approval:
            return None
        rel = self._workspace.normalize_rel_path(root, raw_path)
        if Path(rel).is_absolute() or rel.startswith("../") or rel.startswith(".emb1c/"):
            return None

        plans = self._plans.list_plans(root)
        claimed: list[tuple[Plan, TaskItem]] = [
            (plan, task)
            for plan in plans
            for task in plan.tasks
            if task.status == "doing"
        ]
        unapproved = [
            plan for plan in plans if not plan.approved and any(t.status != "done" for t in plan.tasks)
        ]
        reason: str | None
        if not claimed:
            if unapproved:
                p = unapproved[-1]
                reason = (
                    f"emb1c: plan '{p.slug}' is not approved and no task is claimed. "
                    f"Ask the user to review .emb1c/plans/{p.slug}/PLAN.md and run "
                    f"`emb1c plan approve --plan {p.slug}`, then run `emb1c plan next --claim <agent>`."
                )
            else:
                reason = (
                    "emb1c: no task is claimed. Create a plan (`emb1c plan create`, "
                    "`emb1c plan add-task --file <paths>` or `--quick`), ask the user to review "
                    ".emb1c/plans/<slug>/PLAN.md and run `emb1c plan approve`, then run "
                    "`emb1c plan next --claim <agent>`."
                )
        else:
            reason = self._scope_reason(rel, claimed)
        self._state.append_usage(
            root, {"event": "pre-write", "path": rel, "blocked": reason is not None}
        )
        return reason

    @staticmethod
    def _scope_reason(rel: str, claimed: list[tuple[Plan, TaskItem]]) -> str | None:
        in_scope = False
        for plan, task in claimed:
            if not plan.approved:
                return (
                    f"emb1c: plan '{plan.slug}' is not approved. Ask the user to review "
                    f".emb1c/plans/{plan.slug}/PLAN.md and run `emb1c plan approve "
                    f"--plan {plan.slug}`."
                )
            if not task.files or path_in_scope(rel, task.files):
                in_scope = True
        if in_scope:
            return None
        files = sorted({f for _, task in claimed for f in task.files})
        return (
            f"emb1c: '{rel}' is outside the claimed task files ({', '.join(files)}). "
            "Add it with `emb1c plan add-task`, get the plan approved again, or edit "
            "only the listed files."
        )

    def record(self, root: Path, event: str, **fields: object) -> None:
        self._state.append_usage(root, {"event": event, **fields})

    def track_write(self, root: Path, raw_path: str | None) -> str | None:
        """Track distinct edited files and warn when 3+ are touched without an active plan."""
        if not raw_path:
            return None
        rel = self._workspace.normalize_rel_path(root, raw_path)
        if Path(rel).is_absolute() or rel.startswith("../") or rel.startswith(".emb1c/"):
            return None
        has_active_plan = any(
            t.status in ("todo", "doing")
            for plan in self._plans.list_plans(root)
            for t in plan.tasks
        )
        if has_active_plan:
            self._state.clear_marker(root, name="writes")
            return None
        existing = self._state.load_marker(root, name="writes")
        paths = [p for p in existing.splitlines() if p] if existing else []
        if rel not in paths:
            paths.append(rel)
            self._state.save_marker(root, "\n".join(paths), name="writes")
        if len(paths) >= MULTI_FILE_EDIT_THRESHOLD:
            return (
                f"ACTION REQUIRED: {len(paths)} distinct files edited without an active emb1c plan. "
                'Run `emb1c plan create "<title>" --quick --file <paths>` before continuing.'
            )
        return None
