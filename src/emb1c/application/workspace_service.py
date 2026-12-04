from __future__ import annotations

from pathlib import Path

from emb1c.domain.entities import ScanReport, ScopedRule
from emb1c.domain.errors import ResourceNotFoundError
from emb1c.domain.ports import (
    AgentSyncWriter,
    CodeScanner,
    RuleStore,
    WorkspaceStore,
)


class WorkspaceService:
    def __init__(
        self,
        workspace: WorkspaceStore,
        rules: RuleStore,
        scanner: CodeScanner,
        sync_writer: AgentSyncWriter,
    ) -> None:
        self._workspace = workspace
        self._rules = rules
        self._scanner = scanner
        self._sync_writer = sync_writer

    def init(self, root: Path, sync_agents: bool = True) -> dict[str, object]:
        created = self._workspace.init_workspace(root)
        details: dict[str, object] = {
            "root": str(root),
            "created": [p.relative_to(root).as_posix() for p in created],
        }
        if sync_agents:
            agents_path, action = self._sync_writer.sync(root)
            details["agents_md"] = f"{agents_path.name} ({action})"
        ignore_path, ignore_action = self._workspace.ensure_gitignore(
            root, [".emb1c/", "AGENTS.md"]
        )
        details["gitignore"] = f"{ignore_path.name} ({ignore_action})"
        return details

    def sync(self, root: Path) -> tuple[Path, str]:
        return self._sync_writer.sync(root)

    def scan(self, root: Path, max_files: int = 200) -> ScanReport:
        config = self._workspace.load_config(root)
        return self._scanner.scan(root, config, max_files=max_files)

    def extract_skeleton(self, root: Path, raw_path: str) -> tuple[str, str]:
        rel = self._workspace.normalize_rel_path(root, raw_path)
        target = root / rel
        if not self._workspace.file_exists(target):
            raise ResourceNotFoundError(f"File not found: '{rel}'.")
        return rel, self._scanner.extract_skeleton(target)

    def add_rule(self, root: Path, scope: str, text: str) -> ScopedRule:
        rules = self._rules.load_rules(root)
        rule = ScopedRule(
            id=f"R{len(rules) + 1:02d}",
            scope=scope.strip().replace("\\", "/"),
            text=text.strip(),
        )
        rules.append(rule)
        self._rules.save_rules(root, rules)
        return rule

    def list_rules(self, root: Path) -> list[ScopedRule]:
        return self._rules.load_rules(root)
