from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

TaskRole = Literal["architect", "coder", "tester", "reviewer"]
TaskStatus = Literal["todo", "doing", "done"]
PlanMode = Literal["full", "quick"]
CompletedPlanAction = Literal["keep", "archive", "delete"]
RulePriority = Literal["must", "prefer"]
StaleState = Literal["OK", "STALE", "MISSING"]

VALID_ROLES: tuple[TaskRole, ...] = ("architect", "coder", "tester", "reviewer")

ROLE_GUIDELINES: dict[TaskRole, str] = {
    "architect": "Focus on design, contracts, and task breakdown. Avoid production code beyond interfaces or schemas.",
    "coder": "Implement only the files and criteria listed in this task. Do not modify out-of-scope modules.",
    "tester": "Write and run tests covering acceptance criteria and edge cases. Avoid changing production logic unless required.",
    "reviewer": "Critically review the diff against acceptance criteria for bugs and regressions. Do not add new features.",
}


class ProjectConfig(BaseModel):
    version: int = 1
    language: str = "en"
    checks: list[str] = Field(default_factory=list)
    check_timeout: int = Field(default=300, gt=0)
    glossary: dict[str, list[str]] = Field(default_factory=dict)
    claim_ttl_minutes: int = Field(default=120, gt=0)
    require_approval: bool = False
    allow_plan_create: bool = True
    require_command_approval: bool = False
    completed_plans: CompletedPlanAction = "keep"
    token_saver: bool = False
    default_max_tokens: int = 2000
    ignore: list[str] = Field(
        default_factory=lambda: [
            ".git",
            ".venv",
            "node_modules",
            "__pycache__",
            "dist",
            "build",
            ".emb1c",
        ]
    )


class ContextDoc(BaseModel):
    topic: str
    summary: str
    covers: list[str] = Field(default_factory=list)
    hashes: dict[str, str] = Field(default_factory=dict)
    updated_at: str = Field(default_factory=lambda: date.today().isoformat())
    body: str = ""


class StaleStatus(BaseModel):
    status: StaleState
    changed_files: list[str] = Field(default_factory=list)
    missing_files: list[str] = Field(default_factory=list)


class ContextSummary(BaseModel):
    topic: str
    summary: str
    status: StaleState
    covers: list[str] = Field(default_factory=list)
    changed_files: list[str] = Field(default_factory=list)
    missing_files: list[str] = Field(default_factory=list)
    updated_at: str


class TaskItem(BaseModel):
    id: str
    title: str
    role: TaskRole = "coder"
    status: TaskStatus = "todo"
    depends_on: list[str] = Field(default_factory=list)
    files: list[str] = Field(default_factory=list)
    criteria: list[str] = Field(default_factory=list)
    owner: str | None = None
    claimed_at: str | None = None
    summary: str = ""
    completed_at: str | None = None


class Plan(BaseModel):
    slug: str
    title: str
    mode: PlanMode = "full"
    created_at: str = Field(default_factory=lambda: date.today().isoformat())
    approved: bool = False
    approved_at: str | None = None
    tasks: list[TaskItem] = Field(default_factory=list)


class StaleClaim(BaseModel):
    task_id: str
    owner: str | None = None
    claimed_at: str
    age_minutes: int


class GateResult(BaseModel):
    passed: bool
    failed_checks: list[str] = Field(default_factory=list)
    out_of_scope_files: list[str] = Field(default_factory=list)
    messages: list[str] = Field(default_factory=list)


class ScopedRule(BaseModel):
    id: str
    scope: str
    text: str
    priority: RulePriority = "must"
    created_at: str = Field(default_factory=lambda: date.today().isoformat())


class PackResult(BaseModel):
    plan: str
    task_id: str
    content: str
    pack_tokens: int
    overhead_tokens: int = 0
    raw_tokens: int
    saved_pct: float
    estimated: bool = True
    max_tokens: int
    included_contexts: list[str] = Field(default_factory=list)
    stale_contexts: list[str] = Field(default_factory=list)
    matched_rules: list[str] = Field(default_factory=list)
    skeleton_files: list[str] = Field(default_factory=list)
    truncated_sections: list[str] = Field(default_factory=list)


class DirSummary(BaseModel):
    path: str
    files: int
    dirs: int = 0
    more: bool = False
    by_extension: dict[str, int] = Field(default_factory=dict)


class ScanReport(BaseModel):
    root: str
    stack: list[str]
    total_files: int
    shown_files: int
    truncated: bool
    by_extension: dict[str, int]
    files: list[str]
    directories: list[DirSummary] = Field(default_factory=list)


class BriefFile(BaseModel):
    path: str
    score: float
    matched: list[str] = Field(default_factory=list)
    symbols: list[str] = Field(default_factory=list)
    routes: list[str] = Field(default_factory=list)


class BriefReference(BaseModel):
    path: str
    names: list[str] = Field(default_factory=list)
    count: int


class BriefContext(BaseModel):
    topic: str
    status: StaleState
    summary: str


class BriefResult(BaseModel):
    task: str
    confidence: Literal["high", "medium", "low"]
    files: list[BriefFile] = Field(default_factory=list)
    unknown_terms: list[str] = Field(default_factory=list)
    related_tests: list[BriefFile] = Field(default_factory=list)
    used_by: list[BriefReference] = Field(default_factory=list)
    rules: list[str] = Field(default_factory=list)
    contexts: list[BriefContext] = Field(default_factory=list)
    indexed_files: int = 0
    max_tokens: int
    tokens: int
    truncated: bool = False
    content: str = ""
