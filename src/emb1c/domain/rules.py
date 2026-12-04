from __future__ import annotations

import fnmatch
import re
from datetime import date
from pathlib import PurePosixPath

from emb1c.domain.entities import (
    VALID_ROLES,
    ContextDoc,
    Plan,
    ScopedRule,
    TaskItem,
    TaskRole,
)
from emb1c.domain.errors import (
    ResourceNotFoundError,
    TaskConflictError,
    ValidationError,
)

_TOPIC_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


def validate_topic(topic: str) -> str:
    slug = topic.strip().lower()
    if not _TOPIC_RE.match(slug):
        raise ValidationError(
            f"Invalid topic '{topic}'. Use lowercase letters, numbers, '-' and '_' only."
        )
    return slug


def validate_role(role: str) -> TaskRole:
    cleaned = role.strip().lower()
    if cleaned not in VALID_ROLES:
        raise ValidationError(
            f"Invalid role '{role}'. Expected one of: {', '.join(VALID_ROLES)}."
        )
    return cleaned  # type: ignore[return-value]


def slugify(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", text.strip().lower()).strip("-")
    return cleaned[:48] or "plan"


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def truncate_to_tokens(text: str, token_limit: int) -> str:
    max_chars = max(40, token_limit * 4)
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 24].rstrip() + "\n... [truncated by budget]"


def match_rules_for_files(rules: list[ScopedRule], files: list[str]) -> list[ScopedRule]:
    if not rules:
        return []
    matched: list[ScopedRule] = []
    for rule in rules:
        if rule.scope in ("*", "**", "**/*"):
            matched.append(rule)
            continue
        for file_path in files:
            norm = file_path.replace("\\", "/")
            if fnmatch.fnmatch(norm, rule.scope) or (
                rule.scope.endswith("/*") and norm.startswith(rule.scope[:-1])
            ):
                matched.append(rule)
                break
    return matched


def context_is_relevant(doc: ContextDoc, task_files: list[str]) -> bool:
    if not task_files or not doc.covers:
        return True
    task_set = set(task_files)
    task_dirs = {str(PurePosixPath(f).parent) for f in task_files}
    for covered in doc.covers:
        if covered in task_set:
            return True
        covered_dir = str(PurePosixPath(covered).parent)
        if covered_dir != "." and covered_dir in task_dirs:
            return True
    return False


def next_task_id(plan: Plan) -> str:
    if not plan.tasks:
        return "01"
    numeric_ids = [int(t.id) for t in plan.tasks if t.id.isdigit()]
    nxt = (max(numeric_ids) + 1) if numeric_ids else (len(plan.tasks) + 1)
    return f"{nxt:02d}"


def get_task(plan: Plan, task_id: str) -> TaskItem:
    normalized = task_id.strip()
    padded = normalized.zfill(2) if normalized.isdigit() else normalized
    for task in plan.tasks:
        if task.id in (normalized, padded):
            return task
    raise ResourceNotFoundError(f"Task '{task_id}' not found in plan '{plan.slug}'.")


def append_task(
    plan: Plan,
    title: str,
    role: TaskRole,
    depends_on: list[str],
    files: list[str],
    criteria: list[str],
) -> TaskItem:
    existing_ids = {t.id for t in plan.tasks}
    missing_deps = [d for d in depends_on if d not in existing_ids]
    if missing_deps:
        raise ValidationError(
            f"Unknown dependency ID(s) in plan '{plan.slug}': {', '.join(missing_deps)}."
        )
    task = TaskItem(
        id=next_task_id(plan),
        title=title.strip(),
        role=role,
        depends_on=list(depends_on),
        files=list(files),
        criteria=list(criteria),
    )
    plan.tasks.append(task)
    return task


def _locked_files(plan: Plan, exclude_task_id: str | None = None) -> set[str]:
    return {
        f
        for t in plan.tasks
        if t.status == "doing" and t.id != exclude_task_id
        for f in t.files
    }


def find_next_available_task(plan: Plan) -> tuple[TaskItem | None, str | None]:
    todo_tasks = [t for t in plan.tasks if t.status == "todo"]
    if not todo_tasks:
        doing_count = sum(1 for t in plan.tasks if t.status == "doing")
        if doing_count:
            return None, f"No 'todo' tasks left; {doing_count} task(s) currently in progress."
        return None, "All tasks in this plan are already completed."

    done_ids = {t.id for t in plan.tasks if t.status == "done"}
    locked = _locked_files(plan)

    blocked_deps: list[str] = []
    blocked_files: list[str] = []

    for task in todo_tasks:
        unmet = [d for d in task.depends_on if d not in done_ids]
        if unmet:
            blocked_deps.append(f"{task.id}(waiting on {','.join(unmet)})")
            continue
        conflicts = sorted(set(task.files) & locked)
        if conflicts:
            blocked_files.append(f"{task.id}(conflict on {','.join(conflicts)})")
            continue
        return task, None

    reasons: list[str] = []
    if blocked_files:
        reasons.append("file conflicts: " + "; ".join(blocked_files))
    if blocked_deps:
        reasons.append("pending dependencies: " + "; ".join(blocked_deps))
    return None, "No available task right now (" + " | ".join(reasons) + ")."


def claim_task_entity(plan: Plan, task_id: str, agent: str) -> TaskItem:
    task = get_task(plan, task_id)
    if task.status == "done":
        raise TaskConflictError(f"Task '{task.id}' is already completed.")
    if task.status == "doing" and task.owner and task.owner != agent:
        raise TaskConflictError(f"Task '{task.id}' is already claimed by '{task.owner}'.")

    done_ids = {t.id for t in plan.tasks if t.status == "done"}
    unmet = [d for d in task.depends_on if d not in done_ids]
    if unmet:
        raise TaskConflictError(
            f"Task '{task.id}' is still waiting on: {', '.join(unmet)}."
        )

    conflicts = sorted(set(task.files) & _locked_files(plan, exclude_task_id=task.id))
    if conflicts:
        raise TaskConflictError(
            f"Task '{task.id}' conflicts with in-progress file(s): {', '.join(conflicts)}."
        )

    task.status = "doing"
    task.owner = agent.strip()
    return task


def complete_task_entity(plan: Plan, task_id: str, summary: str) -> TaskItem:
    task = get_task(plan, task_id)
    task.status = "done"
    task.summary = summary.strip()
    task.completed_at = date.today().isoformat()
    return task
