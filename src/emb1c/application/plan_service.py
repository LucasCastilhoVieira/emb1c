from __future__ import annotations

from datetime import date
from pathlib import Path

from emb1c.application.context_service import ContextService
from emb1c.domain.entities import (
    ContextSummary,
    GateResult,
    Plan,
    ProjectConfig,
    StaleClaim,
    TaskItem,
)
from emb1c.domain.errors import ApprovalRequiredError, QualityGateError, ResourceNotFoundError
from emb1c.domain.ports import CommandRunner, GitInspector, PlanStore, WorkspaceStore
from emb1c.domain.rules import (
    append_task,
    claim_task_entity,
    complete_task_entity,
    find_next_available_task,
    find_stale_claims,
    get_task,
    path_in_scope,
    release_task_entity,
    slugify,
    utc_now_iso,
    validate_role,
)


class PlanService:
    def __init__(
        self,
        workspace: WorkspaceStore,
        plans: PlanStore,
        git: GitInspector,
        runner: CommandRunner,
        contexts: ContextService,
    ) -> None:
        self._workspace = workspace
        self._plans = plans
        self._git = git
        self._runner = runner
        self._contexts = contexts

    def create_plan(
        self,
        root: Path,
        title: str,
        quick: bool = False,
        slug: str | None = None,
        role: str = "coder",
        files: list[str] | None = None,
        criteria: list[str] | None = None,
    ) -> tuple[Plan, Path]:
        valid_role = validate_role(role)
        plan_slug = slugify(slug) if slug else f"{date.today().strftime('%Y-%m')}-{slugify(title)}"

        tasks: list[TaskItem] = []
        if quick:
            tasks.append(
                TaskItem(
                    id="01",
                    title=title.strip(),
                    role=valid_role,
                    files=[self._workspace.normalize_rel_path(root, f) for f in (files or [])],
                    criteria=list(criteria or []),
                )
            )

        plan = Plan(
            slug=plan_slug,
            title=title.strip(),
            mode="quick" if quick else "full",
            tasks=tasks,
        )
        with self._plans.locked(root):
            saved_path = self._plans.save_plan(root, plan)
        return plan, saved_path

    def add_task(
        self,
        root: Path,
        title: str,
        plan_slug: str | None = None,
        role: str = "coder",
        depends: list[str] | None = None,
        files: list[str] | None = None,
        criteria: list[str] | None = None,
    ) -> tuple[Plan, TaskItem]:
        valid_role = validate_role(role)
        normalized_files = [self._workspace.normalize_rel_path(root, f) for f in (files or [])]
        normalized_deps = [d.zfill(2) if d.isdigit() else d for d in (depends or [])]

        with self._plans.locked(root):
            plan = self._plans.load_plan(root, plan_slug)
            task = append_task(
                plan,
                title=title,
                role=valid_role,
                depends_on=normalized_deps,
                files=normalized_files,
                criteria=list(criteria or []),
            )
            plan.approved = False
            plan.approved_at = None
            self._plans.save_plan(root, plan)
        return plan, task

    def approve_plan(self, root: Path, plan_slug: str | None = None) -> Plan:
        with self._plans.locked(root):
            plan = self._plans.load_plan(root, plan_slug)
            if not plan.tasks:
                raise ApprovalRequiredError(
                    f"Plan '{plan.slug}' has no tasks. Add tasks before approving it."
                )
            plan.approved = True
            plan.approved_at = utc_now_iso()
            self._plans.save_plan(root, plan)
        return plan

    def _require_approved(self, root: Path, plan: Plan) -> None:
        if plan.approved or not self._workspace.load_config(root).require_approval:
            return
        raise ApprovalRequiredError(
            f"Plan '{plan.slug}' is not approved. Review .emb1c/plans/{plan.slug}/PLAN.md, "
            f"then run `emb1c plan approve --plan {plan.slug}`."
        )

    def next_task(
        self,
        root: Path,
        plan_slug: str | None = None,
        claim_agent: str | None = None,
    ) -> tuple[Plan, TaskItem | None, str | None]:
        if not claim_agent:
            plan = self._plans.load_plan(root, plan_slug)
            task, reason = find_next_available_task(plan)
            return plan, task, (reason if task is None else None)

        with self._plans.locked(root):
            plan = self._plans.load_plan(root, plan_slug)
            self._require_approved(root, plan)
            task, reason = find_next_available_task(plan)
            if task is None:
                return plan, None, reason
            task = claim_task_entity(plan, task.id, claim_agent)
            self._plans.save_plan(root, plan)
        return plan, task, None

    def release_task(
        self,
        root: Path,
        task_id: str,
        plan_slug: str | None = None,
        agent: str | None = None,
        force: bool = False,
    ) -> tuple[Plan, TaskItem]:
        with self._plans.locked(root):
            plan = self._plans.load_plan(root, plan_slug)
            task = release_task_entity(plan, task_id, agent=agent, force=force)
            self._plans.save_plan(root, plan)
        return plan, task

    def _run_checks(self, root: Path, config: ProjectConfig) -> tuple[list[str], list[str]]:
        failed: list[str] = []
        messages: list[str] = []
        for cmd in config.checks:
            code, output = self._runner.run(cmd, cwd=root, timeout=config.check_timeout)
            if code != 0:
                failed.append(cmd)
                lines = output.splitlines()
                tail = lines[-1] if lines else f"exit code {code}"
                messages.append(f"Check failed: `{cmd}` ({tail})")
        return failed, messages

    def run_checks(self, root: Path) -> tuple[int, GateResult]:
        config = self._workspace.load_config(root)
        failed, messages = self._run_checks(root, config)
        changed = self._git.changed_files(root)
        if changed is not None and len(changed) >= 3:
            plans = self._plans.list_plans(root)
            has_approved_or_done = any(
                p.approved or any(t.status == "done" for t in p.tasks) for p in plans
            )
            if not has_approved_or_done:
                failed.append("plan-gate")
                messages.append(
                    f"{len(changed)} files changed in git without an approved plan or `emb1c done`. "
                    "Run `emb1c plan create` (and `emb1c plan approve` if required)."
                )
        return len(config.checks), GateResult(
            passed=not failed, failed_checks=failed, messages=messages
        )

    def _evaluate_gates(
        self,
        root: Path,
        config: ProjectConfig,
        task: TaskItem,
        skip_checks: bool,
        allow_extra_files: bool,
    ) -> GateResult:
        out_of_scope: list[str] = []
        failed_checks: list[str] = []
        messages: list[str] = []

        if not skip_checks and config.checks:
            failed_checks, messages = self._run_checks(root, config)

        if not allow_extra_files and task.files:
            changed = self._git.changed_files(root)
            if changed is not None:
                out_of_scope = [f for f in changed if not path_in_scope(f, task.files)]
                if out_of_scope:
                    messages.append(
                        "Files modified outside task scope: " + ", ".join(out_of_scope)
                    )

        return GateResult(
            passed=not failed_checks and not out_of_scope,
            failed_checks=failed_checks,
            out_of_scope_files=out_of_scope,
            messages=messages,
        )

    def complete_task(
        self,
        root: Path,
        task_id: str,
        summary: str,
        plan_slug: str | None = None,
        skip_checks: bool = False,
        allow_extra_files: bool = False,
    ) -> tuple[Plan, TaskItem, TaskItem | None]:
        plan = self._plans.load_plan(root, plan_slug)
        task = get_task(plan, task_id)
        config = self._workspace.load_config(root)

        if config.require_approval and not plan.approved:
            raise QualityGateError(
                f"Quality gate blocked completion of task '{task.id}'.",
                reasons=[
                    f"Plan '{plan.slug}' is not approved. Ask the user to review "
                    f".emb1c/plans/{plan.slug}/PLAN.md and run `emb1c plan approve --plan {plan.slug}`."
                ],
            )

        gate = self._evaluate_gates(
            root,
            config,
            task,
            skip_checks=skip_checks,
            allow_extra_files=allow_extra_files,
        )
        if not gate.passed:
            raise QualityGateError(
                f"Quality gate blocked completion of task '{task.id}'.",
                failed_checks=gate.failed_checks,
                out_of_scope_files=gate.out_of_scope_files,
                reasons=gate.messages,
            )

        with self._plans.locked(root):
            plan = self._plans.load_plan(root, plan_slug)
            task = complete_task_entity(plan, task.id, summary)
            self._plans.save_plan(root, plan)
        nxt, _ = find_next_available_task(plan)
        return plan, task, nxt

    def get_status(
        self, root: Path, plan_slug: str | None = None
    ) -> tuple[Plan | None, list[ContextSummary], list[StaleClaim]]:
        contexts = self._contexts.list_with_status(root)
        try:
            plan = self._plans.load_plan(root, plan_slug)
        except ResourceNotFoundError:
            return None, contexts, []
        config = self._workspace.load_config(root)
        return plan, contexts, find_stale_claims(plan, config.claim_ttl_minutes)

    def list_plans(self, root: Path) -> list[Plan]:
        return self._plans.list_plans(root)
