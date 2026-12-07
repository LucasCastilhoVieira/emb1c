from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import IO

import yaml

from emb1c.domain.entities import (
    ROLE_GUIDELINES,
    CompletedPlanAction,
    ContextDoc,
    Plan,
    ProjectConfig,
    ScanReport,
    ScopedRule,
    TaskItem,
)
from emb1c.domain.errors import (
    LockTimeoutError,
    ResourceNotFoundError,
    ValidationError,
    WorkspaceNotInitializedError,
)
from emb1c.domain.rules import slugify, validate_topic
from emb1c.domain.search import FileIndex, IndexedFile, Symbol

EMB1C_DIR = ".emb1c"
CACHE_DIR = ".cache"
CONTEXT_DIR = "general-context"
PLANS_DIR = "plans"
CONFIG_FILE = "config.yaml"
RULES_FILE = "rules.yaml"
OVERVIEW_FILE = "overview.md"
DECISIONS_FILE = "decisions.md"
INDEX_FILE = "INDEX.md"
PLAN_FILE = "plan.json"
HANDOFF_FILE = "handoff.md"
REVIEW_FILE = "PLAN.md"
LOCK_FILE = ".lock"
INDEX_JSON_FILE = "index.json"
INDEX_VERSION = 5
LOCK_TIMEOUT_SECONDS = 10.0


def _replace_with_retry(source: str, target: Path) -> None:
    attempts = 8 if sys.platform == "win32" else 1
    for attempt in range(attempts):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.02 * (attempt + 1))


def write_if_changed(path: Path, text: str) -> None:
    try:
        if path.read_bytes() == text.encode("utf-8"):
            return
    except OSError:
        pass
    atomic_write_text(path, text)


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        _replace_with_retry(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def _try_lock(handle: IO[bytes]) -> bool:
    try:
        if sys.platform == "win32":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _unlock(handle: IO[bytes]) -> None:
    if sys.platform == "win32":
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def find_project_root(start: Path | None = None) -> Path:
    current = (start or Path.cwd()).resolve()
    for directory in [current, *current.parents]:
        if (directory / EMB1C_DIR).is_dir():
            return directory
    for directory in [current, *current.parents]:
        if (directory / ".git").exists():
            return directory
    return current


def detect_checks(root: Path) -> list[str]:
    checks: list[str] = []

    has_pyproject_pytest = False
    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        try:
            has_pyproject_pytest = "pytest" in pyproject.read_text(encoding="utf-8", errors="replace").lower()
        except OSError:
            pass
    if (
        (root / "tests").is_dir()
        or (root / "pytest.ini").is_file()
        or (root / "conftest.py").is_file()
        or has_pyproject_pytest
    ):
        checks.append("python3 -m pytest -v")

    package_json = root / "package.json"
    if package_json.is_file():
        try:
            pkg = json.loads(package_json.read_text(encoding="utf-8", errors="replace"))
        except (OSError, json.JSONDecodeError):
            pkg = {}
        scripts = pkg.get("scripts") if isinstance(pkg, dict) else None
        test_script = scripts.get("test") if isinstance(scripts, dict) else None
        if isinstance(test_script, str) and test_script.strip() and "no test specified" not in test_script:
            if (root / "pnpm-lock.yaml").is_file():
                checks.append("pnpm test")
            elif (root / "yarn.lock").is_file():
                checks.append("yarn test")
            else:
                checks.append("npm test")

    if (root / "go.mod").is_file():
        checks.append("go test ./...")

    if (root / "Cargo.toml").is_file():
        checks.append("cargo test")

    return checks


class FileSystemStore:
    def _emb1c_dir(self, root: Path) -> Path:
        return root / EMB1C_DIR

    def _cache_dir(self, root: Path) -> Path:
        return self._emb1c_dir(root) / CACHE_DIR

    def _context_dir(self, root: Path) -> Path:
        return self._emb1c_dir(root) / CONTEXT_DIR

    def _plans_dir(self, root: Path) -> Path:
        return self._emb1c_dir(root) / PLANS_DIR

    def _ensure_initialized(self, root: Path) -> None:
        if not self._emb1c_dir(root).is_dir():
            raise WorkspaceNotInitializedError(
                f"Directory '{EMB1C_DIR}/' not found in '{root}'. Run 'emb1c init' first."
            )

    def normalize_rel_path(self, root: Path, raw_path: str) -> str:
        candidate = Path(raw_path)
        if candidate.is_absolute():
            try:
                return candidate.resolve().relative_to(root.resolve()).as_posix()
            except ValueError:
                return candidate.as_posix()
        posix = candidate.as_posix()
        while posix.startswith("./"):
            posix = posix[2:]
        return posix

    def read_text_file(self, path: Path) -> str:
        return path.read_text(encoding="utf-8", errors="replace")

    def file_exists(self, path: Path) -> bool:
        return path.is_file()

    @contextmanager
    def locked(self, root: Path) -> Iterator[None]:
        self._ensure_initialized(root)
        cache_dir = self._cache_dir(root)
        cache_dir.mkdir(parents=True, exist_ok=True)
        with open(cache_dir / LOCK_FILE, "a+b") as handle:
            deadline = time.monotonic() + LOCK_TIMEOUT_SECONDS
            while not _try_lock(handle):
                if time.monotonic() >= deadline:
                    raise LockTimeoutError(
                        f"Could not acquire '{EMB1C_DIR}/{LOCK_FILE}' within "
                        f"{LOCK_TIMEOUT_SECONDS:.0f}s. Another emb1c process may be stuck."
                    )
                time.sleep(0.05)
            try:
                yield
            finally:
                _unlock(handle)

    def init_workspace(self, root: Path, language: str = "en") -> list[Path]:
        created: list[Path] = []
        emb1c_dir = self._emb1c_dir(root)
        context_dir = self._context_dir(root)
        plans_dir = self._plans_dir(root)

        for directory in (emb1c_dir, self._cache_dir(root), context_dir, plans_dir):
            if not directory.exists():
                directory.mkdir(parents=True, exist_ok=True)
                created.append(directory)

        config_path = emb1c_dir / CONFIG_FILE
        if not config_path.exists():
            config = ProjectConfig(language=language, checks=detect_checks(root))
            dumped = yaml.safe_dump(config.model_dump(), sort_keys=False, allow_unicode=True)
            dumped = dumped.replace(
                f"completed_plans: {config.completed_plans}\n",
                f"completed_plans: {config.completed_plans}  # keep | archive | delete\n",
                1,
            )
            config_path.write_text(dumped, encoding="utf-8")
            created.append(config_path)

        rules_path = emb1c_dir / RULES_FILE
        if not rules_path.exists():
            rules_path.write_text("rules: []\n", encoding="utf-8")
            created.append(rules_path)

        index_path = context_dir / INDEX_FILE
        if not index_path.exists():
            self._rebuild_context_index(root)
            created.append(index_path)

        decisions_path = emb1c_dir / DECISIONS_FILE
        if not decisions_path.exists():
            is_pt = self._is_pt(self.load_config(root).language)
            header = (
                "# Decisões de Arquitetura\n\n"
                "Registre decisões técnicas e remoções intencionais com `emb1c decision add`.\n"
                if is_pt
                else "# Architecture Decisions\n\n"
                "Record technical decisions and intentional removals with `emb1c decision add`.\n"
            )
            decisions_path.write_text(header, encoding="utf-8")
            created.append(decisions_path)

        return created

    def write_overview(self, root: Path, report: ScanReport) -> Path:
        self._ensure_initialized(root)
        is_pt = self._is_pt(self.load_config(root).language)
        stack_str = ", ".join(report.stack) if report.stack else ("desconhecida" if is_pt else "unknown")
        lines = [
            "# Visão Geral do Projeto" if is_pt else "# Project Overview",
            "",
            f"- **Stack:** {stack_str}",
            f"- **Arquivos:** {report.total_files}" if is_pt else f"- **Files:** {report.total_files}",
            "",
            "## Estrutura" if is_pt else "## Structure",
        ]
        if report.directories:
            for d in report.directories[:15]:
                lines.append(f"- `{d.path}` ({d.files} files)")
        elif report.files:
            for f in report.files[:20]:
                lines.append(f"- `{f}`")
        else:
            lines.append("_Nenhum arquivo indexável encontrado._" if is_pt else "_No source files found yet._")
        target = self._emb1c_dir(root) / OVERVIEW_FILE
        atomic_write_text(target, "\n".join(lines) + "\n")
        return target

    def append_decision(self, root: Path, title: str, why: str) -> Path:
        self._ensure_initialized(root)
        path = self._emb1c_dir(root) / DECISIONS_FILE
        existing = path.read_text(encoding="utf-8") if path.is_file() else "# Architecture Decisions\n"
        entry = f"\n## {date.today().isoformat()} — {title.strip()}\n{why.strip()}\n"
        atomic_write_text(path, existing.rstrip() + "\n" + entry)
        return path

    def read_decisions(self, root: Path) -> str:
        path = self._emb1c_dir(root) / DECISIONS_FILE
        if not path.is_file():
            return ""
        return path.read_text(encoding="utf-8", errors="replace")

    def ensure_gitignore(self, root: Path, entries: list[str]) -> tuple[Path, str]:
        path = root / ".gitignore"
        if not path.is_file():
            path.write_text("\n".join(entries) + "\n", encoding="utf-8")
            return path, "created"

        content = path.read_text(encoding="utf-8", errors="replace")
        existing = {line.strip().lstrip("/").rstrip("/") for line in content.splitlines()}
        missing = [e for e in entries if e.strip("/") not in existing]
        if not missing:
            return path, "unchanged"

        prefix = "" if not content or content.endswith("\n") else "\n"
        path.write_text(content + prefix + "\n".join(missing) + "\n", encoding="utf-8")
        return path, "updated"

    def remove_workspace(self, root: Path) -> bool:
        target = self._emb1c_dir(root)
        if target.is_symlink():
            target.unlink()
            return True
        if not target.is_dir():
            return False
        shutil.rmtree(target)
        return True

    def remove_gitignore_entries(self, root: Path, entries: list[str]) -> tuple[Path, str]:
        path = root / ".gitignore"
        if not path.is_file():
            return path, "absent"

        content = path.read_text(encoding="utf-8", errors="replace")
        managed = {e.strip().strip("/") for e in entries}
        lines = content.splitlines()
        kept = [line for line in lines if line.strip().lstrip("/").rstrip("/") not in managed]
        if len(kept) == len(lines):
            return path, "unchanged"
        if not any(line.strip() for line in kept):
            path.unlink()
            return path, "deleted"
        path.write_text("\n".join(kept) + "\n", encoding="utf-8")
        return path, "updated"

    def load_config(self, root: Path) -> ProjectConfig:
        config_path = self._emb1c_dir(root) / CONFIG_FILE
        if not config_path.is_file():
            return ProjectConfig()
        data = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        return ProjectConfig.model_validate(data)

    def save_context(self, root: Path, doc: ContextDoc) -> Path:
        self._ensure_initialized(root)
        doc.topic = validate_topic(doc.topic)
        context_dir = self._context_dir(root)
        context_dir.mkdir(parents=True, exist_ok=True)
        target = context_dir / f"{doc.topic}.md"
        atomic_write_text(target, self._serialize_context(doc))
        self._rebuild_context_index(root)
        return target

    def load_context(self, root: Path, topic: str) -> ContextDoc:
        self._ensure_initialized(root)
        slug = validate_topic(topic)
        target = self._context_dir(root) / f"{slug}.md"
        if not target.is_file():
            raise ResourceNotFoundError(f"Context '{slug}' not found at '{target}'.")
        return self._parse_context(target)

    def list_contexts(self, root: Path) -> list[ContextDoc]:
        self._ensure_initialized(root)
        context_dir = self._context_dir(root)
        if not context_dir.is_dir():
            return []
        docs: list[ContextDoc] = []
        for path in sorted(context_dir.glob("*.md")):
            if path.name.lower() == INDEX_FILE.lower():
                continue
            docs.append(self._parse_context(path))
        return docs

    def delete_context(self, root: Path, topic: str) -> None:
        self._ensure_initialized(root)
        slug = validate_topic(topic)
        target = self._context_dir(root) / f"{slug}.md"
        if not target.is_file():
            raise ResourceNotFoundError(f"Context '{slug}' not found at '{target}'.")
        target.unlink()
        self._rebuild_context_index(root)

    def _serialize_context(self, doc: ContextDoc) -> str:
        frontmatter = {
            "topic": doc.topic,
            "summary": doc.summary,
            "covers": doc.covers,
            "hashes": doc.hashes,
            "updated_at": doc.updated_at,
        }
        fm_yaml = yaml.safe_dump(frontmatter, sort_keys=False, allow_unicode=True).strip()
        body = doc.body.strip()
        if body:
            return f"---\n{fm_yaml}\n---\n\n{body}\n"
        return f"---\n{fm_yaml}\n---\n"

    def _parse_context(self, path: Path) -> ContextDoc:
        text = path.read_text(encoding="utf-8")
        if not text.startswith("---\n"):
            raise ValidationError(f"Context file missing YAML frontmatter: {path}")

        parts = text.split("\n---\n", 1)
        if len(parts) != 2:
            if text.endswith("\n---") or text.endswith("\n---\n"):
                fm_raw = text[4:].rsplit("---", 1)[0]
                body = ""
            else:
                raise ValidationError(f"Malformed YAML frontmatter in: {path}")
        else:
            fm_raw = parts[0][4:]
            body = parts[1].strip()

        data = yaml.safe_load(fm_raw) or {}
        data.setdefault("topic", path.stem)
        data["body"] = body
        return ContextDoc.model_validate(data)

    @staticmethod
    def _is_pt(language: str) -> bool:
        return language.strip().lower().startswith("pt")

    def _rebuild_context_index(self, root: Path) -> Path:
        context_dir = self._context_dir(root)
        context_dir.mkdir(parents=True, exist_ok=True)
        index_path = context_dir / INDEX_FILE

        is_pt = self._is_pt(self.load_config(root).language)
        docs = self.list_contexts(root) if self._emb1c_dir(root).is_dir() else []
        if is_pt:
            lines = [
                "# Índice de Contexto Geral",
                "",
                "Execute `emb1c context show <topic>` para carregar apenas o contexto necessário.",
                "",
            ]
            if not docs:
                lines.append("_Nenhum documento de contexto ainda. Execute `emb1c context add <topic>`._")
            else:
                for doc in docs:
                    covers = f" (cobre: {', '.join(doc.covers)})" if doc.covers else ""
                    lines.append(f"- `{doc.topic}`: {doc.summary}{covers}")
        else:
            lines = [
                "# General Context Index",
                "",
                "Run `emb1c context show <topic>` to load only the context you need.",
                "",
            ]
            if not docs:
                lines.append("_No context documents yet. Run `emb1c context add <topic>`._")
            else:
                for doc in docs:
                    covers = f" (covers: {', '.join(doc.covers)})" if doc.covers else ""
                    lines.append(f"- `{doc.topic}`: {doc.summary}{covers}")

        atomic_write_text(index_path, "\n".join(lines) + "\n")
        return index_path

    def load_index(self, root: Path) -> FileIndex | None:
        path = self._cache_dir(root) / INDEX_JSON_FILE
        if not path.is_file():
            legacy = self._emb1c_dir(root) / INDEX_JSON_FILE
            if not legacy.is_file():
                return None
            path = legacy
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if raw.get("version") != INDEX_VERSION:
                return None
            return {
                rel: IndexedFile(
                    path=rel,
                    size=size,
                    mtime_ns=mtime_ns,
                    summary=summary,
                    symbols=[Symbol(n, k, s, e) for n, k, s, e in symbols],
                    symbol_tokens=tokens,
                    routes=routes,
                )
                for rel, (size, mtime_ns, summary, symbols, tokens, routes) in raw["files"].items()
            }
        except (ValueError, KeyError, TypeError):
            return None

    def save_index(self, root: Path, index: FileIndex) -> Path:
        self._ensure_initialized(root)
        path = self._cache_dir(root) / INDEX_JSON_FILE
        payload = {
            "version": INDEX_VERSION,
            "files": {
                rel: [
                    entry.size,
                    entry.mtime_ns,
                    entry.summary,
                    [[s.name, s.kind, s.start, s.end] for s in entry.symbols],
                    entry.symbol_tokens,
                    entry.routes,
                ]
                for rel, entry in index.items()
            },
        }
        atomic_write_text(path, json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
        return path

    def save_plan(self, root: Path, plan: Plan) -> Path:
        self._ensure_initialized(root)
        language = self.load_config(root).language
        plan_dir = self._plans_dir(root) / plan.slug
        plan_dir.mkdir(parents=True, exist_ok=True)

        plan_json = plan_dir / PLAN_FILE
        atomic_write_text(
            plan_json, json.dumps(plan.model_dump(), ensure_ascii=False, indent=2) + "\n"
        )

        if plan.mode == "quick" and len(plan.tasks) == 1:
            atomic_write_text(
                plan_dir / "TASK.md", self._render_task_markdown(plan.tasks[0], language=language)
            )
        else:
            tasks_dir = plan_dir / "tasks"
            tasks_dir.mkdir(parents=True, exist_ok=True)
            for task in plan.tasks:
                filename = f"{task.id}-{slugify(task.title)}.md"
                write_if_changed(
                    tasks_dir / filename, self._render_task_markdown(task, language=language)
                )

        atomic_write_text(
            plan_dir / REVIEW_FILE, self._render_plan_markdown(plan, language=language)
        )
        self._write_handoff(root, plan, language=language)
        return plan_json

    def list_plans(self, root: Path) -> list[Plan]:
        self._ensure_initialized(root)
        plans_dir = self._plans_dir(root)
        if not plans_dir.is_dir():
            return []
        plans: list[Plan] = []
        for plan_file in sorted(plans_dir.glob(f"*/{PLAN_FILE}")):
            data = json.loads(plan_file.read_text(encoding="utf-8"))
            plans.append(Plan.model_validate(data))
        return plans

    def load_plan(self, root: Path, slug: str | None = None) -> Plan:
        self._ensure_initialized(root)
        if slug:
            plan_file = self._plans_dir(root) / slug / PLAN_FILE
            if not plan_file.is_file():
                raise ResourceNotFoundError(f"Plan '{slug}' not found at '{plan_file}'.")
            return Plan.model_validate(json.loads(plan_file.read_text(encoding="utf-8")))

        plans = self.list_plans(root)
        if not plans:
            raise ResourceNotFoundError(
                "No plans found in '.emb1c/plans/'. Create one with 'emb1c plan create \"...\"'."
            )
        active = [p for p in plans if any(t.status != "done" for t in p.tasks)]
        return active[-1] if active else plans[-1]

    def finalize_completed_plan(
        self, root: Path, slug: str, action: CompletedPlanAction
    ) -> str:
        if action == "keep":
            return "kept"
        plan_dir = self._plans_dir(root) / slug
        if not plan_dir.is_dir():
            return "absent"
        if action == "delete":
            shutil.rmtree(plan_dir)
            return "deleted"
        archive_root = self._plans_dir(root) / "_archive"
        archive_root.mkdir(parents=True, exist_ok=True)
        target = archive_root / slug
        if target.exists():
            shutil.rmtree(target)
        shutil.move(str(plan_dir), str(target))
        return "archived"

    def _render_plan_markdown(self, plan: Plan, language: str = "en") -> str:
        is_pt = self._is_pt(language)
        if is_pt:
            state = f"aprovado ({plan.approved_at})" if plan.approved else "aguardando revisão"
            lines = [
                f"# Plano: {plan.title}",
                "",
                f"- **Slug:** `{plan.slug}`",
                f"- **Modo:** `{plan.mode}`",
                f"- **Aprovação:** {state}",
                "",
                "Revise as tarefas abaixo, edite com `emb1c plan add-task` e execute "
                f"`emb1c plan approve --plan {plan.slug}`.",
                "",
                "## Tarefas",
            ]
            if not plan.tasks:
                lines.append("_Nenhuma tarefa ainda._")
            for task in plan.tasks:
                files = ", ".join(f"`{f}`" for f in task.files) if task.files else "a definir"
                deps = ", ".join(task.depends_on) if task.depends_on else "nenhuma"
                lines.extend(
                    [
                        "",
                        f"### {task.id} — {task.title}",
                        f"- **Papel:** `{task.role}`",
                        f"- **Status:** `{task.status}`",
                        f"- **Depende de:** {deps}",
                        f"- **Arquivos a alterar:** {files}",
                    ]
                )
                if task.criteria:
                    lines.append("- **Critérios de aceite:**")
                    lines.extend(f"  - {c}" for c in task.criteria)
            return "\n".join(lines) + "\n"

        state = f"approved ({plan.approved_at})" if plan.approved else "pending review"
        lines = [
            f"# Plan: {plan.title}",
            "",
            f"- **Slug:** `{plan.slug}`",
            f"- **Mode:** `{plan.mode}`",
            f"- **Approval:** {state}",
            "",
            "Review the tasks below, edit them with `emb1c plan add-task`, then run "
            f"`emb1c plan approve --plan {plan.slug}`.",
            "",
            "## Tasks",
        ]
        if not plan.tasks:
            lines.append("_No tasks yet._")
        for task in plan.tasks:
            files = ", ".join(f"`{f}`" for f in task.files) if task.files else "tbd"
            deps = ", ".join(task.depends_on) if task.depends_on else "none"
            lines.extend(
                [
                    "",
                    f"### {task.id} — {task.title}",
                    f"- **Role:** `{task.role}`",
                    f"- **Status:** `{task.status}`",
                    f"- **Depends on:** {deps}",
                    f"- **Files to change:** {files}",
                ]
            )
            if task.criteria:
                lines.append("- **Acceptance criteria:**")
                lines.extend(f"  - {c}" for c in task.criteria)
        return "\n".join(lines) + "\n"

    def _render_task_markdown(self, task: TaskItem, language: str = "en") -> str:
        is_pt = self._is_pt(language)
        if is_pt:
            owner = f" (responsável: `{task.owner}`)" if task.owner else ""
            deps = ", ".join(task.depends_on) if task.depends_on else "nenhuma"
            files = ", ".join(f"`{f}`" for f in task.files) if task.files else "a definir"
            lines = [
                f"# {task.id} — {task.title}",
                "",
                f"- **Papel:** `{task.role}` — {ROLE_GUIDELINES[task.role]}",
                f"- **Status:** `{task.status}`{owner}",
                f"- **Depende de:** {deps}",
                f"- **Arquivos:** {files}",
                "",
                "## Critérios de Aceite",
            ]
            if task.criteria:
                mark = "x" if task.status == "done" else " "
                lines.extend(f"- [{mark}] {c}" for c in task.criteria)
            else:
                lines.append(f"- [ ] Validar critérios de '{task.title}' via `emb1c check`.")

            if task.summary:
                lines.extend(["", "## Resumo da Entrega", task.summary])

            return "\n".join(lines) + "\n"

        owner = f" (owner: `{task.owner}`)" if task.owner else ""
        deps = ", ".join(task.depends_on) if task.depends_on else "none"
        files = ", ".join(f"`{f}`" for f in task.files) if task.files else "tbd"
        lines = [
            f"# {task.id} — {task.title}",
            "",
            f"- **Role:** `{task.role}` — {ROLE_GUIDELINES[task.role]}",
            f"- **Status:** `{task.status}`{owner}",
            f"- **Depends on:** {deps}",
            f"- **Files:** {files}",
            "",
            "## Acceptance Criteria",
        ]
        if task.criteria:
            mark = "x" if task.status == "done" else " "
            lines.extend(f"- [{mark}] {c}" for c in task.criteria)
        else:
            lines.append(f"- [ ] Verify '{task.title}' via `emb1c check`.")

        if task.summary:
            lines.extend(["", "## Delivery Summary", task.summary])

        return "\n".join(lines) + "\n"

    def _write_handoff(self, root: Path, plan: Plan, language: str = "en") -> Path:
        plan_dir = self._plans_dir(root) / plan.slug
        handoff_path = plan_dir / HANDOFF_FILE
        is_pt = self._is_pt(language)

        done_tasks = [t for t in plan.tasks if t.status == "done"]
        doing_tasks = [t for t in plan.tasks if t.status == "doing"]
        todo_tasks = [t for t in plan.tasks if t.status == "todo"]

        if is_pt:
            lines = [
                f"# Handoff — {plan.title} (`{plan.slug}`)",
                "",
                f"Progresso: **{len(done_tasks)}/{len(plan.tasks)}** concluídas | modo: `{plan.mode}`",
                "",
            ]
            if done_tasks:
                lines.append("## Concluídas")
                for t in done_tasks:
                    summary = f" — {t.summary}" if t.summary else ""
                    lines.append(f"- `{t.id}` [{t.role}] {t.title}{summary}")
                lines.append("")

            if doing_tasks:
                lines.append("## Em Andamento")
                for t in doing_tasks:
                    owner = f" (responsável: `{t.owner}`)" if t.owner else ""
                    lines.append(f"- `{t.id}` [{t.role}] {t.title}{owner}")
                lines.append("")

            if todo_tasks:
                lines.append("## Pendentes")
                for t in todo_tasks:
                    deps = f" (depende: {', '.join(t.depends_on)})" if t.depends_on else ""
                    lines.append(f"- `{t.id}` [{t.role}] {t.title}{deps}")
                lines.append("")

            atomic_write_text(handoff_path, "\n".join(lines))
            return handoff_path

        lines = [
            f"# Handoff — {plan.title} (`{plan.slug}`)",
            "",
            f"Progress: **{len(done_tasks)}/{len(plan.tasks)}** completed | mode: `{plan.mode}`",
            "",
        ]
        if done_tasks:
            lines.append("## Completed")
            for t in done_tasks:
                summary = f" — {t.summary}" if t.summary else ""
                lines.append(f"- `{t.id}` [{t.role}] {t.title}{summary}")
            lines.append("")

        if doing_tasks:
            lines.append("## In Progress")
            for t in doing_tasks:
                owner = f" (owner: `{t.owner}`)" if t.owner else ""
                lines.append(f"- `{t.id}` [{t.role}] {t.title}{owner}")
            lines.append("")

        if todo_tasks:
            lines.append("## Pending")
            for t in todo_tasks:
                deps = f" (depends: {', '.join(t.depends_on)})" if t.depends_on else ""
                lines.append(f"- `{t.id}` [{t.role}] {t.title}{deps}")
            lines.append("")

        atomic_write_text(handoff_path, "\n".join(lines))
        return handoff_path

    def load_rules(self, root: Path) -> list[ScopedRule]:
        self._ensure_initialized(root)
        rules_path = self._emb1c_dir(root) / RULES_FILE
        if not rules_path.is_file():
            return []
        data = yaml.safe_load(rules_path.read_text(encoding="utf-8")) or {}
        raw_rules = data.get("rules", []) if isinstance(data, dict) else []
        return [ScopedRule.model_validate(item) for item in raw_rules]

    def save_rules(self, root: Path, rules: list[ScopedRule]) -> Path:
        self._ensure_initialized(root)
        rules_path = self._emb1c_dir(root) / RULES_FILE
        payload = {"rules": [r.model_dump() for r in rules]}
        atomic_write_text(
            rules_path, yaml.safe_dump(payload, sort_keys=False, allow_unicode=True)
        )
        return rules_path
