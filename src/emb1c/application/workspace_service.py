from __future__ import annotations

from pathlib import Path

from emb1c.domain.entities import ProjectConfig, RulePriority, ScanReport, ScopedRule
from emb1c.domain.errors import ResourceNotFoundError, ValidationError
from emb1c.domain.ports import (
    AgentHookInstaller,
    AgentSyncWriter,
    CodeScanner,
    RuleStore,
    WorkspaceStore,
)
from emb1c.domain.rules import next_rule_id, normalize_rule_id

GITIGNORE_ENTRIES = [
    ".emb1c/",
    ".emb1c/config.yaml",
    ".emb1c/rules.yaml",
    ".emb1c/general-context/INDEX.md",
    "AGENTS.md",
    ".kiro/",
    ".agents/",
    ".claude/",
    ".codex/",
    ".cursor/",
    ".mcp.json",
]


class WorkspaceService:
    def __init__(
        self,
        workspace: WorkspaceStore,
        rules: RuleStore,
        scanner: CodeScanner,
        sync_writer: AgentSyncWriter,
        hook_installer: AgentHookInstaller,
    ) -> None:
        self._workspace = workspace
        self._rules = rules
        self._scanner = scanner
        self._sync_writer = sync_writer
        self._hook_installer = hook_installer

    def init(
        self,
        root: Path,
        sync_agents: bool = True,
        language: str = "en",
    ) -> dict[str, object]:
        created = self._workspace.init_workspace(root, language=language)
        config = self._workspace.load_config(root)
        overview_path = root / ".emb1c" / "overview.md"
        if not overview_path.exists():
            report = self._scanner.scan(root, config, max_files=40)
            self._workspace.write_overview(root, report)
            created.append(overview_path)
        details: dict[str, object] = {
            "root": str(root),
            "created": [p.relative_to(root).as_posix() for p in created],
            "language": config.language,
        }
        if sync_agents:
            agents_path, action = self._sync_writer.sync(
                root, language=config.language, token_saver=config.token_saver
            )
            details["agents_md"] = f"{agents_path.name} ({action})"
        ignore_path, ignore_action = self._workspace.ensure_gitignore(
            root, GITIGNORE_ENTRIES
        )
        details["gitignore"] = f"{ignore_path.name} ({ignore_action})"
        return details

    def remove(self, root: Path) -> dict[str, object]:
        removed = self._workspace.remove_workspace(root)
        details: dict[str, object] = {
            "root": str(root),
            "emb1c_dir": "removed" if removed else "absent",
        }
        agents_path, agents_action = self._sync_writer.unsync(root)
        details["agents_md"] = f"{agents_path.name} ({agents_action})"
        ignore_path, ignore_action = self._workspace.remove_gitignore_entries(
            root, GITIGNORE_ENTRIES
        )
        details["gitignore"] = f"{ignore_path.name} ({ignore_action})"
        hooks = {k: v for k, v in self._hook_installer.uninstall(root).items() if v != "absent"}
        if hooks:
            details["hooks"] = hooks
        return details

    def sync(self, root: Path) -> tuple[Path, str]:
        config = self._workspace.load_config(root)
        return self._sync_writer.sync(
            root, language=config.language, token_saver=config.token_saver
        )

    def load_config(self, root: Path) -> ProjectConfig:
        return self._workspace.load_config(root)

    def scan(self, root: Path, max_files: int = 60) -> ScanReport:
        config = self._workspace.load_config(root)
        return self._scanner.scan(root, config, max_files=max_files)

    def extract_skeleton(self, root: Path, raw_path: str) -> tuple[str, str]:
        rel = self._workspace.normalize_rel_path(root, raw_path)
        target = root / rel
        if not self._workspace.file_exists(target):
            raise ResourceNotFoundError(f"File not found: '{rel}'.")
        return rel, self._scanner.extract_skeleton(target)

    def add_rule(
        self, root: Path, scope: str, text: str, priority: str = "must"
    ) -> ScopedRule:
        normalized_priority = priority.strip().lower()
        if normalized_priority not in ("must", "prefer"):
            raise ValidationError(
                f"Invalid rule priority '{priority}'. Allowed: must, prefer."
            )
        valid_priority: RulePriority = "must" if normalized_priority == "must" else "prefer"
        with self._workspace.locked(root):
            rules = self._rules.load_rules(root)
            rule = ScopedRule(
                id=next_rule_id(rules),
                scope=scope.strip().replace("\\", "/"),
                text=text.strip(),
                priority=valid_priority,
            )
            rules.append(rule)
            self._rules.save_rules(root, rules)
        return rule

    def add_decision(self, root: Path, title: str, why: str) -> Path:
        if not title.strip() or not why.strip():
            raise ValidationError("Decision title and --why reason cannot be empty.")
        with self._workspace.locked(root):
            return self._workspace.append_decision(root, title, why)

    def read_decisions(self, root: Path) -> str:
        return self._workspace.read_decisions(root)

    def remove_rule(self, root: Path, rule_id: str) -> ScopedRule:
        target_id = normalize_rule_id(rule_id)
        with self._workspace.locked(root):
            rules = self._rules.load_rules(root)
            removed = next((r for r in rules if r.id.upper() == target_id), None)
            if removed is None:
                raise ResourceNotFoundError(f"Rule '{rule_id}' not found.")
            self._rules.save_rules(root, [r for r in rules if r is not removed])
        return removed

    def list_rules(self, root: Path) -> list[ScopedRule]:
        return self._rules.load_rules(root)
